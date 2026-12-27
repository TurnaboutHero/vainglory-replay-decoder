"""One replay-local resource-2 experiment, independent of combat and UI state.

Predict the stored +122 word from a *previous* 03f3 and observed operands.
All paths run in parallel. The next header supplies only the scoring target.
"""
import math
import struct

from vg.core.native_gold import _float32 as f32


def read_seed(p):
    if len(p) not in (746, 750):
        return None
    hp, = struct.unpack_from('>f', p, 42)
    value, base, bonus, scale, alternate = struct.unpack_from('>5f', p, 122)
    try:
        cap = f32(base + bonus)
    except ValueError:
        return None
    if not (0 <= hp < math.inf and cap > 0 and 0 <= value <= cap
            and scale == 0 and alternate == 0):
        return None
    return value, cap, hp > 0


_PATHS = ('ordered', 'omit_negative', 'always_open', 'no_refill', 'late_clamp',
          'round_at_end', 'unchanged')


class Window:
    """One actor, one pair of adjacent headers. Numeric hypotheses only."""

    def __init__(self, start, payload):
        self.start = start
        self.signals = set()
        self.negative = self.accepted = self.writes = 0
        seed = read_seed(payload)
        self.reason = None if seed else 'unsupported_seed'
        if seed:
            value, self.cap, self.open = seed
            self.paths = dict.fromkeys(_PATHS, value)
            if not self.open:
                self.signals.add('started_closed')

    def signal(self, kind):
        if kind not in ('close', 'reset', 'capacity', 'level'):
            raise ValueError('unsupported signal')
        self.signals.add(kind)
        if self.reason:
            return
        if kind == 'close':
            self.open = False
        elif kind == 'reset':
            self.open = True
            for key in self.paths:
                if key not in ('unchanged', 'no_refill'):
                    self.paths[key] = self.cap

    def _limit(self, value):
        return max(0., min(self.cap, value))

    def write(self, operand, mode=0):
        """Suppress ADDs while closed. SET is a separate, untrained path."""
        self.writes += 1
        debit = mode == 0 and operand < 0
        self.negative += int(debit)
        if self.reason:
            return
        if mode not in (0, 1) or not math.isfinite(operand):
            self.reason = 'unsupported_write'
            return
        if mode:
            self.signals.add('set')
        if debit and self.open:
            self.accepted += 1
        try:
            for key, previous in self.paths.items():
                if key == 'unchanged' or key == 'omit_negative' and debit:
                    continue
                if not self.open and mode == 0 and key != 'always_open':
                    continue
                new = operand if mode else previous + operand
                if key != 'round_at_end':
                    new = f32(new)
                self.paths[key] = new if key == 'late_clamp' else self._limit(new)
        except ValueError:
            # An invalid control cannot silently reduce only its own denominator.
            self.reason = 'unsupported_write'

    def score(self, stop, target):
        """Never reject on the basis of agreement or the *next* capacity."""
        out = dict(start=self.start, stop=stop, writes=self.writes, negative=self.negative,
                   negative_applied_by_model=self.accepted, flags=sorted(self.signals))
        if self.reason:
            return dict(out, stratum=self.reason)
        if len(target) not in (746, 750):
            return dict(out, stratum='bad_target')
        observed, = struct.unpack_from('>f', target, 122)
        if not math.isfinite(observed):
            return dict(out, stratum='bad_target')
        if self.signals & {'level', 'capacity', 'set'}:
            group = 'changed_input'
        else:
            group = 'gate' if self.signals else 'steady'
        values = dict(self.paths)
        values['late_clamp'] = self._limit(values['late_clamp'])
        values['round_at_end'] = f32(values['round_at_end'])
        # Bit comparison includes signed zero, with no fitted tolerance.
        equal = {key: struct.pack('>f', v) == target[122:126] for key, v in values.items()}
        following = read_seed(target)
        return dict(out, stratum=group, observed=observed, predicted=values, exact=equal,
                    cap_changed=None if following is None else following[1] != self.cap)
