"""Self-contained, paged inspection. Only a small directory is decoded eagerly."""

import base64
import gzip
from pathlib import Path
from string import Template
import struct

from vg.analysis.boundary_evidence import BOUNDARY_GROUPS
from vg.analysis.scale_evidence import SCALE_GROUPS
from .encounter_index import ENCOUNTER_GROUPS
from .record_inspection import COMBAT_GROUPS, EVENT_GROUPS, SCORE_GROUPS, STATUS_GROUPS, TRANSITION_GROUPS
from .timeline_view import _data, _digest


ASSETS = Path(__file__).with_name('inspector_assets')
PAGE = 1024
_DIRECTORY = struct.Struct('<IIII')
_EXTENDED = struct.Struct('<IIIIII')  # plus a third alias and a prior-link flag


_COMBAT = struct.Struct('<8I')  # up to five aliases, final word = flags


def _encode(data):
    if not isinstance(data, bytes):
        data = _data(data).encode('utf-8')
    return base64.b64encode(gzip.compress(data, compresslevel=4, mtime=0)).decode('ascii')


def _navigation(rows):
    """Future links are navigation hints only, kept out of exported evidence."""
    links = {}
    for n, row in rows.items():
        word = row.get('status')
        if word and word.get('signature_prior') is not None:
            links.setdefault(word['signature_prior'], {})['signal'] = n
        if word and 'previous' in word:
            links.setdefault(word['previous'], {})['next'] = n
        for i, check in enumerate(row.get('window', ())):
            for key in ('opening', 'previous'):
                links.setdefault(check[key], {})['close'] = [n, i]
            if check['repeat'] is not None:
                links.setdefault(check['repeat'], {})['prior'] = [n, i]
        event = row.get('source')
        if event and event['first'] is not None:
            for key in ('first', 'last'):
                links.setdefault(event[key], {})['later'] = n
    return links


def package(x, *, raw=False):
    """Fixed-width search directory, sparse columns and lazy wire-value pages."""
    book = x.book
    meta = x.summary(raw=raw)
    # uint64 section numbers can exceed a browser's exact integer range.
    for part in meta['sections']:
        part['number'] = str(part['number'])
    meta['missing_sections'] = [[str(lo), str(hi)] for lo, hi in book.missing]
    meta['framing_issues'] = [dict(issue, section=str(issue['section'])) for issue in book.issues]
    entry = _COMBAT if x.combat else _EXTENDED if x.evidence else _DIRECTORY
    combat_counts = dict.fromkeys(COMBAT_GROUPS, 0)
    groups_in_order = STATUS_GROUPS + (TRANSITION_GROUPS if x.transitions else ())
    status_counts = dict.fromkeys(groups_in_order, 0)
    links = _navigation(x.status.rows) if x.status else {}
    first_status = {}
    if 1 + len(COMBAT_GROUPS) + len(groups_in_order) > 32:
        raise ValueError('directory flag overflow')
    first = None
    checks = {}
    directory = bytearray(entry.size * len(book))
    names = {'': 0}
    pages = []
    for base in range(0, len(book), PAGE):
        values = []
        for n in range(base, min(base + PAGE, len(book))):
            wire = book.wire(n)
            row = x.values(n)
            refs = [names.setdefault(v, len(names)) for v in row if isinstance(v, str)]
            slots = 5 if x.combat else 3 if x.evidence else 2
            if len(refs) > slots:
                raise ValueError('reference directory needs a new schema')
            refs.extend([0] * (slots - len(refs)))
            bits = struct.unpack_from('>I', wire)[0]
            payload = [row, wire.hex()] if raw else row
            if x.evidence:
                link = x.links.get(n) if x.links else None
                refs.append(int(link is not None and link['source'] is not None))
                payload = [payload, link]
            if x.combat:
                combat = x.combat.rows.get(n)
                timing = x.combat.timing.rows.get(n)
                if combat or timing:
                    for bit, group in enumerate(COMBAT_GROUPS, 1):
                        if x.combat_match(n, group):
                            refs[-1] |= 1 << bit
                            combat_counts[group] += 1
                    if combat and 'source_check' in combat:
                        checks[combat['source_check']['crossing']] = n
                        if first is None and combat.get('player'):
                            first = n
                payload.extend((combat, timing))
                if x.status:
                    status = x.status.rows.get(n)
                    if status:
                        groups = x.status_groups(n)
                        for bit, group in enumerate(groups_in_order, 1 + len(COMBAT_GROUPS)):
                            if group in groups:
                                refs[-1] |= 1 << bit
                                status_counts[group] += 1
                                first_status.setdefault(group, n)
                    payload.extend((status, links.get(n)))
                    if x.transitions and n in x.transitions.rows:
                        payload.append(x.transitions.rows[n])
            entry.pack_into(directory, n * entry.size, book.codes[n], bits, *refs)
            values.append(payload)
        pages.append(_encode(values))
    extra = {}
    if x.boundaries:
        groups = {name: [] for name in BOUNDARY_GROUPS}
        for n in x.boundaries.rows:
            for name in x.boundaries.groups(n):
                groups[name].append(n)
        extra['boundaries'] = _encode(dict(rows=list(x.boundaries.rows.items()), groups=groups))
    if x.scales:
        groups = {name: [] for name in SCALE_GROUPS}
        for n in x.scales.rows:
            for name in x.scales.groups(n):
                groups[name].append(n)
        extra['scales'] = _encode(dict(rows=list(x.scales.rows.items()), groups=groups))
    if x.encounters:
        indices = x.encounters.indices()
        groups = {name: [] for name in ENCOUNTER_GROUPS}
        for n in indices:
            for name in x.encounters.groups(n):
                groups[name].append(n)
        extra['encounters'] = _encode(dict(rows=[[n, x.encounters.row(n)] for n in indices], groups=groups))
    if x.events:
        groups = {name: [] for name in EVENT_GROUPS}
        for n in x.events.rows:
            for name in x.events.groups(n):
                groups[name].append(n)
        extra['events'] = _encode(dict(rows=list(x.events.rows.items()), groups=groups))
    if x.scores:
        # The v6 bit directory is full. A sparse index also avoids touching
        # every lazy page when the user changes a score filter.
        groups = {name: [] for name in SCORE_GROUPS}
        indices = x.score_indices()
        for n in indices:
            for name in x.score_groups(n):
                groups[name].append(n)
        extra['scores'] = _encode(dict(rows=[[n, x.score_row(n)] for n in indices], groups=groups))
    if x.status:
        extra['status'] = _encode(dict(counts=list(status_counts.items()), first=first_status))
    if x.combat:
        extra['combat'] = _encode(dict(history=x.combat.history, starts=[[i] for i in x.combat.starts],
                                       counts=list(combat_counts.items()), first=first, checks=checks))
    if x.training:
        steps = x.training
        extra['advancement'] = _encode(dict(rows=list(steps.rows.items()), skills=steps.skills,
                                            barrier=steps.barrier, changes=steps.changes))
    if x.evidence:
        extra['research'] = _encode(dict(changes=x.turrets.changes, actions=list(x.turrets.actions.items()),
                                         levels=x.levels.columns, vectors=x.vectors.columns,
                                         intervals=list(x.intervals.rows.items())))
    return dict(**extra, meta=meta, page_size=PAGE, refs=list(names), directory=_encode(bytes(directory)),
                notes=_encode(list(x.state.fields.notes.items())),
                spawns=_encode(x.spawns), columns=_encode(x.state.fields.columns), xp=_encode(list(x.state.xp.trace.items())),
                pages=pages, tails={str(i['section']): _encode(book.tail(i['section']).hex())
                                    for i in book.issues if raw and i['length']})


def render(x, *, raw=False):
    def asset(filename):
        source = (ASSETS / filename).read_text(encoding='utf-8')
        # Omit optional hook lines to retain the exact v1-v4 script and CSP hashes.
        if not x.status and filename.endswith('.js'):
            source = ''.join(line for line in source.splitlines(keepends=True)
                             if not line.rstrip().endswith('// @status-only'))
        if not x.transitions and filename.endswith('.js'):
            source = ''.join(line for line in source.splitlines(keepends=True)
                             if not line.rstrip().endswith('// @transition-only'))
        if not x.scores and filename.endswith('.js'):
            source = ''.join(line for line in source.splitlines(keepends=True)
                             if not line.rstrip().endswith('// @score-only'))
        if not x.events and filename.endswith('.js'):
            source = ''.join(line for line in source.splitlines(keepends=True)
                             if not line.rstrip().endswith('// @events-only'))
        if not x.encounters and filename.endswith('.js'):
            source = ''.join(line for line in source.splitlines(keepends=True)
                             if not line.rstrip().endswith('// @encounters-only'))
        if not x.scales and filename.endswith('.js'):
            source = ''.join(line for line in source.splitlines(keepends=True)
                             if not line.rstrip().endswith('// @scales-only'))
        if not x.boundaries and filename.endswith('.js'):
            source = ''.join(line for line in source.splitlines(keepends=True)
                             if not line.rstrip().endswith('// @boundary-only'))
        return source

    style = asset('inspector.css')
    scripts = ['index.js', 'detail.js', 'evidence.js']
    if x.training:
        style += asset('advancement.css')
        scripts.append('advancement.js')
    if x.combat:
        style += asset('combat.css')
        scripts.append('combat.js')
    if x.status:
        style += asset('status.css')
        scripts.append('status.js')
    if x.transitions:
        style += asset('transitions.css')
        scripts.append('transitions.js')
    if x.scores:
        style += asset('scores.css')
        scripts.append('scores.js')
    if x.events:
        style += asset('events.css')
        scripts.append('events.js')
    if x.encounters:
        style += asset('encounters.css')
        scripts.append('encounters.js')
    if x.scales:
        style += asset('scales.css')
        scripts.append('scales.js')
    if x.boundaries:
        style += asset('boundaries.css')
        scripts.append('boundaries.js')
    scripts.append('inspector.js')
    script = "(() => {\n'use strict';\n" + '\n'.join(
        asset(f) for f in scripts) + '\n})();'
    return Template(asset('page.html')).substitute(style=style, css_hash=_digest(style),
                                                   script=script, js_hash=_digest(script),
                                                   data=_data(package(x, raw=raw)))
