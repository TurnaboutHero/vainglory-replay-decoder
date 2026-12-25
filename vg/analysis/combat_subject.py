"""Per-subject combat candidate and forward checks, without a clock fit."""
from dataclasses import dataclass
import struct

from .combat_pools import equal, impact, resource, entity_step


def _same(x, y):
    return struct.pack('>f', x) == struct.pack('>f', y)


@dataclass(slots=True)
class Forecast:
    row: int
    time: float
    source: int
    spawn: int
    last: int
    shifted: int | None


@dataclass(slots=True)
class Subject:
    spawn: int
    identity: tuple
    player: str | None
    seed: tuple | None = None
    cap: float | None = None
    live: tuple | None = None
    plain: tuple | None = None
    control: float | None = None
    last: int = -1
    negative: bool = False
    positive: bool = False
    split: bool = False
    respawn: bool = False
    direct_write: bool = False
    forecast: Forecast | None = None
    slots: tuple | None = None
    ranks: list | None = None
    direct: tuple | None = None

    @property
    def family(self):
        return 'hero' if self.player is not None else 'entity'

    def stop(self):
        self.live = self.forecast = None

    def start(self, seed, cap=None, control=None):
        self.live = self.plain = self.seed = seed
        self.cap = cap
        self.control = control
        self.last = self.spawn

    def advance(self, seq, op, p):
        """A return value is a reason to abstain until a fresh anchor."""
        before = self.live
        if op == 0x041e:
            value = struct.unpack_from('>f', p, 8)[0]
            if self.player is None:
                if not value < 0:
                    return 'entity_nonnegative'
                self.live = (entity_step(before[0], value),)
                if self.control is not None:
                    self.control = entity_step(self.control, value)
            else:
                self.live = impact(before, self.cap, value)
                self.plain = impact(self.plain, self.cap, value, split=False)
                self.split |= value < 0 and before[0] > 0 and (before[1] > 0 or before[2] > 0)
            self.negative |= value < 0
            self.positive |= value > 0
        elif self.player is None:
            return 'entity_other_writer'
        elif op == 0x041d:
            value = struct.unpack_from('>f', p, 4)[0]
            self.direct_write = True
            self.live = resource(before, self.cap, p[8], p[9], value)
            self.plain = resource(self.plain, self.cap, p[8], p[9], value)
        elif op == 0x0432:
            self.live = (self.cap, *before[1:])
            self.plain = (self.cap, *self.plain[1:])
            self.respawn = True
        else:
            raise ValueError('unexpected health input')
        if self.live[0] > 0:
            self.forecast = None
        self.last = seq
        return None

    def check(self, current, counts, retain):
        """Called once before re-anchoring. No fit to current capacity."""
        if not self.live or not current.live or self.identity != current.identity:
            return None
        old, seen, predicted = self.seed, current.seed, self.live
        prefix = self.family + '.'
        plain = control = None
        if self.player is None:
            if not self.negative or old[0] <= 0:
                return None
            match = _same(predicted[0], seen[0])
            unchanged = _same(old[0], seen[0])
            if self.control is not None and current.control is not None:
                control = _same(self.control, current.control)
                counts[prefix + 'control_checks'] += 1
                counts[prefix + 'control_equal'] += control
        else:
            match, unchanged = equal(predicted, seen), equal(old, seen)
            plain = equal(self.plain, seen)
            counts['hero.plain_equal'] += plain
            counts['hero.hp_equal'] += _same(predicted[0], seen[0])
            counts['hero.pool4_equal'] += _same(predicted[1], seen[1])
            counts['hero.pool5_equal'] += _same(predicted[2], seen[2])
            counts['hero.capacity_changed'] += not _same(self.cap, current.cap)
            if not self.respawn and not self.direct_write and self.positive != self.negative:
                stem = 'hero.positive_only_' if self.positive else 'hero.negative_only_'
                counts[stem + 'checks'] += 1
                counts[stem + 'equal'] += match
                counts[stem + 'hp_equal'] += _same(predicted[0], seen[0])
                counts[stem + 'up'] += seen[0] > old[0]
                counts[stem + 'down'] += seen[0] < old[0]
                counts[stem + 'unchanged'] += seen[0] == old[0]
                counts[stem + 'cap'] += seen[0] == self.cap
            for key, enabled in (('protected', self.split), ('respawn', self.respawn),
                                 ('positive', self.positive), ('negative', self.negative),
                                 ('seed_zero', old[0] == 0), ('active', self.last != self.spawn)):
                if enabled:
                    counts['hero.' + key + '_checks'] += 1
                    counts['hero.' + key + '_equal'] += match
                    counts['hero.' + key + '_plain'] += plain
        counts[prefix + 'checks'] += 1
        counts[prefix + 'equal'] += match
        counts[prefix + 'unchanged_equal'] += unchanged
        if not unchanged:
            counts[prefix + 'changed_checks'] += 1
            counts[prefix + 'changed_equal'] += match
        if retain:
            return {'from': self.spawn, 'last': self.last, 'predicted': list(predicted),
                    'equal': match, 'unchanged_equal': unchanged, 'plain_equal': plain,
                    'control_equal': control, 'protected': self.split, 'respawn': self.respawn}
        return None

    def predict_source(self, seq, timestamp, who, actors, counts, retain, shifted):
        """Only called on a *fresh* positive-to-zero 041e transition."""
        prefix = self.family + '.'
        counts[prefix + 'crossings'] += 1
        source = actors.get(who)
        if source is None:
            counts[prefix + 'unresolved_crossings'] += 1
        else:
            self.forecast = Forecast(seq, timestamp, who, source.spawn, who, shifted)
            counts[prefix + 'forecasts'] += 1
        if retain:
            return dict(source_spawn=source.spawn if source else None)
        return None

    def death(self, timestamp, word, victim, actors, counts, retain):
        """Consume at most one earlier forecast. No search by source."""
        f, self.forecast = self.forecast, None
        if not f:
            return None
        prefix = self.family + '.'
        source = actors.get(f.source)
        if not source or source.spawn != f.spawn:
            counts[prefix + 'source_expired'] += 1
            return None
        match, last = f.source == word, f.last == word
        counts[prefix + 'source_checks'] += 1
        counts[prefix + 'source_equal'] += match
        counts[prefix + 'source_last_equal'] += last
        counts[prefix + 'source_victim_equal'] += victim == word
        if f.shifted is not None:
            counts[prefix + 'shifted_checks'] += 1
            counts[prefix + 'shifted_equal'] += f.shifted == word
            counts[prefix + 'with_shift_equal'] += match
        if f.source != f.last:
            counts[prefix + 'different_last'] += 1
            counts[prefix + 'different_equal'] += match
            counts[prefix + 'different_last_equal'] += last
        same = timestamp == f.time
        counts[prefix + ('same_checks' if same else 'later_checks')] += 1
        counts[prefix + ('same_equal' if same else 'later_equal')] += match
        if retain:
            return dict(crossing=f.row, source_spawn=f.spawn, equal=match,
                        last_equal=last, same_time=same)
        return None

    def grant(self, op, p):
        if self.ranks is None:
            return
        if op != 0x043a:
            self.ranks = None
            return
        selector = struct.unpack_from('>I', p, 4)[0]
        if selector not in self.slots or self.ranks[self.slots.index(selector)] >= 7:
            self.ranks = None
            return
        self.ranks[self.slots.index(selector)] += 1

    def selector(self, index, counts, key):
        if not self.player:
            return 'nonhero', None
        counts[key + '.player'] += 1
        if self.ranks is None:
            return 'unavailable', None
        if index not in self.slots:
            return 'outside', None
        i = self.slots.index(index)
        rank = self.ranks[i]
        rotated = self.ranks[(i + 1) % 3]
        counts[key + '.mapped'] += 1
        counts[key + '.rotated_positive'] += rotated > 0
        counts[key + '.direct_positive'] += self.direct[i] > 0
        counts[key + '.different_positive'] += (rank > 0) != (rotated > 0)
        return ('positive' if rank else 'zero'), rank
