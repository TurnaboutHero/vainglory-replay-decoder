"""Earlier status words and cross-recipient controls for scale comparisons.

All dictionaries in this module are section local. A neutral coefficient is
a null hypothesis, never a statement that a game effect was absent.
"""
from collections import Counter, defaultdict
from dataclasses import dataclass
import math


KIND = 217
FACTOR = 6 / 5


def factor(sample, *, stale=False):
    if sample['state'] == 'held':
        return None
    if sample['state'] == 'inside' or stale and sample['state'] == 'elapsed':
        return FACTOR
    return 1.


@dataclass(frozen=True, slots=True)
class _Signal:
    seq: int
    stamp: float
    timer: float | None


class Markers:
    """Owner is a spawn row. Stage a whole timestamp before exposing its words."""

    def __init__(self):
        self.stamp = None
        self.latest = {}
        self.held = {}
        self.owners = {}
        self.pending = {}
        self.counts = Counter()
        self.problems = {}
        self.unsupported = False

    def advance(self, stamp):
        if stamp != self.stamp:
            self.latest.update(self.pending)
            self.held.update(self.problems)
            self.pending.clear()
            self.counts.clear()
            self.problems.clear()
            self.stamp = stamp

    def _hold(self, owner, reason):
        self.problems.setdefault(owner, reason)

    def conflict(self, key):
        if key in self.owners:
            self._hold(self.owners[key], 'reused_key')

    def edit(self, key):
        if key in self.owners:
            self._hold(self.owners[key], 'edited_key')

    def mark(self, seq, owner, key, timer, reason):
        self.conflict(key)
        if key in self.owners:
            self._hold(owner, 'reused_key')
        self.owners[key] = owner
        self.counts[owner] += 1
        if self.counts[owner] > 1:
            self._hold(owner, 'tied_markers')
        # Use the +0 word alone. Missing +4 or a coincident peer birth
        # cannot establish a peer relation but do not change the +0 bytes.
        if reason not in (None, 'spawn_tie', 'peer_missing'):
            self._hold(owner, reason)
        if timer is None or not 0 < timer < math.inf:
            self._hold(owner, 'unsupported_timer')
        self.pending[owner] = _Signal(seq, self.stamp, timer)

    def read(self, owner):
        return self._sample(self.latest.get(owner), self.held.get(owner), self.stamp, self.counts[owner])

    def before_next_tick(self, owner, stamp):
        """Preview prior markers without advancing the v10 observer."""
        if self.stamp is not None and stamp <= self.stamp:
            raise ValueError('checkpoint must precede the next tick')
        return self._sample(self.pending.get(owner, self.latest.get(owner)),
                            self.problems.get(owner, self.held.get(owner)), stamp, 0)

    def _sample(self, old, held, stamp, same_stamp):
        reason = 'unsupported_width' if self.unsupported else held
        remaining = None
        if reason:
            state = 'held'
        elif old:
            remaining = old.timer - (stamp - old.stamp)
            state = 'inside' if remaining > 0 else 'elapsed'
        else:
            state = 'unseen'
        return dict(marker=old.seq if old else None, remaining=remaining, state=state,
                    same_stamp=same_stamp, reason=reason)


@dataclass(frozen=True, slots=True)
class _Sample:
    seq: int
    stamp: float
    raw: float
    normal: float | None


class Transfers:
    """Two other non-player spawns. Never backfill a missing v9 prediction."""

    def __init__(self):
        self.cache = defaultdict(dict)

    def add(self, key, seq, target, stamp, raw, weight):
        bucket = self.cache[key]
        bucket.pop(target, None)
        bucket[target] = _Sample(seq, stamp, raw, raw / weight if weight else None)

    def propose(self, key, target, stamp, scalar, weight):
        samples = []
        bucket = self.cache.get(key, {})
        for spawn in reversed(bucket):
            item = bucket[spawn]
            if stamp - item.stamp > 5.:
                break
            if spawn != target and item.stamp < stamp:
                samples.append(item)
                if len(samples) == 2:
                    break
        result = dict(inputs=[s.seq for s in samples], expected=None, control=None, reason=None)
        if len(samples) < 2:
            result['reason'] = 'insufficient'
        elif samples[0].stamp == samples[1].stamp:
            result['reason'] = 'tied_samples'
        elif not weight or any(s.normal is None for s in samples):
            result['reason'] = 'held_sample'
        elif not math.isclose(samples[0].normal, samples[1].normal, rel_tol=2e-6, abs_tol=1e-5):
            result['reason'] = 'disagreement'
        else:
            result.update(expected=samples[0].normal * scalar * weight, control=samples[0].raw * scalar)
        return result
