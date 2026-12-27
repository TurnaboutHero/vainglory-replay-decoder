"""Conditional short operands. The later check never changes a prior link."""
from bisect import bisect_right
from collections import defaultdict

from vg.analysis.combat_projectiles import FORMS
from vg.analysis.spawn_tags import MOTION


def _operand(section, tag):
    status, key = section.tags.resolve(tag)
    return status, section.life.active.get(key)


def _read(section, p):
    if len(p) != 14:
        return 'width', None, None
    first, second, flag = p[0], p[1], p[6]
    if flag not in (0, 1) or (second == 255) != (flag == 0):
        return 'flag', None, None
    status, a = _operand(section, first)
    if a is None:
        return status, None, None
    if a.player is not None:
        return 'first_kind', None, None
    if not flag:
        return 'single', a.origin.seq, None
    status, b = _operand(section, second)
    if b is None:
        return status, None, None
    if a is b or {a.team, b.team} != {1, 2}:
        return 'sides', None, None
    return 'pair', a.origin.seq, b.origin.seq


class Compact:
    """Preserve operands separately from the sparse player state."""

    def __init__(self):
        self.tags = {}
        self.short = {}
        self.checks = {}

    def read(self, section, at, row):
        op, p = row.opcode, row.payload
        if op == 0x048c:
            self.short[at.seq] = _read(section, p)
        elif op in MOTION or op in FORMS:
            roles = []
            for offset in section.tags.slots(op, p):
                status, binding = _operand(section, p[offset])
                roles.append((offset, status, binding.origin.seq if binding else None))
            self.tags[at.seq] = roles

    def quarantine(self, book):
        self.tags.clear()
        self.short.clear()
        forms = {i for i, (op, width) in enumerate(book.forms) if op == 0x048c}
        for i, code in enumerate(book.codes):
            if code in forms:
                self.short[i] = 'withheld', None, None

    def finish(self, book, references):
        """Compare only after all later 0415 rows in the group are known.

        Inspect each relevant group once. No nearest row or search for
        agreement. Missing, ambiguous and unresolved have separate outcomes.
        """
        stop = 0
        for seq, (kind, first, second) in self.short.items():
            if kind != 'pair':
                continue
            if seq >= stop:
                stop = book.tick_bounds(book.position(seq).tick)[1]
                later = defaultdict(list)
                for n in range(seq + 1, stop):
                    if book.forms[book.codes[n]] == (0x0415, 14):
                        _, a, b = references[n]
                        later[a].append((n, b))
            peers = later.get(first, ())
            k = bisect_right(peers, seq, key=lambda x: x[0])
            at = None
            if k == len(peers):
                status = 'missing'
            elif k + 1 != len(peers):
                status = 'multiple'
            elif peers[k][1] is None:
                status = 'unresolved'
            else:
                at, ref = peers[k]
                status = 'equal' if second == ref else 'different'
            self.checks.setdefault(stop - 1, []).append((seq, status, at))
