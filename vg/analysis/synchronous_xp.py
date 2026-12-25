"""Exact coincidences among linked XP ADD operands in one recorded time group."""

from collections import Counter


class SynchronousXP:
    """Group by positive wire value, without a clock model or patch lookup."""

    def __init__(self, players, identities):
        keys = set(players.values())
        n = len(keys)
        sides = Counter(side for _, side in (identities or {}).values())
        self.eligible = bool(identities and n in (6, 10) and len(players) == n
                             and keys == identities.keys() and sides == {1: n // 2, 2: n // 2})
        self.size = n
        self._open = {}
        self._previous = {}
        self._total = self._closed = self._covered = 0

    def add(self, player, seq, operand):
        # Accepted resource 8, ADD mode, exact width, finite value. Never
        # substitute a rounded XP difference or a SET with the same number.
        if not self.eligible or operand <= 0:
            return
        self._total += 1
        sources = self._open.setdefault(operand, {})
        # Any duplicate invalidates the entire value group. Do not pick
        # a subset that would look like a complete roster.
        if player in sources:
            self._open[operand] = {None: None}
        elif None not in sources:
            sources[player] = seq

    def close(self, seq, timestamp, observed):
        groups = []
        if observed == self.size:
            for value, by_player in self._open.items():
                if len(by_player) != self.size:
                    continue
                prior = self._previous.get(value)
                groups.append(dict(operand=value, record_time=timestamp,
                                   sources=[[key, n] for key, n in by_player.items()],
                                   previous=prior[0] if prior else None,
                                   interval=timestamp - prior[1] if prior else None))
                self._previous[value] = (seq, timestamp)
                self._closed += 1
                self._covered += self.size
        self._open.clear()
        return groups

    def summary(self):
        return dict(eligible_roster=self.eligible, groups=self._closed,
                    positive_operands=self._total, covered_operands=self._covered,
                    source_verified=False)
