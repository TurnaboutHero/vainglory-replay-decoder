"""Read-only, prefix-scoped combat evidence, independent of final results.

Only direct, same-section numeric references are eligible. Compare a
projection with the next adjacent observation, then anchor afresh. Missing
evidence can never be repaired retroactively by a later observation.
"""
from bisect import bisect_right
from collections import Counter, defaultdict
import math
import struct

from .combat_pools import observed
from .combat_subject import Subject
from .combat_timing import PoolTiming
from .combat_projectiles import FORMS, ProjectileChecks

_SPAWNS = {0x03f2: (122, 126), 0x03f3: (746, 750)}
_WIDTH = {0x040b: 6, 0x0415: 14, 0x0416: 22, 0x041a: 14, 0x041b: 14, 0x041c: 22,
          0x041d: 14, 0x041e: 22, 0x0430: 14, 0x0431: 6, 0x0432: 22, 0x0434: 14,
          0x043a: 14, 0x043b: 14}
_RANK = (0x041a, 0x041b, 0x043a, 0x043b)
_PLAY = (0x0415, 0x0416)
TRACKED = frozenset(_SPAWNS) | _WIDTH.keys() | FORMS.keys()


def _word(p, at=0):
    return struct.unpack_from('>I', p, at)[0]


class CombatEvidence:
    """Stream already-audited records in order. Use retain=False for counts only."""

    def __init__(self, players, *, identities, unavailable=None, retain=True):
        self.players = players
        self.identities = identities
        self.unavailable = unavailable
        self.retain = retain
        self.counts = Counter()
        self.timing = PoolTiming(retain)
        self.shots = ProjectileChecks(self.counts, retain)
        self.rows = {}
        self.history = defaultdict(list)
        self.starts = []
        self._actors = {}
        self._prior = {}
        self._seen = set()
        self._section = None
        self._recent = []

    def summary(self):
        return dict(scope='adjacent_words_and_same_section_reference_checks',
                    timing=self.timing.summary(), unavailable=self.unavailable, counts=dict(self.counts),
                    unpaired={k: self.counts[k + '.forecasts'] - self.counts[k + '.source_checks']
                              for k in ('hero', 'entity')}, applied_damage=None, applied_healing=None,
                    impact_assignment=None, cast_success=None, kill_credit=None, winner=None)

    def current(self, actor, spawn):
        """A read-only snapshot for a proposal on this exact active spawn."""
        subject = self._actors.get(actor)
        if subject and subject.spawn == spawn and subject.live is not None:
            return subject.last, subject.live, subject.cap

    def seek(self, seq, before=False):
        """Player candidates only. Never carry a value over a cut."""
        stop = seq - int(before)
        j = bisect_right(self.starts, seq)
        if not j:
            return {}
        result = {}
        for key, spans in self.history.items():
            i = bisect_right(spans, stop, key=lambda x: x[0])
            if i:
                at, source, value, cap = spans[i-1]
                if at >= self.starts[j-1] and value is not None:
                    result[key] = dict(at=at, source=source, value=list(value), capacity=cap)
        return result

    def _point(self, seq, subject):
        if self.retain and subject.player:
            self.history[subject.player].append((seq, subject.spawn, subject.live, subject.cap))

    def _barrier(self, seq, reason, actor=None, *, detach=False):
        self.counts['stop.' + reason] += 1
        if self.retain:
            self.rows[seq] = dict(review=reason)
        if actor is None:
            self.timing.stop(None)
            self.shots.begin()
            self._recent.clear()
            self._actors.clear()
            self._prior.clear()
            if self.retain:
                self.starts.append(seq)
            return
        self._prior.pop(actor, None)
        subject = self._actors.get(actor)
        if subject:
            if subject.player:
                self.timing.stop(subject.player)
            subject.stop()
            self._point(seq, subject)
            if self.retain:
                self.rows[seq].update(player=subject.player, anchor=subject.spawn)
        if detach:
            self._seen.add(actor)
            self._actors.pop(actor, None)

    def _spawn(self, seq, op, p, time, training):
        if len(p) not in _SPAWNS[op]:
            return self._barrier(seq, 'spawn_width', _word(p, 8) if len(p) >= 12 else None, detach=True)
        who = _word(p, 8)
        self.shots.bind(p[745 if op == 0x03f3 else 116], who)
        if who in (0, 0xffffffff) or who in self._seen:
            return self._barrier(seq, 'ambiguous_spawn', who, detach=True)
        self._seen.add(who)
        player = self.players.get(who)
        hero = op == 0x03f3
        identity = (_word(p), p[15 if hero else 121])
        if hero:
            if not player or self.identities.get(player) != identity:
                return self._barrier(seq, 'unlinked_hero', who, detach=True)
            if (len(p) != (746 if self._section else 750)
                    or _word(p, 326) or _word(p, 705) != 1):
                return self._barrier(seq, 'hero_layout', who, detach=True)
        elif player:
            return self._barrier(seq, 'conflicting_kind', who, detach=True)
        previous = self._prior.pop(who, None)
        item = self._actors[who] = Subject(seq, identity, player)
        if hero:
            slots = struct.unpack_from('>3I', p, 554)
            ranks = struct.unpack_from('>3I', p, 566)
            if slots[0] < slots[1] < slots[2] <= 31 and max(ranks) <= 7:
                item.slots, item.ranks, item.direct = slots, list(ranks), ranks
            try:
                item.start(*observed(p))
            except ValueError:
                return self._barrier(seq, 'hero_values', who)
        else:
            hp, control = struct.unpack_from('>ff', p, 36)
            if not 0 <= hp < math.inf:
                return self._barrier(seq, 'entity_values', who)
            item.start((hp,), control=control if 0 <= control < math.inf else None)
        self.timing.anchor(self._section, time, item, previous, training)
        self.counts[item.family + '.observations'] += 1
        compared = None
        if previous and (hero or len(p) == 122):
            compared = previous.check(item, self.counts, self.retain)
        if self.retain:
            row = self.rows[seq] = dict(player=player, observation=list(item.seed), capacity=item.cap)
            if compared:
                row['check'] = compared
                if not compared['equal']:
                    row['review'] = 'snapshot_mismatch'
            self._point(seq, item)

    def _play(self, seq, op, p, item):
        key = 'target' if op == 0x0415 else 'vector'
        index = p[8 if op == 0x0415 else 16]
        second = self._actors.get(_word(p, 4)) if op == 0x0415 else None
        status, rank = item.selector(index, self.counts, key) if item else ('unresolved', None)
        self.counts[key + '.rows'] += 1
        self.counts[key + '.' + status] += 1
        if second:
            self.counts['target.second_linked'] += 1
        if self.retain:
            self.rows[seq] = dict(player=item.player if item else None, anchor=item.spawn if item else None,
                                  play=dict(index=index, status=status, rank=rank,
                                            second_spawn=second.spawn if second else None))

    def _death(self, seq, time, who, item, p):
        group = item.family if item else 'unresolved'
        self.counts[group + '.death_rows'] += 1
        check = item.death(time, _word(p, 4), who, self._actors, self.counts, self.retain) if item else None
        if item and not item.player:
            item.stop()
        if self.retain:
            row = self.rows[seq] = dict(death_word=True, player=item.player if item else None,
                                        anchor=item.spawn if item else None)
            if check:
                row['source_check'] = check
                if not check['equal']:
                    row['review'] = 'source_mismatch'

    def _step(self, seq, time, who, item, op, p):
        old, prior = item.live, item.last
        try:
            reason = item.advance(seq, op, p)
        except ValueError:
            return self._barrier(seq, 'invalid_arithmetic', who)
        if reason:
            return self._barrier(seq, reason, who)
        self.timing.advance(item.player, time, op, p)
        src = crossing = None
        group = item.family
        if op == 0x041e:
            word = _word(p, 4)
            src = self._actors.get(word)
            value = struct.unpack_from('>f', p, 8)[0]
            sign = 'negative' if value < 0 else 'positive' if value > 0 else 'zero'
            self.counts[group + '.' + sign + '_steps'] += 1
            if src:
                self.counts[group + '.' + sign + '_linked'] += 1
            if old[0] > 0 and item.live[0] == 0:
                # Shift control uses the latest earlier resolved crossing of
                # a different subject, fixed at prediction time.
                other = next(((a, b) for a, b in self._recent if a != who), None)
                shifted = other[1] if other else None
                crossing = item.predict_source(seq, time, word, self._actors, self.counts, self.retain, shifted)
                if src:
                    self._recent = [(who, word), other] if other else [(who, word)]
            elif item.forecast and value < 0:
                item.forecast.last = word
        self.counts[group + '.steps'] += 1
        if self.retain:
            row = self.rows[seq] = dict(player=item.player, anchor=item.spawn,
                                        step=dict(previous=prior, before=list(old), predicted=list(item.live),
                                                  changed=old != item.live, source_spawn=src.spawn if src else None))
            if crossing:
                row['crossing'] = crossing
            self._point(seq, item)

    def observe(self, seq, section, record, *, gap=False, training=None):
        if self.unavailable:
            return
        self.timing.boundary(seq, section, record.timestamp, gap)
        if self._section != section:
            adjacent = self._section is not None and section == self._section + 1
            self._prior = self._actors if adjacent and not gap else {}
            self.shots.begin()
            self._recent.clear()
            self._section, self._actors, self._seen = section, {}, set()
            if self.retain:
                self.starts.append(seq)
        if gap:
            self._barrier(seq, 'record_gap')
        op, p = record.opcode, record.payload
        if op not in TRACKED:
            return
        if op in _SPAWNS:
            return self._spawn(seq, op, p, record.timestamp, training)
        if op in FORMS:
            row = self.shots.propose(seq, record.timestamp, op, p, self._actors)
            if row:
                self.rows[seq] = row
            return
        who = _word(p) if len(p) >= 4 else None
        if op in (0x040b, 0x0430, 0x0432) or (op == 0x041e and len(p) != _WIDTH[op]):
            if who is None:
                self.shots.pending.clear()
            else:
                self.shots.pending.pop(who, None)
        item = self._actors.get(who)
        if len(p) != _WIDTH[op]:
            if op in _PLAY or op in _RANK:
                if op in _RANK:
                    for subject in ([item] if who is not None else self._actors.values()):
                        if subject:
                            subject.ranks = None
                self.counts['stop.play_or_rank_width'] += 1
                if self.retain:
                    self.rows[seq] = dict(review='play_or_rank_width')
                return
            return self._barrier(seq, 'unsupported_width', who, detach=op == 0x040b)
        if op in _PLAY:
            self.shots.play(seq, record.timestamp, who, op, p, self._actors)
            return self._play(seq, op, p, item)
        if op in _RANK:
            if item:
                item.grant(op, p)
            return
        if op == 0x040b:
            return self._barrier(seq, 'destroy', who, detach=True)
        if (op == 0x041c and p[12] != 0) or (op == 0x041d and p[8] not in (0, 1, 4, 5)):
            return
        if not item:
            # A relevant write preceding the repeat would break the interval.
            self._prior.pop(who, None)
        if op == 0x0430:
            return self._death(seq, record.timestamp, who, item, p)
        if op == 0x041e:
            comparison = self.shots.consume(who, p, self._actors)
            if item and item.live:
                self._step(seq, record.timestamp, who, item, op, p)
            else:
                self.counts['withheld.unanchored'] += 1
            if comparison:
                self.rows.setdefault(seq, {})['challenge'] = comparison
            return
        if not item or not item.live:
            self.counts['withheld.unanchored'] += 1
            return
        if op == 0x0431:
            if not item.player:
                self._barrier(seq, 'conditional_entity', who)
            return
        if op in (0x041c, 0x0434) or (op == 0x041d and p[8] == 1):
            return self._barrier(seq, 'capacity_input', who)
        self._step(seq, record.timestamp, who, item, op, p)
