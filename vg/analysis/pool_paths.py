"""Opt-in, whole-word contrasts for the two companion balances.

An operand observed mid-window and the next header are separate endpoints.
No outcome selects a transition. The standard state decoder does not use this.
"""
from vg.analysis.combat_pools import equal, impact, resource
from vg.analysis.companion_windows import Receiver
from vg.core.native_gold import _float32 as f32


EXTRA = ('bounded_debit', 'staged_primary', 'staged', 'half_then_add', 'staged_min4')
PATHS = ('legacy', 'residual4') + EXTRA


def project(words, cap, value, path):
    """One signed write for one of the additional paths, with binary32 stores."""
    if path not in EXTRA:
        raise ValueError('unknown path')
    h, a, b = words
    if value >= 0 or not h:
        return impact(words, cap, value)
    x = f32(min(value + a, 0.))
    debit4 = min(a, -value) if path == 'staged_min4' else f32(x - value)

    # Compare decrementing the entire word with measuring the decrement of
    # its bounded portion. Preserve any excess in the stored balance.
    bound = min(h, b)
    half = f32(x * .5)
    take = min(bound, -half)
    debit5 = take if path == 'staged_primary' else f32(bound - f32(bound - take))

    # Equal over the reals, distinguishable after intermediate rounding.
    if path == 'bounded_debit':
        delta = f32(x + take)
    elif path == 'half_then_add':
        delta = f32(half + f32(half + take))
    else:
        delta = f32(f32(x + f32(2. * take)) - take)
    return (max(0., f32(h + delta)), max(0., f32(a - debit4)), max(0., f32(b - debit5)))


def _decision(previous, alternative):
    if previous:
        return 'both' if alternative else 'reference_only'
    return 'alternative_only' if alternative else 'neither'


class PathReceiver(Receiver):
    """Use exactly the lifetime, write order and grouping of the companion audit."""

    def __init__(self, *args, emit, trace=False):
        super().__init__(*args)
        self.emit = emit
        self.extra = dict.fromkeys(EXTRA, self.initial)
        self.debit = self.first = self.branch = None
        self.charged = self.over = 0
        self.trace = [] if trace else None

    def _predictions(self):
        return dict(legacy=self.states['legacy'], residual4=self.states['residual4'], **self.extra)

    def _observe(self, seq, stamp, lane, value, previous, mode=None):
        ref, alt = self.states['residual4'], self.extra['staged']
        if self.first is None and not equal(ref, alt):
            self.first = dict(seq=seq, before=previous, value=value, residual4=ref, staged=alt)
        if self.branch is None and not equal(self.extra['half_then_add'], alt):
            self.branch = seq
        if self.trace is not None:
            self.trace.append(dict(seq=seq, tick=stamp, lane=lane, mode=mode, value=value,
                                   predictions=self._predictions()))

    def signed(self, seq, stamp, value, *, opposing, included):
        previous = self.states['residual4']
        flat = super().signed(seq, stamp, value, opposing=opposing, included=included)
        if previous[2] > self.states['residual4'][2]:
            self.charged += 1
            self.over += previous[2] > previous[0]
        for name, words in self.extra.items():
            self.extra[name] = project(words, self.cap, value, name)
        self._observe(seq, stamp, None, value, previous)
        return flat

    def direct(self, seq, stamp, index, mode, value):
        previous = self.states['residual4']
        super().direct(seq, stamp, index, mode, value)
        opening = self.openings.get(5)
        if (index == 5 and opening and opening.get('next') == seq
                and opening['status'] == 'withdrawal'):
            # The inherited direct() has consumed the row. The parallel paths
            # have not. Compare the operand to their prior values only.
            self.debit = self.extra['staged'][2]
        for name, words in self.extra.items():
            self.extra[name] = resource(words, self.cap, index, mode, value)
        self._observe(seq, stamp, index, value, previous, mode)

    def close(self, until, words, *, gate='sample'):
        original = super().close(until, words, gate=gate)
        d = self.openings.get(5)
        entry = dict(seed=self.seed, until=until, section=self.section, receiver=self.receiver,
                     gate=gate, group=original['group'], writes=self.steps,
                     charged5=self.charged, over_primary=self.over,
                     first=self.first, first_half_difference=self.branch,
                     first_4_difference=original['divergence'], direct=dict(d) if d else None)
        if self.trace is not None:
            entry.update(initial=self.initial, capacity=self.cap, trace=self.trace)
        if d and d['status'] == 'withdrawal':
            entry['direct'].update(staged_before=self.debit,
                                   outcome=_decision(d['ordered_equal'], self.debit == d['observed']))
        if gate == 'sample':
            pred = self._predictions()
            matches = [name for name, v in pred.items() if equal(v, words)]
            changes = [name for name, v in pred.items() if not equal(v, pred['residual4'])]
            entry.update(observed=words, predictions=pred, matches=matches, different=changes,
                         outcome=_decision('residual4' in matches, 'staged' in matches))
        self.emit(entry)
        return original
