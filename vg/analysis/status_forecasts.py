"""Predictions from an old section and a boundary stamp only.

Keys are never coalesced. The endpoint of a proposed run is a wire
prediction, not an effect lifetime, simulation clock or expiration event.
"""
from collections import defaultdict
from dataclasses import dataclass
import math

from .status_projections import TOLERANCE
from .status_spans import Span


def _block(span, life):
    if span.problem:
        return 'contested'
    if span.peer in (0, 0xffffffff):
        return 'reserved_peer'
    if not span.live(life):
        return 'lifetime'
    if span.op:
        return 'edited'
    if not 0 < span.timer < math.inf:
        return 'nonpositive'
    return None


@dataclass(frozen=True, slots=True)
class Chain:
    latest: Span
    reason: str | None
    current: Span | None = None
    before: Span | None = None
    margin: float | None = None
    switches: int = 0
    edge: bool = False
    positive: bool = False
    longest: Span | None = None
    long_positive: bool = False

    def forecast(self, first):
        if self.positive and self.current.signature == first.signature:
            return self.current.seq

    def long_forecast(self, first):
        if self.long_positive and self.longest.signature == first.signature:
            return self.longest.seq


def _chain(anchors, life, stamp, contested):
    """Restart after a nonpositive predecessor margin, including in the middle."""
    latest = anchors[-1]
    if contested:
        return Chain(latest, 'contested')
    current = longest = anchors[0]
    longest_end = current.stamp + current.timer
    before = previous = margin = None
    switches = 0
    tail = latest.timer - (stamp - latest.stamp)
    edge = abs(tail) <= TOLERANCE
    for s in anchors:
        reason = _block(s, life)
        if reason:
            return Chain(latest, reason)
        if previous is not None:
            if s.width == 34:
                return Chain(latest, 'multiple_headers')
            if s.stamp <= previous.stamp:
                return Chain(latest, 'signal_tie')
            gap = previous.timer - (s.stamp - previous.stamp)
            edge |= abs(gap) <= TOLERANCE
            if gap <= 0:
                before, current, margin = previous, s, gap
                switches += 1
            # Separate control: never shorten the projected end.
            if longest_end <= s.stamp:
                longest = s
            longest_end = max(longest_end, s.stamp + s.timer)
        previous = s
    return Chain(latest, None, current, before, margin, switches, edge, tail > 0,
                 longest, longest_end > stamp)


@dataclass(frozen=True, slots=True)
class Prediction:
    first: Span
    source: Span
    peer: Span
    kind: Span
    narrow: Chain
    owner: Chain
    candidate: Span | None
    reason: str | None
    v5: float
    estimate: float
    previous: float


def _suffix(anchors, source, life, contested):
    """A different +4 may affect the numeric test without changing its target."""
    if contested:
        return 'contested'
    latest = anchors[-1]
    if latest is source and anchors[-2].stamp < source.stamp:
        return 'no_later_signal'
    later = None
    for s in reversed(anchors):
        if s.stamp < source.stamp:
            break
        if later and s.stamp >= later.stamp:
            return 'signal_tie'
        reason = _block(s, life)
        if reason:
            return reason
        if s.width != source.width:
            return 'variant_change'
        if s.timer != source.timer:
            return 'timer_change'
        if s.quantity != source.quantity:
            return 'quantity_change'
        later = s
    return None


class Forecasts:
    """Shared ordered indexes, built once per seam. No access to the answer."""

    def __init__(self, old, stamp, previous_stamp):
        self.old, self.stamp, self.previous = old, stamp, previous_stamp
        self.by_owner = defaultdict(list)
        self.peer, self.kind, self.chains = {}, {}, {}
        self.contested = {(a, kind) for a, _, kind in old.contested}
        for s in old.keys.values():
            self.by_owner[s.owner, s.kind].append(s)
            if s.width != 34:
                self.peer[s.peer, s.kind] = self.kind[s.kind] = s

    def choose(self, first):
        """Called only for the first anchor of a v5 renewal."""
        family = self.old.groups[first.signature]
        source = family[-1]
        key = first.owner, first.kind
        anchors = self.by_owner[key]
        contested = key in self.contested
        life = self.old.life
        if key not in self.chains:
            self.chains[key] = _chain(anchors, life, self.stamp, contested)
        owner = self.chains[key]
        narrow = (owner if len(anchors) == len(family) and not contested else
                  _chain(family, life, self.stamp, first.signature in self.old.contested))
        reason = _suffix(anchors, source, life, contested)
        candidate = None if reason else owner.latest
        v5 = source.timer - (self.stamp - source.stamp)
        estimate = candidate.timer - (self.stamp - candidate.stamp) if candidate else v5
        return Prediction(first, source, self.peer[source.peer, source.kind], self.kind[source.kind],
                          narrow, owner, candidate, reason, v5, estimate, self.previous)
