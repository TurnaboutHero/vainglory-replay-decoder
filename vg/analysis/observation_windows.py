"""Detect direct changes without a corresponding *tracked* player operand.

Treat any matching address as possible evidence, even on an unmodeled
layer or operation. Include both complete boundary ticks. This deliberately
abstains whenever order within either tick could change the result.
"""

from collections import Counter, defaultdict
import math
import struct


_ATTR = {39: 'base_required', 40: 'base_level', 41: 'kills', 42: 'deaths'}
_RESOURCE = {8: 'xp_progress', 11: 'assists', 14: 'minion_kills'}
_LEVEL_FIELDS = ('base_level', 'xp_progress', 'base_required')


class ObservationWindows:
    """Pair two complete actor observations, without applying any arithmetic."""

    def __init__(self, players):
        self.players = players
        self._last = defaultdict(dict)
        self._seen = {}
        self.compared = Counter()
        self.changed = Counter()

    def operand(self, seq, record):
        code, p = record.opcode, record.payload
        if code not in (0x041c, 0x041d, 0x0434, 0x043a, 0x043b) or len(p) < 4:
            return
        player = self.players.get(struct.unpack_from('>I', p)[0])
        if player is None:
            return
        last = self._last[player]
        if code in (0x043a, 0x043b):
            last['rank_words'] = seq
        elif code == 0x0434:
            for name in _LEVEL_FIELDS:
                last[name] = seq
        else:
            fields, offset = (_ATTR, 12) if code == 0x041c else (_RESOURCE, 8)
            if len(p) <= offset:
                for name in fields.values():
                    last[name] = seq
            elif p[offset] in fields:
                last[fields[p[offset]]] = seq

    def snapshot(self, player, start, payload, triple, ranks):
        """Call only after the enclosing model accepts this player's layout."""
        direct = dict(zip(_LEVEL_FIELDS, triple, strict=True))
        if ranks is not None:
            direct['rank_words'] = ranks
        for name, value in zip(('kills', 'deaths', 'assists', 'minion_kills'),
                               struct.unpack_from('>4f', payload, 298), strict=True):
            if math.isfinite(value) and value >= 0 and value.is_integer():
                direct[name] = value
        previous = self._seen.get(player)
        self._seen[player] = start, direct
        return previous

    def close(self, player, previous, *, inspect_ranks):
        start, old = previous
        current = self._seen[player][1]
        last = self._last[player]
        changes = {}
        for name, value in current.items():
            if name not in old or (name == 'rank_words' and not inspect_ranks):
                continue
            if last.get(name, -1) >= start:
                continue
            self.compared[name] += 1
            if value != old[name]:
                self.changed[name] += 1
                changes[name] = [old[name], value]
        if changes:
            return {'from': start, 'changes': changes}
        return None
