"""Opt-in, recording-local exports. No player names, byte strings or persistent IDs."""
import base64
from collections import Counter
import gzip
import hashlib
import json
from pathlib import Path

from . import SCHEMA


def overview(cursor):
    v = cursor.view
    b = cursor.book
    frequencies = Counter(b.codes)
    forms = []
    for code, layout in enumerate(v.layouts):
        size = layout['payload_length']
        unparsed = layout['unparsed']
        fields = layout['fields']
        forms.append(dict(opcode=f"{layout['opcode']:04x}", width=size, kind=layout['kind'],
                          count=frequencies[code], unparsed=unparsed, typed_fields=len(fields),
                          residual_bytes=sum(end - start for start, end in unparsed)))
    return dict(packed=bool(v.packed), compact_refs=cursor.compact, short_rows=Counter(x[0] for x in cursor.short.values()),
                profile=('combat' if v.combat else 'progression' if v.training else
                         'field_evidence' if v.evidence else 'default'),
                reference_hold=cursor.reference_hold, tag_rows=len(cursor.tag_rows),
                row_samples=Counter(k for x in cursor.samples.values() for k in x),
                end_checks=Counter(row[1] for block in cursor.checks.values() for row in block),
                schema=SCHEMA, basis='record_order', capture_verified=False,
                engine_tick=None, winner=None, duration_seconds=None,
                records=len(b), groups=b.tick_count, sections=len(b.sections),
                opcodes=len({op for op, _ in b.forms}), variants=forms,
                bytes=b.size, framed=b.framed_bytes, unframed=b.unframed,
                incomplete=b.issues, missing=b.missing, state_blockers=cursor.blockers,
                opaque_records=sum(f['count'] for f in forms if not f['typed_fields']),
                residual_bytes=sum(f['count'] * f['residual_bytes'] for f in forms),
                mapping=b.mapped, reversals=b.reversals, gaps=list(b.gaps),
                clock=b.clock.status, hud_blockers=cursor.axis.hud.blockers,
                players=[{k: p.get(k) for k in ('key', 'team', 'hero')} for p in v.state.profiles],
                checkpoints=len(cursor._marks), stride=cursor.stride)


def selection(cursor, windows):
    """Interval coverage for requested *rows*, excluding carried states."""
    forms, edits, roles, samples = Counter(), Counter(), Counter(), Counter()
    counts = Counter()
    for w in windows:
        for _, _, lo, hi in w['runs']:
            for i in range(lo, hi):
                forms[cursor.book.codes[i]] += 1
                if i in cursor.refs:
                    roles[cursor.refs[i][0]] += 1
                if i in cursor.samples:
                    samples.update(cursor.samples[i].keys())
                if i in cursor.edits:
                    for key, value in cursor.edits[i].items():
                        edits[key.split('.', 1)[1] + '.' + value[3]] += 1
    variants = []
    for code, count in sorted(forms.items()):
        v = cursor.view.layouts[code]
        unparsed = sum(b - a for a, b in v['unparsed'])
        counts['framed_bytes'] += (10 + v['payload_length']) * count
        counts['residual_bytes'] += unparsed * count
        counts['opaque_records'] += count if not v['fields'] else 0
        variants.append(dict(opcode=f"{v['opcode']:04x}", width=v['payload_length'], count=count,
                             typed_fields=len(v['fields']), residual_bytes=unparsed))
    return dict(records=forms.total(), groups=sum(w['groups'] for w in windows), variants=variants,
                framed_bytes=counts['framed_bytes'], residual_bytes=counts['residual_bytes'],
                opaque_records=counts['opaque_records'], edits=edits, reference_rows=roles,
                samples=samples)


def payload(cursor, selected, verification=None):
    """Compact event log for an offline reader. Keep section labels lossless."""
    report = overview(cursor)
    report['missing'] = [[str(a), str(b)] for a, b in report['missing']]
    report['incomplete'] = [dict(x, section=str(x['section'])) for x in report['incomplete']]
    groups = [(n, str(section), stamp, projected)
              for n, section, stamp, projected in cursor.axis.groups]
    parts = [dict(row, section=str(row['section'])) for row in cursor.axis.boundaries()]
    # Only occupied seconds, never expand a corrupt timestamp into an array.
    guards = {}
    for s in cursor.axis.bins['projected']:
        if 0 <= s < 2**31:
            win = cursor.axis.window(s)
            guards[s] = [win['reasons'], win['carry'], win['prefixes']]
    return dict(summary=report, focus=selected, verification=verification, parts=parts, groups=groups,
                guards=guards, codes=list(cursor.book.codes), rows=cursor.edits, refs=cursor.refs,
                notes=cursor.view.state.fields.notes, breaks=cursor.breaks,
                samples=cursor.samples, short=cursor.short, tags=cursor.tag_rows, checks=cursor.checks)


def _digest(source):
    value = hashlib.sha256(source.encode('utf-8')).digest()
    return base64.b64encode(value).decode('ascii')


def render(cursor, selected, verification=None):
    """One private HTML file. Only a pinned script and style may run."""
    folder = Path(__file__).parent
    page = (folder / 'player.html').read_text(encoding='utf-8')
    style = (folder / 'player.css').read_text(encoding='utf-8')
    script = (folder / 'player.js').read_text(encoding='utf-8')
    obj = payload(cursor, selected, verification)
    data = json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode('utf-8')
    text = base64.b64encode(gzip.compress(data, compresslevel=5, mtime=0)).decode('ascii')
    return (page.replace('@STYLE_HASH@', _digest(style)).replace('@SCRIPT_HASH@', _digest(script))
            .replace('@STYLE@', style).replace('@SCRIPT@', script).replace('@PAYLOAD@', text))
