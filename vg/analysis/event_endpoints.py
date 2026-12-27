"""Paired-header replay with an omission control, local to one roster slot.

Do not report the counterfactual as an observed grant or a hit. Exact
endpoint equality may also hold when the proposed input is omitted.
"""
from collections import Counter
from dataclasses import dataclass, field
import math
import struct

from .combat_pools import equal, f32, impact, observed, resource
from .endpoint_fields import DirectWrites, differences, direct_windows
from .score_signals import Point, RESOURCE, WIDTHS, word


_OPS = {**WIDTHS, 0x0434: (14,)}
_GOLD = struct.Struct('>ff')
_LIMIT = 64


def _balance(state, index, mode, value):
    cash, worth = state
    if index == 6:
        if mode == 0 and value > 0:
            worth = f32(worth + value)
        cash = f32(max(0., value if mode else cash + value))
    else:
        worth = f32(max(0., value if mode else worth + value))
    return cash, worth


@dataclass(slots=True)
class _Health:
    start: tuple
    cap: float
    expected: tuple
    plain: tuple
    omitted: tuple | None = None
    selected: tuple | None = None
    count: int = 0
    allies: int = 0
    direct: dict = field(default_factory=dict)

    def signed(self, at, value, source, same):
        self.count += 1
        self.allies += same
        if self.count == 1 or same:
            self.omitted = self.expected
            self.selected = at.seq, value, source, same
        else:
            self.omitted = impact(self.omitted, self.cap, value)
        self.expected = impact(self.expected, self.cap, value)
        self.plain = impact(self.plain, self.cap, value, split=False)

    def apply(self, index, mode, value):
        args = self.cap, index, mode, value
        self.expected = resource(self.expected, *args)
        self.plain = resource(self.plain, *args)
        if self.omitted is not None:
            self.omitted = resource(self.omitted, *args)

    def compare(self, new):
        if (not new or self.cap != new.cap or not self.selected
                or (self.count > 1 and self.allies != 1)):
            return
        seq, value, source, same = self.selected
        if not value or self.start[0] == 0:
            return
        return dict(scope='single' if self.count == 1 else 'same_side',
                    input=seq, source=source, same_side=same, signed=value, inputs=self.count,
                    before=list(self.start), after=list(new.start), cap=self.cap,
                    predicted=list(self.expected), omitted=list(self.omitted),
                    equal=equal(self.expected, new.start), omitted_equal=equal(self.omitted, new.start),
                    plain_equal=equal(self.plain, new.start))


@dataclass(slots=True)
class _Credits:
    start: tuple
    expected: tuple
    omitted: tuple
    marker: Point | None = None
    prior: tuple | None = None
    selected: list = field(default_factory=list)

    def change(self, at, index, mode, value, marked):
        self.marker = at if marked else None
        self.prior = self.omitted
        self.omitted = _balance(self.omitted, index, mode, value)
        self.expected = _balance(self.expected, index, mode, value)

    def companion(self, at, player, pair):
        if not self.marker or self.marker.seq + 2 != at.seq:
            return
        # The v7 companion must follow the exact next physical score row.
        if (pair.get('status') == 'match' and pair['player'] == player
                and pair['kind'] in ('K', 'A') and pair['counter'] == self.marker.seq + 1
                and self.marker.covers(at)):
            if len(self.selected) == _LIMIT:
                raise ValueError('marker limit')
            self.selected.append([self.marker.seq, pair['kind']])
            self.omitted = self.prior

    def compare(self, new):
        if not self.selected or not new:
            return
        actual = _GOLD.pack(*new.start)
        return dict(markers=self.selected, before=list(self.start), after=list(new.start),
                    predicted=list(self.expected), omitted=list(self.omitted),
                    equal=actual == _GOLD.pack(*self.expected),
                    omitted_equal=actual == _GOLD.pack(*self.omitted))


@dataclass(slots=True)
class _Checkpoint:
    section: int
    start: Point
    identity: tuple
    health: _Health | None = None
    credit: _Credits | None = None
    hp_first: float | None = None
    gold_first: float | None = None
    hp_last: float | None = None
    gold_last: float | None = None


class Endpoints:
    """Only expose comparisons at the right anchor. No earlier row sees the outcome."""

    def __init__(self, *, retain=True):
        self.rows = {}
        self.retain = retain
        self.counts = Counter()
        self.last = {}
        self.earliest = {}
        self.section = None

    def summary(self):
        return dict(counts=dict(self.counts), pending=len(self.last), applied_damage=None,
                    applied_heal=None, awarded_gold=None, recipient_credit=None)

    def _annotate(self, result, kind, old, stamp, current):
        result['differences'] = differences(kind, result['predicted'], result['after'])
        start = old.hp_first if kind == 'health' else old.gold_first
        result['near_edge'] = (start - old.start.stamp <= .1 or current.start.stamp - stamp <= .1)
        if kind == 'health' and result['predicted'][2] > 0:
            result['prior_pool5'] = self._earlier(5, old.section)

    def _earlier(self, index, section):
        # Layout context only. Require a section strictly before the left endpoint.
        ref = self.earliest.get(index)
        return ref[1] if ref and ref[0] < section else None

    def _direct(self, old, current):
        for result in direct_windows(old.health, current.health):
            index = result['index']
            key = 'direct' + str(index)
            self.counts[key + '.checks'] += 1
            self.counts[key + '.equal'] += result['equal']
            self.counts[key + '.unchanged'] += result['unchanged']
            if self.retain:
                result.update(player=current.identity[0], opening=old.start.seq,
                              prior_positive=self._earlier(index, old.section))
                self.rows.setdefault(current.start.seq, {}).setdefault('pool_windows', []).append(result)

    def _check(self, seq, old, current, kind, stamp):
        plan = getattr(old, kind)
        if not plan or stamp is None or stamp >= current.start.stamp:
            return
        if kind == 'health':
            self._direct(old, current)
        result = plan.compare(getattr(current, kind))
        if not result:
            return
        scope = kind if kind == 'credit' else 'health.' + result['scope']
        for key in ('checks', 'equal', 'omitted_equal'):
            self.counts[scope + '.' + key] += int(result.get(key, True))
        if self.retain:
            self._annotate(result, kind, old, stamp, current)
            self.rows.setdefault(seq, {})[kind + '_window'] = dict(
                player=current.identity[0], opening=old.start.seq, **result)

    def _spawn(self, at, section, p, book):
        key = word(p, 8)[0]
        old = self.last.pop(key, None)
        entry = book.active.get(key)
        if not entry or not entry.player or entry.origin.seq != at.seq:
            return
        identity = entry.player, entry.team, bytes(p[:8])
        new = _Checkpoint(section, at, identity)
        try:
            trio, cap = observed(p)
            new.health = _Health(trio, cap, trio, trio)
            for index in (4, 5):
                if trio[index - 3] > 0:
                    self.earliest.setdefault(index, (section, at.seq))
        except ValueError:
            self.counts['unsupported_health'] += 1
        gold = _GOLD.unpack_from(p, 286)
        if all(0 <= x < math.inf for x in gold):
            new.credit = _Credits(gold, gold, gold)
        self.last[key] = new
        if (old and old.section + 1 == section and old.identity == identity
                and old.start.stamp < at.stamp and len(p) == 746):
            self._check(at.seq, old, new, 'health', old.hp_last)
            self._check(at.seq, old, new, 'credit', old.gold_last)

    def _resource(self, state, at, p):
        _, value, index, mode, flag, extra = RESOURCE(p)
        if index not in (0, 4, 5, 6, 7):
            return
        ok = mode in (0, 1) and math.isfinite(value) and at.stamp > state.start.stamp
        if index in (6, 7):
            if state.gold_first is None:
                state.gold_first = at.stamp
            state.gold_last = at.stamp
            if not ok:
                state.credit = None
            if state.credit:
                marked = index == 6 and not mode and value > 0 and flag == 1 and not extra
                state.credit.change(at, index, mode, value, marked)
        else:
            if state.hp_first is None:
                state.hp_first = at.stamp
            state.hp_last = at.stamp
            if not ok:
                state.health = None
            if state.health:
                state.health.apply(index, mode, value)
                if index in (4, 5):
                    writes = state.health.direct
                    if index in writes:
                        writes[index].append(at.seq)
                    else:
                        writes[index] = DirectWrites(at.seq, at.seq)

    def _impact(self, state, at, p, book):
        if state.hp_first is None:
            state.hp_first = at.stamp
        state.hp_last = at.stamp
        target, sender, value = struct.unpack_from('>IIf', p)
        if not math.isfinite(value) or at.stamp <= state.start.stamp:
            state.health = None
            return
        who = book.live(sender, at)
        dest = book.live(target, at)
        name = who.player if who else None
        same = bool(name and dest and who.team == dest.team and value < 0)
        state.health.signed(at, value, name, same)

    def observe(self, seq, section, record, scores, combat, context, *, gap=False):
        if scores.unavailable or scores.book.limit is None:
            return
        if gap or self.section not in (section, section - 1):
            self.last.clear()
            self.earliest.clear()
        self.section = section
        op, p = record.opcode, record.payload
        if op not in _OPS:
            return
        if len(p) not in _OPS[op]:
            self.last.clear()
            self.earliest.clear()
            self.counts['width'] += 1
            return
        at = Point(seq, record.timestamp, scores.tick)
        if op == 0x03f3:
            return self._spawn(at, section, p, scores.book)
        key = word(p, 8 if op == 0x03f2 else 0)[0]
        old = self.last.get(key)
        if not old:
            return
        if op in (0x03f2, 0x040b) or old.section != section:
            self.last.pop(key)
            return
        try:
            if (op in (0x0432, 0x0434) or op == 0x041c and p[12] == 0
                    or op == 0x041d and p[8] == 1):
                old.health = None
            elif op == 0x041e and old.health:
                self._impact(old, at, p, scores.book)
            elif op == 0x041d:
                self._resource(old, at, p)
                if old.credit:
                    pair = scores.rows.get(seq, {}).get('companion', {})
                    old.credit.companion(at, old.identity[0], pair)
        except (ValueError, OverflowError):
            self.counts['arithmetic_hold'] += 1
            self.last.pop(key)
