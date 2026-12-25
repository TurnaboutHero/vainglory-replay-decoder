"""Exact, fixed-width score-related operands and section-local bindings.

A signal identifies an observed write. No counter is incremented here and
no definition number, player name or small tag becomes an account identity.
"""
from collections import Counter
from dataclasses import dataclass
import math
import struct

from vg.core.native_gold import _float32


WIDTHS = {0x03f2: (122, 126), 0x03f3: (746, 750), 0x040b: (6,), 0x041c: (22,),
          0x041d: (14,), 0x041e: (22,), 0x0430: (14,), 0x0432: (22,)}
COUNTER = {41: 'K', 42: 'D', 11: 'A', 14: 'CS'}
PARTNER = {'K': 9, 'D': 10, 'A': 12, 'CS': 15}
DENOMINATOR = {_float32(1 / n): n for n in range(1, 5)}
UNIT = struct.Struct('>IIfBBB').unpack_from
RESOURCE = struct.Struct('>IfBBBB').unpack_from
word = struct.Struct('>I').unpack_from


@dataclass(frozen=True, slots=True)
class Point:
    seq: int
    stamp: float
    tick: int

    def covers(self, other):
        # Historical diagnostic budget in recorded seconds, not a clock rate.
        return 0 <= other.tick - self.tick <= 1 and 0 <= other.stamp - self.stamp <= .1


@dataclass(frozen=True, slots=True)
class Binding:
    origin: Point
    player: str | None
    team: int


@dataclass(frozen=True, slots=True)
class Signal:
    at: Point
    actor: Binding
    kind: str
    index: int
    value: float

    @property
    def name(self):
        return self.actor.player


class Bindings:
    """Never backfill missing spawns or rebind a reused word within a section."""

    def __init__(self, players, identities):
        self.players, self.identities = players, identities
        counts = Counter(identities[k][1] for k in players.values() if k in identities)
        size = len(players) // 2
        complete = (len(players) == size * 2 and size in (3, 5)
                    and len(set(players.values())) == len(players) and counts == {1: size, 2: size})
        self.limit = size - 1 if complete else None
        self.begin()

    def begin(self):
        self.seen = set()
        self.active = {}
        self.down = set()

    def forget(self, key):
        self.active.pop(key, None)
        self.seen.add(key)

    def spawn(self, at, op, p):
        definition, _, key = struct.unpack_from('>III', p)
        if key in (0, 0xffffffff) or key in self.seen:
            self.forget(key)
            return key, 'reused'
        self.seen.add(key)
        name = self.players.get(key)
        hero = op == 0x03f3
        team = p[15 if hero else 121]
        if hero != (name is not None) or (hero and (self.identities.get(name) != (definition, team)
                or team not in (1, 2) or word(p, 326)[0] or word(p, 705)[0] != 1)):
            return key, 'identity'
        self.active[key] = Binding(at, name, team)
        return key, None

    def bound(self, key, at):
        actor = self.active.get(key)
        return actor if actor and actor.origin.stamp < at.stamp else None

    def live(self, key, at):
        return None if key in self.down else self.bound(key, at)

    def signal(self, at, op, p, counts):
        """Return a signal or a local reason for refusing an apparent write."""
        if op == 0x041c:
            key, _, value, index, layer, mode = UNIT(p)
            if index not in (41, 42):
                return None
            if layer or mode or value != 1:
                return 'invalid_counter'
            kind = COUNTER[index]
        else:
            key, value, index, mode, flag, extra = RESOURCE(p)
            if index in (11, 14):
                if mode or value != 1:
                    return 'invalid_counter'
                kind = COUNTER[index]
            elif index in (9, 10, 12, 15):
                if flag != 1 or extra:
                    return 'invalid_partner'
                if mode == 1 and value == 0:
                    kind = 'reset'
                elif mode == 0 and (value in DENOMINATOR if index == 12 else value == 1):
                    kind = 'partner'
                else:
                    return 'invalid_partner'
            elif index == 6:
                if not math.isfinite(value) or mode not in (0, 1):
                    return 'invalid_gold'
                if mode or value <= 0:
                    return None
                if flag not in (0, 1) or extra or key not in self.players:
                    return 'invalid_gold'
                kind = 'marked' if flag else 'plain'
            else:
                return None
        if key not in self.players:
            return None
        if kind in PARTNER:
            counts[kind + '.unit'] += 1
        actor = self.bound(key, at)
        if not actor or not actor.player:
            return 'unbound'
        return Signal(at, actor, kind, index, value)
