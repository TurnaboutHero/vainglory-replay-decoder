"""Endpoint sensitivity for two adjacent, directly repeated hero snapshots.

A second, independently scored boundary convention skips the trailing
inputs of the starting tick and includes those of the ending tick. A
comparison is published only at a later record. Neither convention
changes a state, source forecast or previously displayed row.
"""
from collections import Counter
from dataclasses import dataclass
import struct

from .combat_pools import equal, impact, resource


@dataclass(slots=True)
class _Window:
    section: int
    time: float
    start: int
    cap: float
    tail: tuple
    profile: str
    end: int | None = None
    observed: tuple | None = None
    immediate: tuple | None = None


class PoolTiming:
    def __init__(self, retain):
        self.retain = retain
        self.rows = {}
        self.counts = Counter()
        self._current = {}
        self._closing = {}
        self._end_time = self._end_section = None

    def summary(self):
        return dict(scope='adjacent_repeats_closed_by_later_record',
                    counts=dict(self.counts), pending=len(self._closing))

    def stop(self, player):
        if player is None:
            self._current.clear()
            self._closing.clear()
        else:
            self._current.pop(player, None)
            self._closing.pop(player, None)

    def boundary(self, seq, section, time, gap):
        if gap:
            self.stop(None)
        elif self._closing:
            if time > self._end_time:
                for player, pair in self._closing.items():
                    self._score(seq, player, pair)
                self._closing.clear()
            elif section != self._end_section:
                # Equal timestamp across a section edge is unsafe here.
                self.stop(None)

    def anchor(self, section, time, item, previous, training):
        if not section or not item.player:
            return
        old = self._current.get(item.player)
        if (old and old.section + 1 == section and time > old.time and previous
                and previous.live and previous.spawn == old.start and previous.identity == item.identity):
            old.end = item.spawn
            old.immediate = previous.live
            old.observed = item.seed
            self._end_time, self._end_section = time, section
            self._closing[item.player] = old
        # A later XP or pool observation never selects this hypothesis.
        profile = training.seek(item.spawn, before=True)['profile'] if training else 'unobserved'
        self._current[item.player] = _Window(section, time, item.spawn, item.cap, item.seed, profile)

    def advance(self, player, time, op, p):
        if not player:
            return
        w = self._closing.get(player) or self._current.get(player)
        if not w or time <= w.time:
            return
        try:
            if op == 0x041d:
                w.tail = resource(w.tail, w.cap, p[8], p[9], struct.unpack_from('>f', p, 4)[0])
            elif op == 0x041e:
                w.tail = impact(w.tail, w.cap, struct.unpack_from('>f', p, 8)[0])
            elif op == 0x0432:
                w.tail = (w.cap, *w.tail[1:])
        except ValueError:
            self.counts['invalid'] += 1
            self.stop(player)

    def _score(self, seq, player, w):
        direct = equal(w.immediate, w.observed)
        tail = equal(w.tail, w.observed)
        differs = not equal(w.immediate, w.tail)
        candidate = {'step32': 'row', 'wide_tick': 'tail'}.get(w.profile)
        c = self.counts
        c['checks'] += 1
        c['row_equal'] += direct
        c['tail_equal'] += tail
        c['neither'] += not (direct or tail)
        if differs:
            c['distinct'] += 1
            c['distinct_row_equal'] += direct
            c['distinct_tail_equal'] += tail
        if candidate:
            match = tail if candidate == 'tail' else direct
            c['prior_checks'] += 1
            c['prior_equal'] += match
            c['prior_row_equal'] += direct
            c[candidate + '_selected'] += 1
            if differs:
                c['prior_distinct'] += 1
                c['prior_distinct_equal'] += match
                c['prior_distinct_row_equal'] += direct
                c['prior_helped'] += match and not direct
                c['prior_hurt'] += direct and not match
        if self.retain:
            self.rows.setdefault(seq, []).append({
                'player': player, 'from': w.start, 'source': w.end, 'through': seq - 1,
                'observed': list(w.observed), 'row': list(w.immediate), 'tail': list(w.tail),
                'matches': [direct, tail], 'distinct': differs,
                'prior_xp_profile': w.profile, 'candidate': candidate})
