"""Compare one ordered, source-bound collection of local HUD observations."""

import argparse
from bisect import bisect_right
from collections import defaultdict
import json
from operator import itemgetter
import sys

from vg.core.display_values import parse_display_evidence

from .hud_clock import CONTEXTS, HudClock, validate_second
from .hud_support import _RULES, _readings
from .record_inspection import Inspection


INPUT = 'decoder_v2.hud_trace_input.v1'
OUTPUT = 'decoder_v2.hud_trace.v1'
_VISIBLE = itemgetter(0)
_MAX_ROWS = 64


def template(view):
    """Private input skeleton. The content identity is omitted from all reports."""
    return dict(schema_version=INPUT, replay_scope=view.book.scope, context='unknown', samples=[])


def _sample(clock, row, previous):
    required = {'index', 'hud_second', 'ready'}
    if not isinstance(row, dict) or not required <= row.keys() or row.keys() - required - {
        'playhead_second', 'team_kills', 'readings'
    }:
        raise ValueError('unsupported sample fields')
    index = validate_second(row['index'])
    if index <= previous or type(row['ready']) is not bool:
        raise ValueError('invalid acquisition order or readiness')
    for name in ('hud_second', 'playhead_second'):
        if row.get(name) is not None:
            validate_second(row[name])
    if 'team_kills' in row:
        pair = row['team_kills']
        if not isinstance(pair, list) or len(pair) != 2:
            raise ValueError('expected both team counters')
        for total in pair:
            validate_second(total)
    cells = {}
    if 'readings' in row:
        cells = {(p, f): v for p, f, v in _readings(clock, row['readings'])}
    return cells


def _writes(clock, key, lo, hi):
    player, field = key
    col = clock.view.state.fields.columns[player][field]
    first = bisect_right(col, lo, key=_VISIBLE)
    stop = bisect_right(col, hi, key=_VISIBLE)
    for i in range(first, stop):
        seq, _, value, _, relation = col[i]
        if relation == 'changed':
            yield seq, value, value - col[i - 1][2]


def _ranges(clock, window, keys):
    """Runs of constant requested state on complete tick ends, including the left cut."""
    values = {}
    updates = defaultdict(dict)
    book = clock.book
    left, last = window['left'], window['last']
    for key in keys:
        player, field = key
        values[key] = window['fields'][player][field]['start']
        for seq, value, _ in _writes(clock, key, left['seq'], last['seq']):
            # Column iteration is in visible order. The last write to this
            # field in a tie wins only for the complete tick comparison.
            updates[book.position(seq).tick][key] = value
    start = left['tick']
    for tick in sorted(updates):
        if tick > start:
            yield start, tick, values
        values.update(updates[tick])
        start = tick
    yield start, last['tick'] + 1, values


def _frame(clock, sample, cells, rules):
    second, head = sample['hud_second'], sample.get('playhead_second')
    reasons = []
    if not sample['ready']:
        reasons.append('not_ready')
    if head is None:
        reasons.append('playhead_unknown')
    elif second is not None and second != head:
        reasons.append('clock_disagreement')
    totals = sample.get('team_kills')
    if not cells and totals is None:
        reasons.append('no_readings')
    out = dict(index=sample['index'], hud_second=second, playhead_second=head, reasons=reasons,
               observed_cells=len(cells) + (2 if totals else 0), tick_ends=None)
    if second is None:
        reasons.append('hud_unknown')
        return out, None
    window = clock.window(second)
    reasons.extend(window['reasons'])
    if window['status'] == 'withheld':
        return out, None
    out.update(left=window['left'], last=window['last'])
    keys = set(cells)
    if totals is not None:
        keys.update((p, 'kills') for p in clock.teams)
    for p, f in sorted(keys):
        cell = window['fields'][p][f]
        if cell['status'] == 'unavailable':
            reasons.append(cell.get('reason', 'unavailable'))
        elif cell['left_baseline'] or cell['left_changes']:
            reasons.append('left_edge')
    if reasons:
        out['reasons'] = list(dict.fromkeys(reasons))
        return out, None

    support = {rule: [] for rule in rules}
    for start, stop, v in _ranges(clock, window, keys):
        if totals is not None:
            teams = [0, 0]
            for p, side in clock.teams.items():
                teams[side - 1] += v[p, 'kills']
            if teams != totals:
                continue
        for rule, convert in rules.items():
            if all((convert(v[k]) if k[1] == 'gold_balance' else v[k]) == x for k, x in cells.items()):
                support[rule].append((start, stop))
    out['tick_ends'] = {rule: sum(b - a for a, b in spans) for rule, spans in support.items()}
    return out, support


def _ordered(supports, rules):
    """Existence only. Keep the lower bound of the reachable suffix for each rule.

    Every later candidate is reachable iff some prior compatible end is no
    later. Repeated pictures may represent one recorded state. No alignment
    or offset is returned, and a rule cannot change between pictures.
    """
    def possible(rule):
        lower = 0
        for sample in supports:
            for a, b in sample[rule]:
                if b > lower:
                    lower = max(a, lower)
                    break
            else:
                return False
        return True

    return {rule: possible(rule) for rule in rules}


def _rows(clock, keys, lo, hi):
    # The entire union from the first left cut through the second last
    # cut, independent of which candidate ticks agreed. Keep even reversals.
    rows = []
    for key in sorted(keys):
        p, f = key
        if f == 'gold_balance':
            continue
        for seq, _, delta in _writes(clock, key, lo, hi):
            if len(rows) == _MAX_ROWS:
                return None
            rows.append(dict(clock._position(seq), field=f, team=clock.teams[p], delta=delta))
    return sorted(rows, key=lambda row: row['seq'])


def _edge(clock, context, a, b, signals, support, rules):
    reasons = list(dict.fromkeys(a['reasons'] + b['reasons']))
    if not signals and not reasons:
        reasons.append('no_shared_observation')
    if context != 'sequential-1x':
        reasons.append('exploration_only')
    if b['index'] != a['index'] + 1:
        reasons.append('missing_sample')
    for field, marker in [('hud_second', 'hud_reversal'), ('playhead_second', 'playhead_reversal')]:
        if a[field] is not None and b[field] is not None and b[field] < a[field]:
            reasons.append(marker)
    edge = dict(start=a['index'], stop=b['index'], reasons=reasons, sections_crossed=None,
                ordered=None, counter_rows=None)
    if 'left' in a and 'last' in b and a['hud_second'] <= b['hud_second']:
        edge['sections_crossed'] = b['last']['section'] - a['left']['section']
        reasons.extend(r for r in clock.span_barriers(a['hud_second'], b['hud_second'] + 1)
                       if r not in reasons)
    if not reasons:
        edge['ordered'] = _ordered(support, rules)
        rows = _rows(clock, signals, a['left']['seq'], b['last']['seq'])
        edge.update(counter_rows=rows, rows_overflow=rows is None)
    return edge


def trace_report(view, doc):
    """Check local hypotheses in acquisition order. Never authorize semantic scoring."""
    if (not isinstance(doc, dict) or set(doc) != set(template(view)) or doc['schema_version'] != INPUT
            or doc['replay_scope'] != view.book.scope or doc['context'] not in CONTEXTS):
        raise ValueError('invalid trace header or recording mismatch')
    samples = doc['samples']
    if not isinstance(samples, list) or not 2 <= len(samples) <= 128:
        raise ValueError('expected 2 to 128 acquisitions')
    clock = HudClock(view)
    cells = [_sample(clock, row, samples[i - 1]['index'] if i else -1) for i, row in enumerate(samples)]
    balance = any(f == 'gold_balance' for values in cells for _, f in values)
    rules = _RULES if balance else {'counters': None}
    frames, supports = zip(*(_frame(clock, row, obs, rules) for row, obs in zip(samples, cells)))
    edges = []
    for i, (a, b) in enumerate(zip(frames, frames[1:])):
        common = cells[i].keys() & cells[i + 1].keys()
        if 'team_kills' in samples[i] and 'team_kills' in samples[i + 1]:
            common.update((p, 'kills') for p in clock.teams or ())
        edges.append(_edge(clock, doc['context'], a, b, common, supports[i:i + 2], rules))
    chain = None if any(e['reasons'] for e in edges) else _ordered(supports, rules)
    return dict(schema_version=OUTPUT, context=doc['context'], can_score_capture=False,
                samples=list(frames), edges=edges, ordered=chain)


def _read_trace():
    if sys.stdin is None or sys.stdin.isatty():
        raise ValueError('supply a private trace on stdin')
    limit = 128 * 1024
    data = getattr(sys.stdin, 'buffer', sys.stdin).read(limit + 1)
    if isinstance(data, str):
        data = data.encode('utf-8')
    if len(data) > limit:
        raise ValueError('oversized trace')
    return parse_display_evidence(data)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('start', help='first numbered fragment')
    parser.add_argument('--packed', action='store_true', help='validated multi-section file')
    parser.add_argument('--template', action='store_true',
                        help='emit an empty PRIVATE trace with the recording digest')
    args = parser.parse_args(argv)
    try:
        doc = None if args.template else _read_trace()
        view = Inspection(args.start, packed=args.packed)
        result = template(view) if args.template else trace_report(view, doc)
        encoded = json.dumps(result, allow_nan=False, separators=(',', ':'))
        view.recheck()
    except (OSError, ValueError, KeyError, IndexError, OverflowError):
        print('Trace unavailable. Check recording, source binding and observation schema.', file=sys.stderr)
        return 2
    print(encoded)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
