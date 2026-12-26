"""Section-local one-byte references, independent of full actor words."""

from dataclasses import dataclass

from .combat_projectiles import FORMS


MOTION = {0x03f8: (9, 14), 0x03f9: (14,)}


@dataclass(slots=True)
class Tag:
    state: str
    previous: int | None = None
    retired: int | None = None
    first_use: int | None = None
    last_use: int | None = None
    uses: int = 0


class Tags:
    """Track retirement evidence without treating a destroy as physical deletion."""

    def __init__(self, counts):
        self.counts = counts
        self.active = {}
        self.released = {}
        self.blocked = set()

    def bind(self, tag, key, at, valid):
        if tag == 255:
            return Tag('sentinel')
        prior = self.released.pop(tag, None)
        if not valid:
            state = 'rejected'
        elif tag in self.blocked:
            state = 'blocked'
        elif tag in self.active:
            state = 'collision'
        elif prior is None:
            state = 'first'
        elif prior[0] == key or prior[2].stamp >= at.stamp:
            state = 'tied'
        else:
            state = 'reassigned'
        result = Tag(state, prior[1] if prior else None, prior[2].seq if prior else None)
        self.counts['tag.' + state] += 1
        if state not in ('first', 'reassigned'):
            self.active.pop(tag, None)
            self.blocked.add(tag)
        else:
            self.active[tag] = key, at.seq, result
        return result

    def end(self, tag, key, at, *, explicit):
        old = self.active.get(tag)
        if old and old[0] == key:
            del self.active[tag]
            if explicit:
                self.released[tag] = key, old[1], at
            else:
                self.blocked.add(tag)

    @staticmethod
    def slots(op, p):
        if op in MOTION:
            return (0,)
        _, offset, n, _ = FORMS[op]
        return range(offset, offset + n)

    def resolve(self, tag):
        if tag == 255:
            return 'sentinel', None
        if tag in self.blocked:
            return 'ambiguous', None
        if tag not in self.active:
            return ('retired' if tag in self.released else 'missing'), None
        key, _, info = self.active[tag]
        return info.state, key

    def observe(self, seq, op, p):
        # Count one row per distinct tag. Two identical operands do not
        # constitute independent witnesses. Never use a projectile pair key.
        tags = dict.fromkeys(p[i] for i in self.slots(op, p))
        for t in tags:
            if t == 255:
                self.counts['tag.reserved'] += 1
            elif t in self.blocked:
                self.counts['tag.ambiguous'] += 1
            elif t not in self.active:
                self.counts['tag.unbound'] += 1
            else:
                tag = self.active[t][2]
                if not tag.uses:
                    tag.first_use = seq
                tag.last_use = seq
                tag.uses += 1
                self.counts[f'tag.{tag.state}.{op:04x}'] += 1
