"""Compare a D pair, vector records and adjacent health observations.

Continue a roster slot across freshly bound headers. Never equate this
with a continuous lifetime, real movement or an observed revival.
"""
from collections import Counter
from dataclasses import dataclass
import math
import struct

from .combat_pools import observed
from .score_signals import Point, UNIT, WIDTHS, word


_OPS = {**WIDTHS, 0x0409: (22,), 0x0431: (6,), 0x0434: (14,)}
_VECTORS = (0x0409, 0x0432)


def _vector(p, offset):
    values = struct.unpack_from('>fff', p, offset)
    return bytes(p[offset:offset + 12]) if all(map(math.isfinite, values)) else None


def _horizontal(left, right):
    return left[:4] == right[:4] and left[8:] == right[8:]


@dataclass(slots=True)
class _Route:
    action: Point
    death: Point | None = None
    marker: Point | None = None
    peer: Point | None = None
    triple: bytes | None = None
    reason: str | None = None

    def hold(self, reason):
        self.reason = self.reason or reason

    def note(self, at, op, p):
        if op == 0x041c:
            if self.death or not self.action.covers(at) or UNIT(p)[2:] != (1., 42, 0, 0):
                self.hold('counter')
            else:
                self.death = at
            return
        if not self.death or at.stamp <= self.death.stamp:
            self.hold('order')
        if op == 0x0431:
            if self.marker:
                self.hold('repeat_marker')
            self.marker = at
        if op == 0x0409:
            if self.peer:
                self.hold('repeat_peer')
            self.peer = at
            self.triple = _vector(p, 4)
            if self.triple is None:
                self.hold('nonfinite')


@dataclass(slots=True)
class _Anchor:
    section: int
    point: Point
    signature: tuple
    initial: bytes | None
    hp: float | None
    cap: float | None
    route: _Route | None = None
    vector: Point | None = None
    code: str | None = None
    other: bool = False


class Returns:
    """Compare the only 0409 between an ordered 0430 + D and 0432.

    The D pair must be established inside one section. A marker (0431)
    is optional. Missing, repeated or simultaneous vectors are not hits.
    No requirement of a later health match is used to pick any operand.
    """

    def __init__(self, *, retain=True):
        self.retain = retain
        self.section = None
        self.counts = Counter()
        self.rows = {}
        self.spans = {}

    def summary(self):
        return dict(counts=dict(self.counts), pending=sum(s.route is not None for s in self.spans.values()),
                    respawn=None, recall=None, world_position=None, applied_heal=None)

    def _emit(self, seq, label, **values):
        if self.retain:
            self.rows.setdefault(seq, {})[label] = values

    def _health(self, at, name, old, hp, cap):
        if old.other or old.vector is None or old.hp is None or hp is None or old.cap != cap:
            return
        if not old.point.stamp < old.vector.stamp < at.stamp:
            return
        key = old.code + ('.zero' if old.hp == 0 else '.positive')
        self.counts[key + '.checks'] += 1
        self.counts[key + '.cap'] += hp == cap
        self.counts[key + '.unchanged'] += hp == old.hp
        self._emit(at.seq, 'return_check', player=name, opening=old.point.seq, vector=old.vector.seq,
                   code=old.code, before=old.hp, after=hp, cap=cap)

    def _spawn(self, at, p, section, book):
        key = word(p, 8)[0]
        old = self.spans.pop(key, None)
        name = book.players.get(key)
        entry = book.active.get(key)
        if not name or not entry or entry.origin.seq != at.seq:
            return
        try:
            hp, cap = observed(p)
            hp = hp[0]
        except (ValueError, OverflowError):
            hp = cap = None
        signature = (name, entry.team, bytes(p[:8]))
        new = _Anchor(section, at, signature, None, hp, cap)
        if (old and old.section + 1 == section and old.signature == signature and len(p) == 746
                and at.stamp > old.point.stamp):
            new.initial = old.initial
            new.route = old.route
            if new.route and not new.route.death:
                new.route.hold('section')
            self._health(at, name, old, hp, cap)
        elif section == 0 and len(p) == 750:
            new.initial = _vector(p, 18)
        self.spans[key] = new

    def _compare(self, code, current, route):
        if code != '0432' or not route.peer:
            return None, None
        order = 'missing'
        if route.marker:
            if route.marker.stamp == route.peer.stamp:
                order = 'tied'
            else:
                order = 'before' if route.marker.seq < route.peer.seq else 'after'
        self.counts['marker.' + order] += 1
        equal = current == route.triple
        self.counts['peer.checks'] += 1
        self.counts['peer.exact'] += equal
        self.counts['peer.xz'] += _horizontal(current, route.triple)
        return equal, order

    def _observe_vector(self, at, op, p, span):
        code = format(op, '04x')
        # A single 0409 may precede a 0432 in the same anchor interval.
        if span.vector and not (span.code == '0409' and op == 0x0432 and span.vector.stamp < at.stamp):
            span.other = True
        span.vector, span.code = at, code
        prior = span.initial
        current = _vector(p, 4)
        xz = None
        self.counts[code + '.observed'] += 1
        if current and prior:
            xz = _horizontal(current, prior)
            self.counts[code + '.initial'] += 1
            self.counts[code + '.xz'] += xz
            self.counts[code + '.xyz'] += current == prior
        route = span.route
        if not current:
            span.other = True
        if route:
            route.note(at, op, p)
            if op == 0x0432 and any(v and at.stamp <= v.stamp for v in (route.marker, route.peer)):
                route.hold('order')
        reason = 'nonfinite' if not current else route.reason if route else None
        paired = route is not None and reason is None
        status = 'held' if reason else 'paired' if paired else 'no_pair'
        self.counts[code + '.' + status] += 1
        equal, order = self._compare(code, current, route) if paired else (None, None)
        self._emit(at.seq, 'return_vector', code=code, player=span.signature[0],
                   initial_xz=xz, status=status, reason=reason, anchor=span.point.seq,
                   action=route.action.seq if paired else None, death=route.death.seq if paired else None,
                   peer=route.peer.seq if equal is not None else None, equal=equal, marker_order=order,
                   marker=route.marker.seq if paired and route.marker else None,
                   elapsed=at.stamp - route.death.stamp if paired else None)
        if op == 0x0432:
            span.route = None

    def observe(self, seq, section, record, scores, combat, context, *, gap=False):
        if scores.unavailable or scores.book.limit is None:
            return
        if gap or self.section not in (section, section - 1):
            self.spans.clear()
        self.section = section
        op, p = record.opcode, record.payload
        if op not in _OPS:
            return
        if len(p) not in _OPS[op]:
            self.spans.clear()
            self.counts['width'] += 1
            return
        at = Point(seq, record.timestamp, scores.tick)
        if op == 0x03f3:
            return self._spawn(at, p, section, scores.book)
        key = word(p, 8 if op == 0x03f2 else 0)[0]
        span = self.spans.get(key)
        if not span:
            return
        if op in (0x03f2, 0x040b) or span.section != section:
            self.spans.pop(key)
            return
        if op in _VECTORS:
            if at.stamp <= span.point.stamp:
                self.spans.pop(key)
                self.counts['edge'] += 1
                return
            self._observe_vector(at, op, p, span)
        elif op == 0x0430:
            if span.route:
                span.route.hold('repeat_action')
            else:
                span.route = _Route(at)
            if at.stamp <= span.point.stamp:
                span.route.hold('edge')
            span.other = True
        elif op == 0x0431 and span.route:
            span.route.note(at, op, p)
        elif op == 0x041c and p[12] == 42:
            if span.route:
                span.route.note(at, op, p)
            span.other = True
        elif (op in (0x041e, 0x0434) or (op == 0x041c and p[12] == 0)
              or (op == 0x041d and p[8] in (0, 1, 4, 5))):
            span.other = True
