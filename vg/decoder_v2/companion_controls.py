"""Opt-in comparisons of separately stored resource words. No gameplay labels."""
from collections import defaultdict
from itertools import groupby
import math
import struct

from vg.analysis.combat_pools import observed
from vg.analysis.companion_checks import Comparisons, SourceControls
from vg.analysis.companion_windows import Receiver
from vg.analysis.impact_accounting import Withheld
from vg.decoder_v2.impact_totals import _cuts_model, _roster, _stream, _word, impact_report


SCHEMA = 'decoder_v2.companion_controls.v1'


def _writers(book, teams):
    for seq, op, p in _stream(book, teams):
        if op == 0x03f3:
            actor = _word(p, 8)
        elif (op == 0x041e or op == 0x041d and p[8] in (0, 4, 5) or _cuts_model(op, p)):
            actor = _word(p)
        else:
            continue
        if actor in teams:
            yield book.position(seq), op, actor, p


def _collect(view, source, details, *, receiver_factory=Receiver):
    aliases, teams = _roster(view)
    end = source['boundary']['snapshot']
    end_stamp = source['boundary']['snapshot_time']
    results = Comparisons(details)
    controls = SourceControls(details)
    active, headers = {}, {}
    unseeded = 0
    for tick, records in groupby(_writers(view.book, teams), key=lambda x: x[0].tick):
        writes, inputs, cut = defaultdict(list), [], set()
        for at, op, dst, p in records:
            seq = at.seq
            key = aliases[dst]
            window = active.get(key)
            if op == 0x03f3:
                headers[key] = at.section
                try:
                    words, cap = observed(p)
                except ValueError:
                    words = cap = None
                if window:
                    if window.section + 1 != at.section:
                        raise Withheld('missing_section')
                    results.add(window.close(seq, words, gate='sample' if words else 'missing'))
                    del active[key]
                if words:
                    active[key] = receiver_factory(seq, at.section, key, words, cap)
                else:
                    unseeded += 1
                continue
            # A preceding cut may have discarded the receiver. Still require
            # this section's own header before accepting a new write.
            if headers.get(key) != at.section:
                raise Withheld('write_before_header')
            if _cuts_model(op, p):
                cut.add(key)
                if window:
                    results.add(window.close(seq, None, gate='cut'))
                    del active[key]
                continue
            if op == 0x041d:
                value, = struct.unpack_from('>f', p, 4)
                if not math.isfinite(value):
                    raise Withheld('resource_operand')
                if window:
                    window.direct(seq, tick, p[8], p[9], value)
                    writes[key].append((seq, None, value))
                continue
            src, value = struct.unpack_from('>If', p, 4)
            opposing = src in teams and teams[dst] != teams[src]
            included = seq < end and opposing and value < 0
            flat = None
            if window:
                flat = window.signed(seq, tick, value, opposing=opposing, included=included)
                writes[key].append((seq, aliases.get(src), value))
            if included:
                inputs.append((seq, aliases[src], key, p[14], -value, flat))
        controls.finish_group(inputs, writes, cut, at.record_time >= end_stamp)
    for window in active.values():
        results.add(window.close(None, None, gate='missing'))
    samples = sum(results.groups[k]['sample'] for k in ('exposed', 'control'))
    out = dict(status='compared' if samples else 'no_comparison', source_status=source['status'],
               sources=list(controls.summaries(source)), unseeded=unseeded, inputs=dict(controls.counts),
               groups=results.groups, direct=results.direct)
    if details:
        out.update(windows=results.windows, pairs=controls.pairs)
    return out


def companion_report(view, *, details=False):
    """Require the existing accounting gates. A measured mismatch is still data."""
    out = dict(schema_version=SCHEMA, scope='observational_contrasts', reasons=[],
               applied_damage=None, applied_healing=None, shield_absorption=None, kill_credit=None)
    source = impact_report(view)
    if source['status'] == 'withheld':
        return dict(out, status='withheld', reasons=source['reasons'])
    try:
        out.update(_collect(view, source, details))
    except Withheld as exc:
        out.update(status='withheld', reasons=[str(exc)])
    return out


def main(argv=None):
    import argparse
    import json
    import sys

    from .record_inspection import Inspection

    parser = argparse.ArgumentParser(description='Compare local resource observations without assigning effects.')
    parser.add_argument('start', help='recording start (.0.vgr)')
    parser.add_argument('--packed', action='store_true', help='require a supported packed chain')
    parser.add_argument('--details', action='store_true', help='include private per-window values and record indices')
    args = parser.parse_args(argv)
    try:
        view = Inspection(args.start, packed=args.packed)
        result = json.dumps(companion_report(view, details=args.details), sort_keys=True, allow_nan=False)
        view.recheck()
    except (OSError, ValueError, OverflowError, struct.error):
        print('Check the local recording and packing.', file=sys.stderr)
        return 2
    print(result)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
