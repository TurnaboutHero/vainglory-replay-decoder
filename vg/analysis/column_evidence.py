"""Bounded comparisons of adjacent 03f3 numeric words.

The first step measures an increment for the same recording-local subject.
A later step can test it. The selector is a companion write, not the
increment itself. No ability labels or gameplay effect tables are used.
"""
from bisect import bisect_left
import math
import struct

from vg.core.native_gold import _float32


OFFSETS = (190, 194, 198, 202, 206, 210, 294, 322)
_LANES = {(7, 1): 1, (7, 2): 2, (8, 1): 4}
_TOLERANCE = 1e-4


def decode_columns(payload):
    if len(payload) not in (746, 750):
        return None
    words = tuple(struct.unpack_from('>f', payload, i)[0] for i in OFFSETS)
    level = words[6]
    if (all(math.isfinite(v) for v in words) and words[5] == 0
            and level.is_integer() and 1 <= level <= 12 and words[7] > 0):
        return words


def _combined(words):
    a, b, c, d, e = words[:5]
    return ((a + b) * (1 + c) + d + e) / 2


def adjust(reference, scalar, weight, delta):
    """Return a competing input magnitude only when the denominator is supported."""
    if not all(math.isfinite(z) and z > 0 for z in (reference, scalar, weight)):
        return None
    base = scalar * weight
    if not 0 < base < math.inf:
        return None
    denominator = 1 + (reference / base) * (delta / 100)
    if math.isfinite(denominator) and denominator > 0:
        result = reference / denominator
        if math.isfinite(result) and result > 0:
            return result


class Channel:
    """One section. A repeated word is still a fresh write."""

    def __init__(self, seq, player, seed):
        self.seq, self.player, self.seed = seq, player, seed
        self.rate = self.learned = self.block = None
        self.stamps, self.indices, self.pairs = [], [], []
        self.history = [seed]
        self.counts = dict.fromkeys(_LANES.values(), 0)

    def append(self, seq, stamp, payload, *, paired=False):
        if self.block is not None:
            return
        if len(payload) != 22:
            self.block = 'width'
            return dict(anchor=self.seq, reason=self.block)
        value, key, layer, mode = struct.unpack_from('>fBBB', payload, 8)
        if key not in (7, 8, 39, 40):
            return
        lane = _LANES.get((key, layer))
        state = list(self.history[-1])
        if not math.isfinite(value):
            self.block = 'nonfinite'
        elif lane is not None and mode == 0:
            try:
                state[lane] = _float32(state[lane] + value)
            except ValueError:
                self.block = 'overflow'
            self.counts[lane] += 1
        elif (key, layer, mode) == (39, 0, 1) and paired and value > 0 and state[6] < 12:
            self.pairs.append(seq)
            if self.rate:
                try:
                    for col, delta in zip((0, 3), self.rate):
                        state[col] = _float32(state[col] + delta)
                except ValueError:
                    self.block = 'overflow'
            state[6] += 1
            state[7] = value
        else:
            self.block = 'unsupported_write'
        if self.block:
            return dict(anchor=self.seq, reason=self.block)
        self.stamps.append(stamp)
        self.indices.append(seq)
        self.history.append(tuple(state))
        return dict(anchor=self.seq, offset=OFFSETS[lane] if lane is not None else 322,
                    request=seq - 1 if key == 39 else None, value=state[lane if lane is not None else 7])

    def change(self, earlier, now):
        """Use only strict prefixes at both cutoffs. Never carry a tied baseline."""
        if self.block or earlier >= now:
            return dict(status='unsupported')
        a, b = (bisect_left(self.stamps, t) for t in (earlier, now))
        if a < len(self.stamps) and self.stamps[a] == earlier:
            return dict(status='prior_tie')
        if self.pairs and not self.rate and b and self.indices[b - 1] >= self.pairs[0]:
            return dict(status='no_prior_step')
        if a == b:
            return dict(status='quiet')
        writes = self.indices[a:b]
        paired = bisect_left(self.pairs, writes[0]) < bisect_left(self.pairs, writes[-1] + 1)
        return dict(status='changed', anchor=self.seq, writes=writes, pair=paired,
                    learned=self.learned if paired else None,
                    delta=_combined(self.history[b]) - _combined(self.history[a]))

    def compare(self, successor):
        """Close before learning. The next anchor never edits an earlier forecast."""
        if self.block or self.player != successor.player:
            return dict(status='unsupported')
        if len(self.pairs) > 1:
            return dict(status='multiple')
        observed = successor.seed
        predicted = self.history[-1]
        delta = [observed[i] - self.seed[i] for i in (0, 3)]
        active = bool(self.pairs)
        lanes = [dict(offset=OFFSETS[i], writes=count, equal=predicted[i] == observed[i],
                      predicted=predicted[i], observed=observed[i]) for i, count in self.counts.items()
                 if count or observed[i] != self.seed[i]]
        link = dict(status='checked', anchor=self.seq, pair=self.pairs[0] if active else None,
                    level_equal=observed[6] == predicted[6], companion_equal=observed[7] == predicted[7],
                    lanes=lanes, rate_test='unknown', seen_delta=delta)
        if not link['level_equal'] or not link['companion_equal']:
            return link
        if not active:
            if delta == [0, 0]:
                successor.rate, successor.learned = self.rate, self.learned
            else:
                link['status'] = 'unexplained_change'
            return link
        if self.rate:
            exact = all(predicted[i] == observed[i] for i in (0, 3))
            close = all(abs(a - b) <= _TOLERANCE for a, b in zip(self.rate, delta))
            link.update(rate_test='true' if close else 'false', exact=exact, expected_delta=list(self.rate),
                        learned=self.learned)
            if not close:
                return link
        if min(delta) > 0:
            successor.rate, successor.learned = tuple(delta), [self.seq, successor.seq]
        return link
