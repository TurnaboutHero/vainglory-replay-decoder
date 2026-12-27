"""One section of ordered status words, never a table of active game effects."""
from collections import defaultdict
from dataclasses import dataclass
import math
import struct


ANCHORS = {0x043e: (22,), 0x043f: (34, 38)}
EDITS = {0x0441: 'timer_word', 0x0443: 'quantity_word', 0x0445: 'marker_445',
         0x0446: 'marker_446', 0x0447: 'subtract_word'}
STATUS_OPS = frozenset(ANCHORS) | EDITS.keys()
_RESERVED = (0, 0xffffffff)


@dataclass(slots=True)
class Span:
    seq: int
    stamp: float
    width: int
    owner: int
    peer: int
    kind: int
    timer: float
    quantity: int | None
    last: int
    time: float
    estimate: int | None
    problem: str | None = None
    op: int = 0
    marker: int = 0
    reset: tuple | None = None
    assigned: int | None = None
    subtracted: int = 0
    last_subtraction: int = 0

    @property
    def signature(self):
        return self.owner, self.peer, self.kind

    @property
    def group(self):
        if self.op in (0x0445, 0x0446):
            return 'last445' if self.op == 0x0445 else 'last446'
        if self.marker:
            return 'after445' if self.marker == 0x0445 else 'after446'
        return 'edited' if self.op else 'plain'

    def live(self, life):
        return life.get(self.owner) and (self.peer in _RESERVED or life.get(self.peer))


class Section:
    """Evidence lasts at most to the next header. A later row cannot repair a binding."""

    def __init__(self, number, stamp, life, counts, retain):
        self.number, self.stamp, self.life = number, stamp, life
        self.counts = counts
        self.retain = retain
        self.keys = {}
        self.auxiliary = {}
        self.early = set()
        self.groups = defaultdict(list)
        self.contested = set()
        self.hard_conflicts = set()
        self.recent = []
        self.has_header = self.unsupported = False

    def observe(self, seq, record):
        op, p, stamp = record.opcode, record.payload, record.timestamp
        self.counts['rows'] += 1
        if op in ANCHORS and len(p) in ANCHORS[op]:
            return self._open(seq, stamp, p)
        if op in EDITS and len(p) == 14:
            return self._edit(seq, stamp, op, p)
        # An unknown form may contain an unmodelled mutation. Do not use
        # its offsets, and do not bridge it when scoring a later header.
        self.unsupported = True
        self.counts['unsupported_width'] += 1
        return dict(role='unknown', reason='unsupported_width') if self.retain else None

    def _open(self, seq, stamp, p):
        width = len(p)
        a, b, timer, key, kind = struct.unpack_from('>IIeIH', p)
        quantity = struct.unpack_from('>H', p, 16)[0] if width != 22 else None
        owner, peer = self.life.get(a), self.life.get(b)
        role = 'header' if width == 34 else 'signal'
        timer_kind = ('nonfinite' if not math.isfinite(timer) else 'positive' if timer > 0
                      else 'negative' if timer < 0 else 'zero')
        self.counts[str(width) + '.rows'] += 1
        self.counts[str(width) + '.' + timer_kind] += 1
        span = Span(seq, stamp, width, a, b, kind, timer, quantity, seq, stamp, quantity)
        family = self.groups[span.signature]
        previous = family[-1].seq if family else None
        if width == 34 and stamp == self.stamp:
            self.has_header = True
        if key in _RESERVED:
            span.problem = 'reserved_key'
        elif key in self.keys:
            old = self.keys[key]
            old.problem = span.problem = 'reused_key'
            self.contested.add(old.signature)
            self.hard_conflicts.add((old.owner, old.kind))
        elif self.unsupported:
            span.problem = 'unsupported_prefix'
        elif key in self.early:
            span.problem = 'earlier_update'
        elif not owner:
            span.problem = 'owner_missing'
        elif b not in _RESERVED and not peer:
            span.problem = 'peer_missing'
        elif width == 34 and stamp != self.stamp:
            span.problem = 'outside_header'
        elif width != 34 and (owner.stamp == stamp or peer and peer.stamp == stamp):
            span.problem = 'spawn_tie'

        if span.problem:
            self.contested.add(span.signature)
            if span.problem != 'spawn_tie':
                self.hard_conflicts.add((a, kind))
            self.counts['open.' + span.problem] += 1
        else:
            self.counts['open.bound'] += 1
        if key not in _RESERVED and key not in self.keys:
            self.keys[key] = span
            family.append(span)
            self.recent = [(key, span), *self.recent[:1]]
        if self.retain:
            return dict(role=role, owner_spawn=owner.seq if owner else None, peer_spawn=peer.seq if peer else None,
                        reserved_peer=b in _RESERVED, signature_prior=previous, reason=span.problem,
                        timer=timer if math.isfinite(timer) else None, timer_kind=timer_kind, quantity=quantity)

    def _edit(self, seq, stamp, op, p):
        who, key, value, tail = struct.unpack_from('>IIIH', p)
        prefix = format(op, 'x') + '.'
        self.counts[prefix + 'rows'] += 1
        span = self.keys.get(key)
        if not span:
            self.early.add(key)
            self.counts[prefix + 'unobserved'] += 1
            return dict(role=EDITS[op], reason='unobserved') if self.retain else None
        # Selection uses +4 alone. Include contradictions in the raw table
        # before the stricter actor, ordering and lifetime checks.
        self.counts[prefix + 'checks'] += 1
        self.counts[prefix + 'owner_equal'] += who == span.owner
        self.counts[prefix + 'peer_equal'] += who == span.peer
        for other, prior in self.recent:
            if other != key:
                self.counts[prefix + 'shift_checks'] += 1
                self.counts[prefix + 'shift_equal'] += who == prior.owner
                self.counts[prefix + 'with_shift_equal'] += who == span.owner
                break
        timer = struct.unpack_from('>f', p, 8)[0] if op == 0x0441 else None
        if not span.problem:
            if self.unsupported:
                span.problem = 'unsupported_prefix'
            elif who != span.owner:
                span.problem = 'owner_conflict'
            elif not span.live(self.life):
                span.problem = 'lifetime'
            elif stamp <= span.time:
                span.problem = 'same_tick'
            elif (tail or (timer is not None and not math.isfinite(timer))
                  or (op in (0x0445, 0x0446) and value) or (op == 0x0443 and value > 65535)
                  or (op == 0x0447 and not 0 < value <= 65535)):
                span.problem = 'unsupported_operand'
            elif op == 0x0447 and span.estimate is not None and value > span.estimate:
                span.problem = 'underflow'
        reason = span.problem or ('after_marker' if span.marker else None)
        before = None if reason else span.estimate
        previous = span.last
        if stamp == span.time:
            self.counts[prefix + 'tied'] += 1
        if reason or op in (0x0445, 0x0446):
            span.estimate = None
        elif op == 0x0441:
            span.reset = seq, stamp, timer
        elif op == 0x0443:
            span.estimate = span.assigned = value
        elif op == 0x0447:
            span.subtracted += value
            span.last_subtraction = value
            if before is not None:
                span.estimate -= value
        if op in (0x0445, 0x0446):
            span.marker = op
        span.last, span.time, span.op = seq, stamp, op
        self.counts[prefix + (reason or 'ordered')] += 1
        if self.retain:
            return dict(role=EDITS[op], reason=reason, opening=span.seq, previous=previous,
                        owner_equal=who == span.owner, quantity_before=before, quantity_after=span.estimate)
