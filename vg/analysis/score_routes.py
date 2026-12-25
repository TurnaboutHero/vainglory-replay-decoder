"""Prefix comparisons of death, impact, resource and scoreboard operands.

No causal assignment. In particular an actor word, a gold write and a K
write may all have different subjects. Never search for a matching one.
"""
from collections import Counter
from dataclasses import dataclass
import math
import struct

from .score_signals import Binding, PARTNER, Point, Signal


@dataclass(slots=True)
class _Route:
    at: Point
    victim: Binding
    source: Binding | None
    prior: Signal | None
    stale: Signal | None
    death: Signal | None = None
    companion: bool = False
    marker: Signal | None = None

    @property
    def category(self):
        return 'hero' if self.victim.player else 'unit'


class Routes:
    def __init__(self, book, counts: Counter, emit):
        self.book = book
        self.c = counts
        self.emit = emit
        self.route = self.gold = None
        self.impacts = {}

    def stop(self, at, reason):
        item = self.route
        if item:
            self.route = None
            self.c[item.category + '.stop.' + reason] += 1
            if item.marker:
                self.c['marker.stop.' + reason] += 1
            self.emit(at.seq, 'route_hold', action=item.at.seq, reason=reason,
                      marker=item.marker.at.seq if item.marker else None)

    def cut(self, at, reason):
        self.stop(at, reason)
        self.impacts.clear()
        self.gold = None

    def remove(self, key, at):
        actor = self.book.active.get(key)
        if not actor:
            return
        if self.route and actor in (self.route.victim, self.route.source):
            self.stop(at, 'lifetime')
        self.impacts.pop(actor, None)

    def _impact(self, at, p):
        a, b, value = struct.unpack_from('>IIf', p)
        victim = self.book.live(a, at)
        if not victim or not victim.player:
            return
        actor = self.book.live(b, at)
        if not math.isfinite(value) or (value < 0 and not actor):
            self.impacts.pop(victim, None)
        elif value < 0 and actor and actor.player and actor.team != victim.team:
            old = self.impacts.get(victim)
            collision = old and old.at.tick == at.tick and (old.kind == 'tie' or old.actor != actor)
            self.impacts[victim] = Signal(at, actor, 'tie' if collision else 'input', 0, value)

    def _start(self, at, p):
        self.stop(at, 'overlap')
        a, b = struct.unpack_from('>II', p)
        victim = self.book.live(a, at)
        source = self.book.live(b, at)
        self.book.down.add(a)
        if victim and victim.player:
            for key, hit in list(self.impacts.items()):
                if hit.actor == victim:
                    del self.impacts[key]
        self.c['action.total'] += 1
        if not victim:
            self.c['action.unbound'] += 1
            return
        if not victim.player and not (source and source.player):
            self.c['action.other'] += 1
            return
        prior = self.impacts.pop(victim, None)
        if prior and prior.kind == 'tie':
            self.c['action.earlier_tie'] += 1
            prior = None
        self.route = item = _Route(at, victim, source, prior, self.gold)
        self.c[item.category + '.opened'] += 1
        self.emit(at.seq, 'action', category=item.category, subject=victim.player,
                  origin=victim.origin.seq, source=source.player if source else None,
                  source_origin=source.origin.seq if source else None,
                  previous=prior.name if prior else None, input=prior.at.seq if prior else None)

    def _mark(self, signal):
        item = self.route
        if not item or not item.death or item.marker:
            return
        if not item.companion or not item.source:
            return self.stop(signal.at, 'missing')
        if signal.kind != 'marked' or signal.actor.team == item.victim.team:
            return self.stop(signal.at, 'first_gold')
        item.marker = signal
        self.c['marker.opened'] += 1
        self.emit(signal.at.seq, 'marker', player=signal.name, action=item.at.seq,
                  death=item.death.at.seq, origin=signal.actor.origin.seq)

    def _counter(self, s):
        kind = s.kind
        if kind in ('K', 'A', 'CS'):
            g = self.gold
            if g and g.at.seq + 1 == s.at.seq and g.at.covers(s.at):
                flag = 'plain' if kind == 'CS' else 'marked'
                self.c[kind + '.immediate_gold'] += g.kind == flag and g.actor == s.actor
                self.c[kind + '.opposite_flag'] += g.kind != flag and g.actor == s.actor
        item = self.route
        if not item:
            return
        expected = 'CS' if not item.victim.player else 'D' if not item.death else 'K'
        if expected != kind:
            return self.stop(s.at, 'counter')
        later = s.at.tick != item.at.tick
        if kind == 'D':
            hit = s.actor == item.victim
            self.c['D.subject_checks'] += 1
            self.c['D.subject_equal'] += hit
            self.c['D.wrong_ref'] += s.actor == item.source
            self.c['D.later_route'] += later
            self.emit(s.at.seq, 'subject', action=item.at.seq, equal=hit, later=later)
            if not hit:
                return self.stop(s.at, 'subject')
            item.death = s
            return
        if kind == 'CS':
            self.c['CS.source_checks'] += 1
            self.c['CS.source_equal'] += item.source == s.actor
            self.c['CS.later_route'] += later
            self.emit(s.at.seq, 'route', action=item.at.seq, raw_equal=item.source == s.actor,
                      source=item.source.player, later=later)
        elif item.marker:
            self._score(s, item, later)
        else:
            return self.stop(s.at, 'no_marker')
        self.route = None

    def _score(self, s, item, later):
        raw = item.source == s.actor
        right = item.marker.actor == s.actor
        state = ('both' if raw else 'help') if right else ('hurt' if raw else 'neither')
        group = 'hero' if item.source.player else 'nonhero'
        m = item.marker
        self.c['K.paired'] += 1
        self.c['K.' + ('later' if later else 'same_stamp') + '.' + state] += 1
        self.c['K.' + state] += 1
        self.c['K.later_route'] += later
        self.c['K.raw_equal'] += raw
        self.c['K.marker_equal'] += right
        self.c['K.wrong_ref'] += item.victim == s.actor
        self.c['K.immediate'] += m.at.seq + 1 == s.at.seq
        self.c['K.immediate_equal'] += right and m.at.seq + 1 == s.at.seq
        if m.at.tick != s.at.tick:
            self.c['K.marker_earlier_stamp'] += 1
        self.c[f'K.{group}.paired'] += 1
        self.c[f'K.{group}.raw'] += raw
        self.c[f'K.{group}.marked'] += right
        if item.stale:
            self.c['K.stale_checks'] += 1
            self.c['K.stale_equal'] += item.stale.actor == s.actor
            self.c['K.marked_on_stale'] += right
        if item.prior:
            delta = item.at.stamp - item.prior.at.stamp
            band = 'same' if not delta else 'short' if delta <= .1 else 'medium' if delta <= 1 else 'far'
            self.c['K.negative.' + band + '.checks'] += 1
            self.c['K.negative.' + band + '.equal'] += item.prior.actor == s.actor
            self.c['K.earlier_checks'] += 1
            self.c['K.earlier_equal'] += item.prior.actor == s.actor
            self.c['K.marked_on_earlier'] += right
            self.c[f'K.{group}.earlier_checks'] += 1
            self.c[f'K.{group}.earlier_equal'] += item.prior.actor == s.actor
        self.emit(s.at.seq, 'route', action=item.at.seq, death=item.death.at.seq,
                  marker=m.at.seq, source=item.source.player, raw_equal=raw, later=later,
                  immediate=m.at.seq + 1 == s.at.seq, marker_player=m.name, marker_equal=right,
                  movement=state, previous=item.prior.name if item.prior else None,
                  input=item.prior.at.seq if item.prior else None)

    def observe(self, at, op, p, signal):
        if self.route and not self.route.at.covers(at):
            self.stop(at, 'limit')
        if op == 0x041e:
            self._impact(at, p)
        elif op == 0x0430:
            self._start(at, p)
        elif signal:
            if signal.kind in ('marked', 'plain'):
                self.gold = signal
                self._mark(signal)
            elif signal.kind in PARTNER:
                self._counter(signal)
            elif signal.kind == 'partner' and signal.index == 10:
                item = self.route
                if (item and item.death and item.death.at.seq + 1 == at.seq
                        and item.death.actor == signal.actor):
                    item.companion = True
