"""Bounded progression consistency check, separate from accepted player state.

See re_dictionary/progression_rewards/{XP_BASELINE_DELTA,XP_HERO_LEVELS}.md.
The continuous model seeds only once. IntervalChecks uses a separate model
for adjacent checkpoints and never changes the continuous trace.
No claim of a matching producer, displayed XP, effective layers or cap rules
outside the domain tested by this model.
"""

from collections import Counter
import math
import struct

from vg.core.native_gold import _float32
from vg.core.vgr_records import VGRRecord


FIELDS = ('base_level', 'xp_progress', 'base_required')
_TRACKED = {0x03f2, 0x03f3, 0x040b, 0x041c, 0x041d, 0x0434}


def _read(payload, fmt, offset):
    return struct.unpack_from('>' + fmt, payload, offset)[0]


def _valid(row):
    level, progress, required = row
    return (all(map(math.isfinite, row)) and level.is_integer() and 1 <= level <= 12
            and progress >= 0 and required > 0)


class Progression:
    """Ordered trace of a falsifiable float32 model. Values are diagnostic only."""

    def __init__(self, players):
        self.players = players  # corroborated actor -> recording-local key
        self.current = {}
        self.blocked = {}
        self.trace = {}
        self.counts = Counter()
        self.agree = Counter()
        self.issue_counts = Counter()

    def stop(self, seq, player, reason):
        if player in self.blocked:
            return
        self.blocked[player] = reason
        self.issue_counts[reason] += 1
        self.current.pop(player, None)
        self.trace.setdefault(seq, []).append([player, 'stop', None, reason])

    def stop_all(self, seq, reason):
        for player in self.players.values():
            self.stop(seq, player, reason)

    def observe(self, seq: int, record: VGRRecord):
        code, p = record.opcode, record.payload
        if code not in _TRACKED:
            return
        off = 8 if code in (0x03f2, 0x03f3) else 0
        if len(p) < off + 4:
            self.stop_all(seq, 'unresolved_reference')
            return
        player = self.players.get(_read(p, 'I', off))
        if player is None or player in self.blocked:
            return
        row = self.current.get(player)
        if code in (0x03f2, 0x040b):
            self.stop(seq, player, 'uncertain_lifetime')
            return
        if code == 0x03f3:
            # The historical check includes the 750-byte initial snapshot
            # and 746-byte repeats. Never accept arbitrary longer prefixes.
            if len(p) not in (746, 750) or (row is not None and len(p) != 746):
                self.stop(seq, player, 'unsupported_snapshot')
                return
            if _read(p, 'I', 326) != 0 or _read(p, 'I', 705) != 1:
                self.stop(seq, player, 'gate_or_loop')
                return
            seen = [_read(p, 'f', i) for i in (294, 318, 322)]
            if not _valid(seen):
                self.stop(seq, player, 'invalid_snapshot')
                return
            if row is None:
                self.current[player] = seen
                self._emit(seq, player, 'seed', seen)
            else:
                equal = [struct.pack('>f', a) == struct.pack('>f', b) for a, b in zip(row, seen)]
                self.agree.update(dict(zip(FIELDS, map(int, equal))))
                self._emit(seq, player, 'check', row, equal)
                if not all(equal):
                    self.counts['drift'] += 1
            return

        if code in (0x041c, 0x041d):
            attr = code == 0x041c
            at = 12 if attr else 8
            if len(p) <= at:
                self.stop(seq, player, 'short_operand')
                return
            index = p[at]
            if index not in ((39, 40) if attr else (8,)):
                return
            if len(p) != (22 if attr else 14) or (attr and p[13] != 0):
                self.stop(seq, player, 'width_or_layer')
                return
            mode = p[14 if attr else 9]
            operand = _read(p, 'f', at - 4)
            if not math.isfinite(operand):
                self.stop(seq, player, 'invalid_operand')
                return
        if row is None:
            self.stop(seq, player, 'missing_seed')
            return
        new = row.copy()
        if code == 0x0434:
            if len(p) != 14 or _read(p, 'I', 4) != 1 or row[0] >= 12:
                self.stop(seq, player, 'unsupported_request')
                return
            # No threshold curve is fitted. Consume the prior base threshold
            # once in this bounded model. A request need not have succeeded.
            new[0] += 1
            new[1] = max(0.0, _float32(row[1] - row[2]))
            action = 'delta_one'
        else:
            slot = {39: 2, 40: 0, 8: 1}[index]
            try:
                result = _float32(row[slot] + operand) if mode == 0 else operand
            except ValueError:
                self.stop(seq, player, 'overflow')
                return
            new[slot] = max(0.0, result) if index == 8 else result
            action = FIELDS[slot] + ('_add' if mode == 0 else '_set')
        if not _valid(new):
            self.stop(seq, player, 'outside_model')
            return
        self.current[player] = new
        self._emit(seq, player, action, new)

    def _emit(self, seq, player, action, row, detail=None):
        self.counts[action] += 1
        self.trace.setdefault(seq, []).append([player, action, row, detail])

    def summary(self):
        return dict(scope='internal_recurrence_only', build_verified=False, fields=FIELDS,
                    actors=len(self.players), counts=dict(self.counts),
                    comparisons_per_field=self.counts['check'],
                    equal_float32={name: self.agree[name] for name in FIELDS},
                    stopped=dict(self.issue_counts))


class IntervalChecks:
    """Test adjacent baseline pairs without modifying the continuous model.

    Each prediction is compared *before* the current observation can seed
    the next interval. Re-seeding is diagnostic only. A stopped actor stays
    blocked, and no interval can restore level eligibility.
    """

    def __init__(self, players):
        self.model = Progression(players)
        self.previous = {}
        self.rows = {}

    def observe(self, seq, record):
        model = self.model
        model.observe(seq, record)
        for key, event, predicted, agreement in model.trace.pop(seq, ()):
            if event == 'seed':
                self.previous[key] = seq
            if event != 'check':
                continue
            self.rows[seq] = dict(player=key, source=self.previous[key],
                                  predicted=predicted, equal=agreement)
            self.previous[key] = seq
            # A 'check' can only be emitted after the strict width, gate,
            # loop and numeric checks have succeeded.
            model.current[key] = [_read(record.payload, 'f', i) for i in (294, 318, 322)]

    def summary(self):
        return dict(self.model.summary(), scope='between_observed_baselines')
