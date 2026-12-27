"""Opt-in paired probes. Never concatenate a subject across more than one seam."""
from collections import Counter
from dataclasses import dataclass

from vg.analysis.combat_pools import observed
from vg.analysis.pool_pairing import PAIRS, PATHS, Write, compare_pair
from vg.analysis.pool_paths import PathReceiver
from .timeline_checks import MAX_GAP_SECONDS


class PairReceiver(PathReceiver):
    def __init__(self, *args, tracker, **kwargs):
        super().__init__(*args, **kwargs)
        self.tracker = tracker
        self.operations = []
        self.direct5 = []
        self.later = None

    def _observe(self, seq, stamp, lane, value, previous, mode=None):
        if lane == 5:
            if self.direct5 and self.later is None and not previous[2] and not mode and value > 0:
                self.later = len(self.direct5)
            self.direct5.append(len(self.operations))
        self.operations.append(Write(seq, lane, mode, value))
        super()._observe(seq, stamp, lane, value, previous, mode)

    def close(self, until, words, *, gate='sample'):
        out = super().close(until, words, gate=gate)
        self.tracker.close(self, until, words, gate)
        return out


@dataclass
class _Pending:
    seed: int
    until: int
    initial: tuple
    cap: float
    operations: list
    grant: int


def _band(cross):
    counts = dict(n=0, paired=0, ends=Counter(), direct=dict.fromkeys(PATHS, 0), header=dict.fromkeys(PATHS, 0),
                  masked=dict.fromkeys((*PAIRS, 'skip'), 0), joint=dict.fromkeys(PAIRS, 0),
                  opposed=0, reverse=0, higher=0, lower=0, equal=0)
    if cross:
        counts.update(reset=dict(R=0, S=0), middle=dict.fromkeys(PATHS, 0), triple=dict.fromkeys(PAIRS, 0))
    return counts


def _count(counts, row):
    counts['n'] += 1
    counts['ends'][row['end_status']] += 1
    counts[row['direction']] += 1
    for p in row['direct_hits']:
        counts['direct'][p] += 1
    if 'middle_hits' in row:
        for p in row['middle_hits']:
            counts['middle'][p] += 1
        for p, value in row['reset'].items():
            counts['reset'][p] += value == row['withdrawal']
    if 'joint' not in row:
        return
    counts['paired'] += 1
    for p in row['masked_hits']:
        counts['masked'][p] += 1
    for p in row['header_hits']:
        counts['header'][p] += 1
    for p in row['joint']:
        counts['joint'][p] += 1
        if p[0] in row.get('middle_hits', ()):
            counts['triple'][p] += 1
    counts['opposed'] += row['joint'] == ['SR']
    counts['reverse'] += row['joint'] == ['RS']


def _non_debit(op):
    if op.mode:
        return 'set'
    if op.value >= 0:
        return 'nonnegative'
    return None


class PairAudit:
    """Use only receiver windows already admitted by the source and companion checks."""

    def __init__(self, book, boundary, details, seed):
        self.book = book
        self.end_sections = {book.position(boundary[k]).section for k in ('marker', 'snapshot', 'request')}
        self.pending = {}
        self.seed, self.details = seed, details
        self.rows = []
        self.differences = []
        self.arms = {
            arm: dict(status=Counter(), **{key: _band(arm == 'cross') for key in ('partial', 'untouched', 'zero')})
            for arm in ('first', 'later', 'cross')
        }

    def _seam(self, start, stop):
        left, right = self.book.position(start), self.book.position(stop)
        if left.section + 1 != right.section or left.section in self.end_sections:
            return False
        a = self.book.sections[left.section]
        b = self.book.sections[right.section]
        if (not a.anchor or not b.anchor or left.record_time != a.anchor[0]
                or right.record_time != b.anchor[0]):
            return False
        elapsed = right.record_time - left.record_time
        gap = right.record_time - self.book.record(a.stop - 1).timestamp
        game = b.anchor[1] - a.anchor[1]
        return (0 <= gap <= MAX_GAP_SECONDS and elapsed > 0
                and -1 <= game <= elapsed + MAX_GAP_SECONDS)

    def _record(self, arm, result):
        if isinstance(result, str):
            self.arms[arm]['status'][result] += 1
            return
        self.arms[arm]['status']['debit'] += 1
        _count(self.arms[arm][result['band']], result)
        if result['direction'] != 'equal':
            # Only prior forecasts and operand identity. No comparison result.
            self.differences.append(dict(arm=arm, seed=result['seed'], grant=result['grant'],
                                         debit=result['debit'], direction=result['direction']))
        if self.details or self.seed == result['seed']:
            pos = self.book.position(result['debit'])
            at = dict(section=pos.section, tick=pos.tick, tie=pos.tie,
                      record_time=pos.record_time, projected_time=pos.projected_time)
            self.rows.append(dict(arm=arm, at=at, **result))

    def _within(self, window, index, end, words, gate):
        if index + 1 == len(window.direct5):
            return 'open'
        grant, debit = window.direct5[index:index + 2]
        reason = _non_debit(window.operations[debit])
        if reason:
            return reason
        row = compare_pair(window.initial, window.cap, window.operations, grant, debit, words)
        return dict(row, seed=window.seed, receiver=window.receiver, end=end, end_status=gate)

    def _cross(self, earlier, window, end, words, gate):
        if earlier.until != window.seed or not self._seam(earlier.seed, window.seed):
            return 'unsupported_seam'
        if window.cap != earlier.cap:
            return 'capacity'
        if window.section in self.end_sections:
            return 'terminal'
        if not window.direct5:
            return 'next_cut' if gate == 'cut' else 'no_direct'
        index = window.direct5[0]
        reason = _non_debit(window.operations[index])
        if reason:
            return reason
        if end is not None:
            if not self._seam(window.seed, end):
                gate = 'unsupported_seam'
            elif observed(self.book.record(end).payload)[1] != earlier.cap:
                gate = 'capacity'
            if gate != 'sample':
                end = words = None
        n = len(earlier.operations)
        row = compare_pair(earlier.initial, earlier.cap, earlier.operations + window.operations,
                           earlier.grant, n + index, words, middle=(n, window.initial))
        return dict(row, seed=earlier.seed, middle=window.seed, receiver=window.receiver,
                    end=end, end_status=gate)

    def close(self, window, until, words, gate):
        end = until if gate == 'sample' else None
        if end is None:
            words = None
        earlier = self.pending.pop(window.receiver, None)
        if earlier:
            self._record('cross', self._cross(earlier, window, end, words, gate))
        if 5 in window.openings:
            result = self._within(window, 0, end, words, gate)
            self._record('first', result)
            if result == 'open':
                if end is None:
                    self._record('cross', 'first_' + gate)
                else:
                    self.pending[window.receiver] = _Pending(window.seed, end, window.initial, window.cap,
                                                             window.operations, window.direct5[0])
        if window.later is not None:
            self._record('later', self._within(window, window.later, end, words, gate))

    def summary(self):
        result = dict(paths=PATHS.copy(), fixed='SR', **self.arms,
                      prefix_differences=sorted(self.differences, key=lambda x: x['debit']))
        if self.details or self.seed is not None:
            result['rows'] = self.rows
        return result
