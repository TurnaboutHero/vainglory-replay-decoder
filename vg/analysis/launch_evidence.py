"""Pre-register an ordered 040d / 041e comparison on earlier non-roster actors.

The proposed recipient, two numeric controls and ratio are frozen *before*
any subsequent input. This is neither trajectory recovery nor a damage rule.
"""
from collections import Counter
from dataclasses import dataclass
import math
import struct

from vg.core.native_gold import _float32
from .combat_projectiles import FORMS
from .encounter_windows import test
from .score_signals import Point, WIDTHS, word


_SPAN = 2.0
_HISTORY = 5.0


@dataclass(frozen=True, slots=True)
class _Sample:
    seq: int
    at: Point
    source: int
    peer: int
    scalar: float
    magnitude: float


@dataclass(slots=True)
class _Proposal:
    at: Point
    source: int
    peer: int
    prediction: dict
    previous: int | None
    first: tuple | None = None


def _numeric(expected, value, right):
    if right == 'withheld':
        return right
    if expected is None:
        return 'unknown'
    equal = value < 0 and math.isclose(-value, expected, rel_tol=2e-6, abs_tol=1e-5)
    return 'true' if right == 'true' and equal else 'false'


class LaunchChecks:
    """Only earlier, unambiguous aliases within one section and lifetime."""

    def __init__(self, scores):
        self.book = scores.book
        self.rows = {}
        self.counts = Counter()
        self.pending = {}
        self.section = self.tick = None
        self.tags = {}
        self.blocked = {}
        self.history = {}
        self.receivers = {}

    def summary(self):
        return dict(counts=dict(self.counts), pending=len(self.pending),
                    horizon=_SPAN, history=_HISTORY, applied_damage=None, owner=None)

    def _hold(self, seq, source, why):
        proposal = self.pending.pop(source)
        self.counts['stop.' + why] += 1
        self.rows.setdefault(seq, {}).setdefault('launch_stops', []).append(
            dict(opening=proposal.at.seq, reason=why))

    def _clear(self, seq, why):
        for source in list(self.pending):
            self._hold(seq, source, why)
        self.tags.clear()
        self.history.clear()
        self.receivers.clear()
        self.blocked.clear()

    def _remove(self, seq, key, why):
        for source, q in list(self.pending.items()):
            if key in (q.source, q.peer):
                self._hold(seq, source, why)
        for peer, old in list(self.history.items()):
            if key in (old.source, peer):
                del self.history[peer]
        for source, peer in list(self.receivers.items()):
            if key in (source, peer):
                del self.receivers[source]

    def _spawn(self, at, p, tag):
        key = word(p, 8)[0]
        if key not in self.book.active:
            self._remove(at.seq, key, 'lifetime')
        if tag == 255:
            return
        if tag in self.tags:
            old = self.tags[tag]
            if old is not None:
                self._remove(at.seq, old, 'duplicate_tag')
            self.tags[tag] = None
        else:
            self.tags[tag] = key if key in self.book.active else None

    def _offer(self, at, p, op, structures):
        _, position, _, _ = FORMS[op]
        source = self.tags.get(p[position])
        if source in self.pending:
            self._hold(at.seq, source, 'overlap')
            self.blocked[source] = at.stamp
        if op != 0x040d:
            return
        value, code, a, b, c = struct.unpack_from('>fHBBB', p, 8)
        if code != 79 or a != b or b == c:
            return
        self.counts['form'] += 1
        if not 0 < value < math.inf:
            self.counts['scalar_unavailable'] += 1
            return
        peer = self.tags.get(c)
        origin = self.book.live(source, at)
        target = self.book.live(peer, at)
        if not origin or not target or source == peer or origin.player:
            self.counts['binding_unavailable'] += 1
            return
        if source in self.blocked:
            self.blocked[source] = at.stamp
            self.counts['blocked'] += 1
            return

        simultaneous = next((q for q in reversed(self.pending.values()) if q.at.tick == at.tick), None)
        previous = self.receivers.get(source)
        prior = self.history.get(peer)
        if prior and not 0 < at.stamp - prior.at.stamp <= _HISTORY:
            prior = None
        other = max((s for k, s in self.history.items()
                     if k != peer and 0 < at.stamp - s.at.stamp <= _HISTORY),
                    key=lambda s: s.at.seq, default=None)
        structure = bool(structures and structures.rows.get(source) == origin.origin.seq
                         and source not in structures.dead
                         and structures.seek(at.seq, before=True)['status'] == 'candidate')
        prediction = dict(source_spawn=origin.origin.seq, receiver_spawn=target.origin.seq,
                          structure_pattern=structure, receiver_player=target.player, scalar=value,
                          prior_launch=prior.seq if prior else None,
                          prior_input=prior.at.seq if prior else None,
                          other_source=prior.source != source if prior else None,
                          changed_operand=prior.scalar != value if prior else None,
                          carry=prior.magnitude if prior else None,
                          expected=(prior.magnitude / prior.scalar) * value if prior else None,
                          concurrent_launch=simultaneous.at.seq if simultaneous else None,
                          concurrent_peer=simultaneous.prediction['receiver_spawn'] if simultaneous else None,
                          control_launch=other.seq if other else None,
                          control_input=other.at.seq if other else None,
                          wrong_scale=(other.magnitude / other.scalar) * value if other else None)
        self.rows.setdefault(at.seq, {})['launch'] = prediction
        self.pending[source] = _Proposal(at, source, peer, prediction, previous)
        self.counts['opened'] += 1

    def _receive(self, at, p):
        actual, source, value, code = struct.unpack_from('>IIfH', p)
        actor = self.book.live(source, at)
        recipient = self.book.live(actual, at)
        for q in self.pending.values():
            if actual == q.peer and q.first is None:
                available = actor and recipient and math.isfinite(value) and q.at.tick < at.tick
                q.first = (at.seq, test(q.source, source, blocked=not available))
        q = self.pending.pop(source, None)
        if not q:
            return
        proposed = q.prediction
        stop = None
        if at.tick == q.at.tick:
            stop = 'simultaneous'
        elif not math.isfinite(value):
            stop = 'nonfinite'
        elif not actor or not recipient or not self.book.live(q.peer, at):
            stop = 'unbound'
        right = test(q.peer, actual, blocked=bool(stop))
        forecast = proposed['expected']
        amount = _numeric(forecast, value, right)
        exact32 = None
        if not stop and forecast is not None:
            try:
                exact32 = right == 'true' and value < 0 and -value == _float32(forecast)
            except ValueError:  # no finite binary32 representation
                exact32 = False
        actual_spawn = recipient.origin.seq if recipient else None
        result = dict(opening=q.at.seq, first_incoming=q.first[1] if q.first else 'unknown',
                      first_input=q.first[0] if q.first else None, elapsed=at.stamp-q.at.stamp,
                      stop=stop, receiver_test=right, swap_test=test(source, actual, blocked=bool(stop)),
                      prior_peer_test=test(q.previous, actual, blocked=bool(stop)),
                      concurrent_test=test(proposed['concurrent_peer'], actual_spawn, blocked=bool(stop)),
                      actual_spawn=actual_spawn, exact32=exact32,
                      operand=value if math.isfinite(value) else None, input_code=code,
                      scale_test=amount, exact=None if stop or forecast is None else
                      (right == 'true' and value < 0 and -value == forecast),
                      raw_test=_numeric(proposed['scalar'], value, right),
                      carry_test=_numeric(proposed['carry'], value, right),
                      wrong_scale_test=_numeric(proposed['wrong_scale'], value, right))
        self.rows.setdefault(at.seq, {})['launch_check'] = result
        self.counts['receiver.' + right] += 1
        self.counts['scale.' + amount] += 1
        if not stop:
            self.receivers[source] = actual
            if right == 'true' and value < 0:
                self.history[actual] = _Sample(q.at.seq, at, source, actual, proposed['scalar'], -value)

    def observe(self, seq, section, record, scores, combat, context, *, gap=False, structures=None):
        if gap or section != self.section:
            self._clear(seq, 'gap' if gap else 'section')
            self.section = section
        t = record.timestamp
        if scores.tick != self.tick:
            self.tick = scores.tick
            for source, q in list(self.pending.items()):
                if not 0 <= t - q.at.stamp <= _SPAN:
                    self._hold(seq, source, 'timeout')
            if self.blocked:
                self.blocked = {s: start for s, start in self.blocked.items() if t-start <= _SPAN}
        op, p = record.opcode, record.payload
        if op not in (0x03f2, 0x03f3, 0x040b, 0x041e, 0x0430, 0x0432) and op not in FORMS:
            return
        if (op in WIDTHS and len(p) not in WIDTHS[op]) or (op in FORMS and len(p) != FORMS[op][0]):
            self._clear(seq, 'width')
            return
        at = Point(seq, t, scores.tick)
        if op in (0x03f2, 0x03f3):
            self._spawn(at, p, p[116 if op == 0x03f2 else 745])
        elif op in (0x040b, 0x0430, 0x0432):
            self._remove(seq, word(p)[0], 'lifetime')
        elif op == 0x041e and self.pending:
            self._receive(at, p)
        elif op in FORMS:
            self._offer(at, p, op, structures)
