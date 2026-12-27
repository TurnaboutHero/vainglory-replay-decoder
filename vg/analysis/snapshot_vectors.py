"""Section-local numeric hero samples, deliberately not a motion path."""

from bisect import bisect_right
from collections import Counter, defaultdict
import math
import struct


class VectorIndex:
    """Keep fresh, finite triples. Never project beyond a section or a gap."""

    def __init__(self, labels, profiles):
        self.labels = labels
        self.teams = {p['key']: p['team'] for p in profiles}
        self.columns = defaultdict(list)
        self.checks = Counter()
        self.closed = set()
        self.seen = set()

    def begin(self):
        self.seen.clear()

    def observe(self, seq, record):
        op, p = record.opcode, record.payload
        offset = 0 if op == 0x040b else 8
        if len(p) < offset + 4:
            for key in self.teams:
                self._close(seq, key, 'short_reference')
            return
        actor = struct.unpack_from('>I', p, offset)[0]
        if actor not in self.labels:
            return
        first, key = self.labels[actor]
        if seq < first or key in self.closed:
            return
        if op != 0x03f3 or len(p) not in (746, 750) or key in self.seen:
            self._close(seq, key, 'ambiguous_lifetime')
            return
        self.seen.add(key)
        values = list(struct.unpack_from('>fff', p, 18))
        team = self.teams.get(key)
        if team not in (1, 2) or p[15] != team:
            self._close(seq, key, 'uncorroborated_side')
        elif not all(map(math.isfinite, values)):
            self._save(seq, key, None, 'invalid_component')
        else:
            self._save(seq, key, values, 'observed')

    def _close(self, seq, key, reason):
        if key not in self.closed:
            self.closed.add(key)
            self._save(seq, key, None, reason)

    def _save(self, seq, key, values, reason):
        self.columns[key].append([seq, values])
        self.checks[reason] += 1

    def seek(self, seq, section_start, gaps):
        gap = bisect_right(gaps, seq) - 1
        floor = max(section_start, gaps[gap] if gap >= 0 else 0)
        out = {}
        for key, rows in self.columns.items():
            idx = bisect_right(rows, seq, key=lambda r: r[0]) - 1
            if idx >= 0:
                source, values = rows[idx]
                if source >= floor and values is not None:
                    out[key] = dict(source=source, values=values)
        return out
