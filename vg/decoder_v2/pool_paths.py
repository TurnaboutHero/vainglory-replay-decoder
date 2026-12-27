"""Optional, recording-local arithmetic contrasts. No change to player state."""
from collections import Counter
import struct

from vg.analysis.impact_accounting import Withheld
from vg.analysis.pool_paths import PATHS, PathReceiver
from .companion_controls import _collect
from .impact_totals import impact_report
from .pool_pairing import PairAudit, PairReceiver


SCHEMA = 'decoder_v2.pool_paths.v1'


def _outcomes():
    return dict(both=0, reference_only=0, alternative_only=0, neither=0)


def _group():
    return dict(sample=0, cut=0, missing=0, charged5=0, over_primary=0,
                exact=dict.fromkeys(PATHS, 0), different=dict.fromkeys(PATHS, 0),
                outcomes=_outcomes())


def _band():
    return dict(n=0, head_equal=0, outcomes=_outcomes(),
                joint=dict(n=0, reference_reference=0, reference_staged=0,
                           staged_reference=0, staged_staged=0))


def _count_withdrawal(band, entry):
    d = entry['direct']
    band['n'] += 1
    band['outcomes'][d['outcome']] += 1
    band['head_equal'] += d['head_equal']
    if entry['gate'] != 'sample':
        return
    # The FIRST label forecasts the header, the SECOND the negative operand.
    # Evaluate every fixed pairing, never switch paths after seeing a result.
    joint = band['joint']
    joint['n'] += 1
    for first, label in (('residual4', 'reference'), ('staged', 'staged')):
        if first in entry['matches']:
            joint[label + '_reference'] += d['ordered_equal']
            joint[label + '_staged'] += d['staged_before'] == d['observed']


def _location(book, seq):
    if seq is None:
        return None
    at = book.position(seq)
    return dict(seq=seq, section=at.section, tick=at.tick, tie=at.tie,
                record_time=at.record_time, projected_time=at.projected_time)


class _Audit:
    def __init__(self, book, details, seed, pairs):
        self.pairs = pairs
        self.book, self.seed = book, seed
        self.selected = None
        self.windows = [] if details else None
        self.review = []
        self.groups = {k: _group() for k in ('exposed', 'control', 'other')}
        self.openings = Counter()
        self.withdrawals = {k: _band() for k in ('untouched', 'partial', 'zero')}

    def start(self, seq, *args):
        if self.pairs is not None:
            return PairReceiver(seq, *args, emit=self.add, trace=seq == self.seed, tracker=self.pairs)
        return PathReceiver(seq, *args, emit=self.add, trace=seq == self.seed)

    def add(self, entry):
        group = self.groups[entry['group']]
        group[entry['gate']] += 1
        review = False
        if entry['gate'] == 'sample':
            group['charged5'] += bool(entry['charged5'])
            group['over_primary'] += bool(entry['over_primary'])
            group['outcomes'][entry['outcome']] += 1
            for name in entry['matches']:
                group['exact'][name] += 1
            for name in entry['different']:
                group['different'][name] += 1
            review = bool(entry['different']) or entry['outcome'] != 'both'
        d = entry['direct']
        if d:
            self.openings[d['status']] += 1
            if d['status'] == 'withdrawal':
                _count_withdrawal(self.withdrawals[d['band']], entry)
                review |= d['outcome'] != 'both'
        if review:
            self.review.append(entry['seed'])
        if entry['seed'] == self.seed:
            trace = entry.pop('trace')
            self.selected = dict(entry, start=_location(self.book, entry['seed']),
                                 end=_location(self.book, entry['until']),
                                 trace=[dict(x, **_location(self.book, x['seq'])) for x in trace])
        if self.windows is not None:
            self.windows.append(entry)

    def summary(self):
        result = dict(groups=self.groups, withdrawals=self.withdrawals,
                      openings=dict(self.openings), review_seeds=sorted(self.review))
        if self.windows is not None:
            result.update(windows=self.windows)
        if self.seed is not None:
            if self.selected is None:
                raise ValueError('expected an eligible receiver header seed')
            result.update(selected_window=self.selected)
        if self.pairs is not None:
            result['pairs'] = self.pairs.summary()
        return result


def path_report(view, *, details=False, seed=None, paired=False):
    """Compare next-header triples separately from earlier direct writes.

    Use the same source gate, receiver lifetimes and frozen exposure labels
    as companion_report. Missing observations never score as zero.
    """
    if seed is not None and (type(seed) is not int or not 0 <= seed < len(view.book)):
        raise ValueError('invalid seed')
    schema = 'decoder_v2.pool_paths.paired.v1' if paired else SCHEMA
    result = dict(schema_version=schema, scope='serialized_words_only', reasons=[],
                  reference='residual4', alternative='staged', selected_path=None,
                  applied_damage=None, applied_healing=None, shield_absorption=None, kill_credit=None)
    source = impact_report(view)
    if source['status'] == 'withheld':
        return dict(result, status='withheld', reasons=source['reasons'])
    pairs = PairAudit(view.book, source['boundary'], details, seed) if paired else None
    audit = _Audit(view.book, details, seed, pairs)
    try:
        previous = _collect(view, source, False, receiver_factory=audit.start)
    except Withheld as exc:
        return dict(result, status='withheld', reasons=[str(exc)])
    totals = dict(status=source['status'], inputs=source['counts']['included'],
                  active=source['active_sources'], exact=source['active_exact'])
    return dict(result, status=previous['status'], source=totals, unseeded=previous['unseeded'],
                **audit.summary())


def main(argv=None):
    import argparse
    import json
    import sys

    from .record_inspection import Inspection

    parser = argparse.ArgumentParser(description='Compare receiver words and direct withdrawals independently.')
    parser.add_argument('start', help='recording start (.0.vgr)')
    parser.add_argument('--packed', action='store_true', help='require a supported packed chain')
    parser.add_argument('--paired', action='store_true',
                        help='compare fixed predictions with a withdrawal hidden, including one-section crossings')
    output = parser.add_mutually_exclusive_group()
    output.add_argument('--details', action='store_true', help='include all private window projections')
    output.add_argument('--seed', type=int, help='trace a single receiver header by zero-based global record index')
    args = parser.parse_args(argv)
    try:
        view = Inspection(args.start, packed=args.packed)
        result = path_report(view, details=args.details, seed=args.seed, paired=args.paired)
        encoded = json.dumps(result, sort_keys=True, allow_nan=False)
        view.recheck()
    except (OSError, ValueError, OverflowError, struct.error):
        print('Check the local recording, packing and header seed.', file=sys.stderr)
        return 2
    print(encoded)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
