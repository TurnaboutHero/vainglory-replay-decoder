"""Receiver-side probes for the optional source accounting companion audit.

All states are predictions from the preceding rows. No future observation
chooses a transition. The regular combat decoder continues to use impact().
"""
from vg.analysis.combat_pools import equal, impact, resource
from vg.analysis.impact_accounting import _replacement
from vg.core.native_gold import _float32 as f32


MODELS = ('legacy', 'residual4', 'plain', 'retain4', 'retain5', 'debit_both',
          'omit_positive', 'omit_opposing_positive', 'omit_direct_zero')


def residual_step(state, cap, value):
    """Debit 4 by the difference between two binary32 operands.

    The existing split already rounds the residual for the other two
    components. Only the write to 4 can differ on this step.
    """
    after = impact(state, cap, value)
    if value >= 0 or not state[0] or not state[1]:
        return after
    remaining = f32(min(0., value + state[1]))
    used = f32(remaining - value)
    return after[0], max(0., f32(state[1] - used)), after[2]


def _signed(name, state, cap, value, opposing):
    if name in ('legacy', 'plain'):
        return impact(state, cap, value, split=name == 'legacy')
    if value > 0 and (name == 'omit_positive' or name == 'omit_opposing_positive' and opposing):
        return state
    h, a, b = residual_step(state, cap, value)
    if name == 'debit_both' and value < 0:
        h = impact(state, cap, value, split=False)[0]
    return h, state[1] if name == 'retain4' else a, state[2] if name == 'retain5' else b


class Receiver:
    """One subject from one header to the next header or the first cut."""

    def __init__(self, seed, section, receiver, words, cap):
        self.seed, self.section, self.receiver = seed, section, receiver
        self.initial, self.cap = words, cap
        self.states = dict.fromkeys(MODELS, words)
        self.stamp = self.divergence = None
        self.head = words
        self.first_direct = set()
        self.openings = {}
        self.opposing = self.separated = self.steps = 0

    def _before(self, stamp):
        self.steps += 1
        if self.stamp != stamp:
            self.stamp = stamp
            self.head = self.states['residual4']

    def signed(self, seq, stamp, value, *, opposing, included):
        """Return whether a source input had a flat live primary and a 4 debit."""
        self._before(stamp)
        before = self.states['legacy']
        for name, state in self.states.items():
            self.states[name] = _signed(name, state, self.cap, value, opposing)
        after = self.states['legacy']
        other = self.states['residual4']
        if self.divergence is None and not equal(after, other):
            self.divergence = dict(seq=seq, before=before, value=value, legacy=after, residual4=other)
        if not included:
            return False
        # Freeze membership using only the predecessor model. Even a one-bit
        # change in a later step must never migrate a sample between groups.
        self.opposing += 1
        self.separated += _replacement((before, after), -value) is not None
        return before[0] == after[0] > 0 and before[1] > after[1]

    def _direct_probe(self, seq, lane, mode, value):
        # Only the first direct same-lane write from an observed zero may
        # open a comparison. The very next direct write consumes the probe.
        col = lane - 3
        if lane not in self.first_direct:
            self.first_direct.add(lane)
            if not self.initial[col] and not mode and value > 0:
                self.openings[lane] = dict(lane=lane, grant=seq, amount=value)
            return
        entry = self.openings.get(lane)
        if not entry or 'next' in entry:
            return
        entry['next'] = seq
        if mode or value >= 0:
            entry['status'] = 'set' if mode else 'nonnegative'
            return
        current = self.states['residual4'][col]
        head = self.head[col]
        band = 'untouched' if current == entry['amount'] else 'partial' if current else 'zero'
        entry.update(status='withdrawal', observed=-value, band=band,
                     ordered=current, group_head=head,
                     ordered_equal=current == -value, head_equal=head == -value)

    def direct(self, seq, stamp, index, mode, value):
        self._before(stamp)
        if index in (4, 5):
            self._direct_probe(seq, index, mode, value)
        for name, state in self.states.items():
            if name != 'omit_direct_zero' or index != 0:
                self.states[name] = resource(state, self.cap, index, mode, value)

    def close(self, until, words, *, gate='sample'):
        group = 'exposed' if self.separated else 'control' if self.opposing else 'other'
        for entry in self.openings.values():
            entry.setdefault('status', 'cut' if gate == 'cut' else 'missing')
        result = dict(seed=self.seed, section=self.section, receiver=self.receiver,
                      group=group, until=until, gate=gate, opposing=self.opposing,
                      separated=self.separated, steps=self.steps, divergence=self.divergence,
                      openings=list(self.openings.values()))
        if gate == 'sample':
            baseline = self.states['residual4']
            result.update(observed=words, predictions=self.states,
                          exact=[name for name, v in self.states.items() if equal(v, words)],
                          differs=[name for name, v in self.states.items() if not equal(v, baseline)])
        return result
