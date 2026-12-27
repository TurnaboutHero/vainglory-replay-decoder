"""Compact projectile operands. Never bind an impact or award a kill.

The pair key used by record_links, the effect word, and the three
one-byte references are distinct namespaces. Comparisons below use the
earlier spawn table, never an inferred owner or the next matching hit.
"""
from collections import Counter
import math
import struct


FORMS = {0x040d: (22, 14, 3, 'shot'), 0x040e: (30, 26, 2, 'vector_shot'),
         0x040f: (46, 42, 2, 'extended_shot')}


def _vector(p, pos):
    if all(math.isfinite(v) for v in struct.unpack_from('>3f', p, pos)):
        return bytes(p[pos:pos+12])
    return None


class ProjectileChecks:
    def __init__(self, counts: Counter, retain):
        self.counts = counts
        self.retain = retain
        self.begin()

    def begin(self):
        self.tags = {}
        self.pending = {}
        self._tick(None)

    def _tick(self, time):
        if time is None or time != self.time:
            self.time = time
            self.targets = {}
            self.vectors = {}
            self.pairs = set()

    def bind(self, tag, actor):
        if tag != 255:
            # Ambiguity lasts for the rest of this section.
            self.tags[tag] = None if tag in self.tags else actor

    def play(self, seq, time, actor, op, p, actors):
        self._tick(time)
        if op == 0x0415:
            peer = struct.unpack_from('>I', p, 4)[0]
            if actor in actors and peer in actors and peer != actor:
                self.pairs.add((actor, peer))
                self.targets[actor] = None if actor in self.targets else (seq, peer)
        else:
            vector = _vector(p, 4)
            if actor in actors and vector is not None:
                self.vectors[actor] = None if actor in self.vectors else (seq, vector)

    def propose(self, seq, time, op, p, actors):
        self._tick(time)
        width, pos, size, group = FORMS[op]
        counts = self.counts
        if len(p) != width:
            if op == 0x040d:
                self.pending.clear()
            counts['stop.projectile_width'] += 1
            return dict(review='projectile_width') if self.retain else None
        prefix = group + '.'
        counts[prefix + 'rows'] += 1
        tags = p[pos:pos+size]
        ids = [self.tags.get(t) for t in tags]
        linked = all(a in actors for a in ids)
        counts[prefix + 'linked'] += linked
        counts[prefix + 'shifted'] += all(t != 255 and self.tags.get((t+1) % 255) in actors for t in tags)
        earlier = equal = None
        if linked:
            a, b = ids[:2]
            counts[prefix + 'first_two_equal'] += a == b
            if op == 0x040d and a != ids[2]:
                c = ids[2]
                counts['shot.distinct'] += 1
                counts['shot.forward'] += (a, c) in self.pairs
                counts['shot.forward_b'] += (b, c) in self.pairs
                counts['shot.reverse'] += (c, a) in self.pairs
                prior = self.targets.get(a)
                if prior and prior[1] in actors:
                    earlier, target = prior
                    equal = target == c
                    counts['shot.pair_checks'] += 1
                    counts['shot.pair_equal'] += equal
                elif a in self.targets and not prior:
                    counts['shot.multiple'] += 1
                # Deliberately weak challenge. Do not look ahead for a
                # favorable source, sign, code or delay.
                counts['challenge.proposals'] += 1
                self.pending[c] = None if c in self.pending else (
                    seq, a, b, struct.unpack_from('>H', p, 12)[0])
            elif op == 0x040e:
                prior, seen = self.vectors.get(a), _vector(p, 8)
                if prior and seen is not None:
                    earlier, candidate = prior
                    equal = candidate == seen
                    counts['vector_shot.checks'] += 1
                    counts['vector_shot.equal'] += equal
                    counts['vector_shot.rotated_equal'] += candidate[4:] + candidate[:4] == seen
                elif a in self.vectors and not prior:
                    counts['vector_shot.multiple'] += 1
        if self.retain:
            return dict(projectile=dict(spawns=[actors[a].spawn if a in actors else None for a in ids],
                                        play_source=earlier, equal=equal))
        return None

    def consume(self, who, p, actors):
        if who not in self.pending:
            return None
        prior = self.pending.pop(who)
        if not prior:
            self.counts['challenge.multiple'] += 1
            return None
        seq, a, b, code = prior
        if any(x not in actors for x in (a, b, who)):
            self.counts['challenge.expired'] += 1
            return None
        source, value, seen = struct.unpack_from('>IfH', p, 4)
        if not math.isfinite(value):
            self.counts['challenge.invalid'] += 1
            return None
        self.counts['challenge.checks'] += 1
        self.counts['challenge.first_equal'] += a == source
        self.counts['challenge.second_equal'] += b == source
        self.counts['challenge.code_equal'] += code == seen
        if self.retain:
            return {'from': seq, 'first_equal': a == source, 'second_equal': b == source,
                    'code_equal': code == seen}
        return None
