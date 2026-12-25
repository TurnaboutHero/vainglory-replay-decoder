"""A falsifiable, recording-local *scoreboard candidate* from structure rows.

See re_dictionary/xp_structures/STRUCTURE_DESTRUCTION.md for the distinction
between a death action, state transition, cleanup and credit. The signatures
below are conditional wire patterns, never a build identification. Nothing
in this module modifies player state, an objective ledger or a match result.
"""

from bisect import bisect_right
from collections import Counter
import math
import struct

from vg.core.recorded_mode import recorded_game_mode


# Expected definition multiplicity per side. Deliberately exclude nodes,
# crystals and disabled variants, even if they also have death actions.
_SIGNATURES = {
    'GameMode_HF_Ranked': {369: 1, 370: 1, 371: 1, 372: 2},
    'GameMode_5v5_Ranked': {339: 3, 340: 3, 341: 3},
}
TRACKED = frozenset((0x046f, 0x03ee, 0x03f2, 0x03f3, 0x0430, 0x040b))


class StructureTrace:
    """Require a full paired map fingerprint, then check every repeated baseline."""

    def __init__(self, valid):
        self.mode = None
        self.expected = {}
        self.units = {}
        self.seeded = False
        self.other = set()
        self.dead = set()
        self.pending = set()
        self.pending_time = None
        self.section = None
        self.rows = {}
        self.checks = Counter()
        self.actions = {}
        self.by_team = [0, 0]
        self.stopped = not valid
        self.changes = [[-1, 'unavailable_clock' if self.stopped else 'awaiting_map', None, None]]

    def _write(self, seq, status):
        if status == 'candidate' and self.pending:
            status = 'awaiting_action'
        one, two = self.by_team if status == 'candidate' else (None, None)
        self.changes.append([seq, status, one, two])

    def stop(self, seq, reason):
        if not self.stopped:
            self.stopped = True
            self._write(seq, reason)

    def begin(self, seq, number):
        if self.stopped:
            return
        if self.pending:
            self.stop(seq, 'unconfirmed_zero')
            return
        # Initialization can take several empty sections. Never assume a
        # section number is a match phase. Once *any* qualifying unit is seen,
        # require the entire signature in that same section and all repeats.
        if self.section is not None and (not self.anchored or (not self.complete and (self.rows or self.seeded))):
            self.stop(seq, 'incomplete_section')
            return
        self.section = number
        self.anchored = self.complete = False
        self.rows = {}
        if self.units:
            self._write(seq, 'awaiting_snapshot')

    def observe(self, seq, r):
        if self.stopped:
            return
        if self.pending and r.timestamp != self.pending_time:
            self.stop(seq, 'unconfirmed_zero')
            return
        op, p = r.opcode, r.payload
        if op == 0x046f:
            mode = recorded_game_mode((r,))
            if mode not in _SIGNATURES or self.anchored or self.mode not in (None, mode):
                self.stop(seq, 'unsupported_mode')
                return
            self.mode = mode
            self.anchored = True
            self.expected = _SIGNATURES[mode]
        elif op in (0x03ee, 0x03f3):
            if len(p) not in ((216, 222) if op == 0x03ee else (746, 750)):
                self.stop(seq, 'unsupported_identity_layout')
                return
            self._other(seq, struct.unpack_from('>I', p, 160 if op == 0x03ee else 8)[0])
        elif not self.anchored:
            self.stop(seq, 'missing_mode')
        elif op == 0x03f2:
            self._spawn(seq, p, r.timestamp)
        elif op == 0x040b:
            if len(p) != 6 or struct.unpack_from('>I', p)[0] in self.units:
                self.stop(seq, 'uncertain_lifetime')
        elif op == 0x0430:
            if len(p) != 14 or not self.complete:
                self.stop(seq, 'unresolved_death')
                return
            actor = struct.unpack_from('>I', p)[0]
            if actor not in self.units:
                return
            if actor in self.dead:
                self.stop(seq, 'duplicate_death')
                return
            side = self.units[actor][1]
            if actor in self.pending:
                self.pending.remove(actor)
                self.checks['same_time_action'] += 1
            self.dead.add(actor)
            self.actions[seq] = dict(spawn=self.rows[actor], victim_team=side)
            self.by_team[side - 1] += 1
            self._write(seq, 'candidate')

    def _other(self, seq, actor):
        if actor in self.units:
            self.stop(seq, 'actor_reused')
        self.other.add(actor)

    def _spawn(self, seq, p, timestamp):
        if len(p) not in (122, 126):
            self.stop(seq, 'unsupported_entity_layout')
            return
        definition, _, actor, x, y, z = struct.unpack_from('>IIIfff', p)
        if definition not in self.expected:
            self._other(seq, actor)
            return
        side, flag = p[121], p[118]
        value = struct.unpack_from('>f', p, 36)[0]
        if (actor in (0, 0xffffffff) or actor in self.other or actor in self.rows
                or side not in (1, 2) or ((x < 0) != (side == 1)) or x == 0
                or not all(map(math.isfinite, (x, y, z, value))) or value < 0):
            self.stop(seq, 'ambiguous_signature')
            return
        # Compare the same actor's definition, side byte and fixed vector
        # across sections. Neither vector sign nor a name assigns a side.
        unit = (definition, side, bytes(p[12:24]))
        if len(p) == 126:
            if self.seeded or actor in self.units or flag != 0:
                self.stop(seq, 'unexpected_creation')
                return
            self.units[actor] = unit
        else:
            if self.units.get(actor) != unit:
                self.stop(seq, 'unmatched_snapshot')
                return
            # Only repeated snapshots enter this check. The initial operand
            # can be zero before any death action. Never fill in a missed event.
            if flag != int(actor in self.dead) or (flag and value != 0):
                self.stop(seq, 'snapshot_disagreement')
                return
            # A zero operand may precede a same-tick death action in
            # wire order. It cannot produce a count, even at EOF. Only
            # the explicit action for this actor releases the hold.
            if not flag and value == 0:
                self.pending.add(actor)
                self.pending_time = timestamp
            self.checks['flag_one' if flag else 'flag_zero'] += 1
        self.rows[actor] = seq
        if len(self.rows) == 2 * sum(self.expected.values()):
            for team in (1, 2):
                group = [(d, xyz) for d, s, xyz in self.units.values() if s == team]
                if Counter(d for d, _ in group) != self.expected or len(group) != len({v for _, v in group}):
                    self.stop(seq, 'ambiguous_map')
                    return
            self.complete = self.seeded = True
            self._write(seq, 'candidate')

    def seek(self, seq, *, before=False):
        i = bisect_right(self.changes, seq - int(before), key=lambda row: row[0]) - 1
        return self._state(self.changes[max(0, i)])

    @staticmethod
    def _state(row):
        seq, status, a, b = row
        return dict(status=status, since=seq if seq >= 0 else None,
                    by_victim_team=[a, b] if a is not None else None,
                    candidate_by_team=[b, a] if a is not None else None)

    def summary(self):
        return dict(scope='conditional_icon_count_only', mode=self.mode, build_verified=False,
                    credited_player=None, awarded_team=None, checks=dict(self.checks),
                    actions=len(self.actions), latest=self._state(self.changes[-1]))
