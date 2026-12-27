"""Compare one previously observed 03f2 word with distinct later records.

No choice between repeated signals. The first contradictory operand stays
a contradiction even if a later record, tag or snapshot would agree.
"""

from collections import Counter
from dataclasses import dataclass, field

from .score_signals import Point
from .spawn_tags import Tag


RESERVED = (0, 0xffffffff)


@dataclass(slots=True)
class Observation:
    at: Point
    kind: str
    actor: int
    peer: int
    signature: tuple
    tag: Tag
    binding: str
    peer_at: int | None = None
    same_side: bool | None = None
    controls: tuple | None = None
    checks: dict = field(default_factory=dict)
    closed_by: str | None = None
    close_seq: int | None = None
    destroy: int | None = None
    repeated: bool = False
    next_status: str | None = None
    next_seq: int | None = None

    @property
    def bound(self):
        return self.peer_at is not None

    def stop(self, seq, reason):
        if not self.closed_by:
            self.closed_by = reason
            self.close_seq = seq

    def observe(self, at, op, width, actual, header):
        if not self.bound or self.closed_by:
            return
        if op == 0x0415:
            labels = ('play',)
        elif op == 0x041e:
            labels = ('input',)
        elif width == 34:
            labels = ('header',) if self.kind == 'short' and at.stamp == header else ()
        elif self.kind == 'long':
            labels = ('signal', 'later') if at.stamp > self.at.stamp else ('signal',)
        else:
            labels = ('later',) if at.stamp > self.at.stamp else ()
        for name in labels:
            self.checks.setdefault(name, (at, actual))

    def checkpoint(self, status, seq=None):
        self.next_status, self.next_seq = status, seq


class Comparisons:
    """Keep denominators, deterministic example indices and one optional audit."""

    def __init__(self, selected=None):
        self.selected = selected
        self.detail = None
        self.counts = Counter()
        self.examples = {}

    def _sample(self, key, obs):
        if key not in self.examples or obs.at.seq < self.examples[key]:
            self.examples[key] = obs.at.seq

    def _check(self, obs, name):
        prefix = obs.kind + '.' + name
        at, actual = obs.checks.get(name, (None, None))
        if at is not None:
            status = 'equal' if actual == obs.peer else 'different'
            group = 'tied' if at.stamp == obs.at.stamp else 'later'
            if name != 'later':
                self.counts[f'{prefix}.{group}.{status}'] += 1
            if name in ('signal', 'header') and status == 'different':
                reason = ('self' if actual == obs.actor else
                          'reserved' if actual in RESERVED else 'other')
                self.counts[f'{obs.kind}.mismatch.{reason}'] += 1
            if actual == obs.actor:
                self.counts[prefix + '.self'] += 1
            if name in ('signal', 'header') and obs.controls:
                first, rotated = obs.controls
                for label, match in [('n', True), ('peer', actual == obs.peer),
                                     ('first', actual == first), ('rotated', actual == rotated)]:
                    self.counts[f'{obs.kind}.paired.{label}'] += int(match)
        elif obs.closed_by or not obs.bound:
            status = 'withheld'
            reason = obs.closed_by if obs.bound or obs.repeated else obs.binding
            self.counts[f'{prefix}.withheld.{reason}'] += 1
        else:
            status = 'unobserved'
        self.counts[prefix + '.' + status] += 1
        self.counts[f'{obs.kind}.{obs.binding}.{name}.{status}'] += 1
        self._sample(prefix + '.' + status, obs)
        return dict(status=status, seq=at.seq if at else None,
                    self_reference=actual == obs.actor if at else None)

    def finish(self, obs):
        label = obs.kind
        self.counts[label + '.rows'] += 1
        self.counts[label + '.binding.' + obs.binding] += 1
        if obs.destroy is not None:
            self.counts[label + '.destroy'] += 1
        if obs.repeated:
            self.counts[label + '.repeated_actor'] += 1
        if obs.same_side is not None:
            relation = 'same_side_byte' if obs.same_side else 'different_side_byte'
            self.counts[label + '.' + relation] += 1
        if obs.tag.state != 'first':
            self._sample('tag.' + obs.tag.state, obs)
        checks = {}
        if obs.peer not in RESERVED:
            self.counts[label + '.nonreserved'] += 1
            self.counts[label + '.next.' + obs.next_status] += 1
            self._sample(label + '.next.' + obs.next_status, obs)
            primary = 'signal' if label == 'long' else 'header'
            checks = {name: self._check(obs, name) for name in (primary, 'later', 'play', 'input')}
        if obs.at.seq == self.selected:
            self.detail = obs, checks
