"""A three-reference comparison profile. Never assign a shot to an impact.

The role letters below refer to +14, +15, +16 of 040d/22. A profile
definition is a numeric filter, not a patch declaration or a skill name.
"""
from collections import Counter
from dataclasses import dataclass, field
import math
import struct

from .score_signals import Point, WIDTHS, word


REFERENCE = 243
SPAN = 5.0
SIZES = {**WIDTHS, 0x040d: (22,), 0x0415: (14,)}
_SHOT = struct.Struct('>fHBBB').unpack_from
_INPUT = struct.Struct('>IIfH').unpack_from


@dataclass(slots=True)
class _Trial:
    kind: str
    seq: int
    time: float
    keys: tuple
    players: tuple
    tests: set = field(default_factory=lambda: {'first', 'source', 'target', 'side'})


class Relays:
    """Bounded, first-opportunity tests. No backfilling across section cuts."""

    def __init__(self, *, retain=True):
        self.counts = Counter()
        self.rows = {}
        self.retain = retain
        self.section = self.time = None
        self.unique = None
        self.tags = {}
        self.plays = {}
        self.roots = {}
        self.inputs = {}
        self.pending = {}
        self.blocked = {}

    def summary(self):
        return dict(counts=dict(self.counts), seconds=SPAN, pending=len(self.pending),
                    unfinished=sum(len(r.tests) for r in self.pending.values()),
                    cast_success=None, applied_damage=None, attribution=None)

    def _add(self, seq, label, item):
        if self.retain:
            self.rows.setdefault(seq, {}).setdefault(label, []).append(item)

    def _close(self, seq, key, reason):
        trial = self.pending.pop(key)
        if not trial.tests:
            return
        prefix = trial.kind + '.'
        self.counts[prefix + 'stop.' + reason] += 1
        for name in trial.tests:
            self.counts[prefix + name + ('.absent' if reason == 'timeout' else '.held')] += 1
        self._add(seq, 'relay_stops', dict(opening=trial.seq, kind=trial.kind,
                                           reason=reason, tests=sorted(trial.tests)))

    def _cut(self, seq, reason):
        for key in list(self.pending):
            self._close(seq, key, reason)
        self.tags.clear()
        self.plays.clear()
        self.roots.clear()
        self.inputs.clear()
        self.blocked.clear()

    def _remove(self, seq, key):
        for pending, q in list(self.pending.items()):
            if key in q.keys:
                self._close(seq, pending, 'lifetime')
        for cache in (self.plays, self.roots, self.inputs):
            for actor, (_, _, target) in list(cache.items()):
                if key in (actor, target):
                    del cache[actor]

    def _tick(self, seq, section, t, gap):
        if gap or section != self.section:
            self._cut(seq, 'gap' if gap else 'section')
            self.section = section
        if t != self.time:
            self.inputs.clear()
            self.time = t
            for k, trial in list(self.pending.items()):
                if not 0 <= t - trial.time <= SPAN:
                    self._close(seq, k, 'timeout')
            for cache in (self.plays, self.roots):
                for a, (_, stamp, _) in list(cache.items()):
                    if t - stamp > SPAN:
                        del cache[a]

    def _prior(self, kind, at, earlier, wanted):
        if not earlier or earlier[2] is None:
            self.counts[kind + '.prior.missing'] += 1
            return None
        seq, then, other = earlier
        same = other == wanted
        k = kind + '.prior.'
        self.counts[k + 'checks'] += 1
        self.counts[k + 'hit'] += same
        self.counts[k + 'same_time'] += then == at
        return dict(seq=seq, equal=same, tied=then == at)

    def _launch(self, seq, t, p, book, at):
        value, subtype, x, y, z = _SHOT(p, 8)
        if subtype not in (93, 94):
            return
        self.counts[f'code{subtype}'] += 1
        keys = tuple(self.tags.get(i) for i in (x, y, z))
        bound = [book.live(k, at) for k in keys]
        if not all(b and b.player for b in bound):
            self.counts['unbound'] += 1
            return
        a, b, c = keys
        players = tuple(tgt.player for tgt in bound)
        if book.identities[players[0]][0] != REFERENCE:
            self.counts['other_definition'] += 1
            return
        if self.unique is None:
            self.unique = sum(book.identities[p][0] == REFERENCE for p in book.players.values()) == 1
        if not self.unique:
            self.counts['ambiguous_definition'] += 1
            return
        if bound[0].team == bound[2].team:
            self.counts['other_side'] += 1
            return
        if a == b and value == 0:
            kind = 'direct' if subtype == 94 else 'control'
        elif (subtype == 94 and value == 1 and len(set(keys)) == 3
              and bound[1].team == bound[2].team):
            kind = 'relay'
        else:
            self.counts['other_form'] += 1
            return
        key = kind, a
        if key in self.pending:
            self._close(seq, key, 'overlap')
            self.blocked[key] = t
        if not self._uncontested(key, t):
            if kind == 'direct':
                self.roots.pop(a, None)
                self.plays.pop(a, None)
            elif kind == 'relay':
                self.roots.pop(a, None)
            self.counts[kind + '.overlap'] += 1
            return
        previous = prior_input = None
        if kind == 'direct':
            previous = self._prior(kind, t, self.plays.pop(a, None), c)
            self.roots[a] = seq, t, c
        if kind == 'relay':
            previous = self._prior(kind, t, self.roots.pop(a, None), b)
            prior = self.inputs.get(a)
            if prior and prior[2] == b:
                prior_input = prior[0]
                self.counts['relay.prior_input'] += 1
        self.pending[key] = _Trial(kind, seq, t, keys, players)
        self.counts[kind + '.open'] += 1
        if self.retain:
            self.rows.setdefault(seq, {})['relay'] = dict(
                kind=kind, actors=list(players), previous=previous, prior_input=prior_input)

    def _uncontested(self, key, t):
        if key in self.blocked and t - self.blocked[key] <= SPAN:
            # A fresh overlap extends uncertainty. Never select the last writer.
            self.blocked[key] = t
            return False
        self.blocked.pop(key, None)
        return True

    def _check(self, seq, t, q, name, source, target):
        q.tests.remove(name)
        a, b, c = q.players
        if name == 'source':
            same = target == c
        elif name == 'side':
            same = source == b
        else:
            same = source == a
        prefix = q.kind + '.' + name + '.'
        d = self.counts
        d[prefix + 'checks'] += 1
        d[prefix + 'hit'] += same
        d[prefix + 'tied'] += t == q.time
        d[prefix + 'later_hit'] += same and t != q.time
        d[prefix + 'alternative_a'] += source == a
        d[prefix + 'alternative_b'] += source == b
        d[prefix + 'alternative_c'] += source == c
        d[prefix + 'target_b'] += target == b
        d[prefix + 'target_c'] += target == c
        if self.retain:
            item = dict(opening=q.seq, kind=q.kind, name=name, equal=same,
                        tied=t == q.time, source=source, recipient=target,
                        target='b' if target == b else 'c' if target == c else 'other')
            self._add(seq, 'relay_checks', item)
            if name == 'side' and q.kind == 'relay':
                self.rows[seq]['same_side']['relay'] = item

    def _impact(self, seq, t, p, book, at):
        target, source, value, code = _INPUT(p)
        if not math.isfinite(value):
            self._cut(seq, 'nonfinite')
            return
        if value >= 0:
            return
        dest, src = book.live(target, at), book.live(source, at)
        if not dest or not src:
            # Unresolved endpoints cannot be skipped in a first-observation test.
            for key, trial in list(self.pending.items()):
                if target in trial.keys or source in trial.keys or (
                        target in book.players and source in book.players):
                    self._close(seq, key, 'unresolved')
            return
        if code == 10 and src.player:
            self.inputs[source] = seq, t, target
        same = dest.player and src.player and dest.team == src.team
        if same:
            self.counts['side.rows'] += 1
            self.counts['side.alt'] += code != 10
            self.counts['side.code10'] += code == 10
            self.counts['side.self'] += target == source
            if self.retain:
                self.rows.setdefault(seq, {})['same_side'] = dict(
                    source=src.player, recipient=dest.player, code=code, relay=None)
        for key, q in list(self.pending.items()):
            a, _, c = q.keys
            if target == c:
                if 'first' in q.tests:
                    self._check(seq, t, q, 'first', src.player, dest.player)
                if code == 10 and 'target' in q.tests:
                    self._check(seq, t, q, 'target', src.player, dest.player)
            if code == 10 and source == a and 'source' in q.tests:
                self._check(seq, t, q, 'source', src.player, dest.player)
            if same and 'side' in q.tests:
                self._check(seq, t, q, 'side', src.player, dest.player)
            if not q.tests:
                del self.pending[key]

    def observe(self, seq, section, record, scores, combat, context, *, gap=False):
        """Run after the score observer. Use its validated lifetime table only."""
        book = scores.book
        if scores.unavailable or book.limit is None:
            return
        t, op, p = record.timestamp, record.opcode, record.payload
        self._tick(seq, section, t, gap)
        if op not in SIZES:
            return
        if len(p) not in SIZES[op]:
            self._cut(seq, 'width')
            return
        if op in (0x03f2, 0x03f3):
            actor = word(p, 8)[0]
            if actor not in book.active:
                self._remove(seq, actor)
            tag = p[745 if op == 0x03f3 else 116]
            if tag != 255:
                if tag in self.tags:
                    self._remove(seq, self.tags[tag])
                    self.tags[tag] = None
                else:
                    self.tags[tag] = actor
        elif op in (0x040b, 0x0430, 0x0432):
            self._remove(seq, word(p)[0])
        elif op in (0x0415, 0x040d, 0x041e):
            at = Point(seq, t, scores.tick)
            if op == 0x040d:
                self._launch(seq, t, p, book, at)
            elif op == 0x041e:
                self._impact(seq, t, p, book, at)
            elif p[8] == 2:
                a, b = struct.unpack_from('>II', p)
                if a in book.players and book.live(a, at):
                    # A missing target still invalidates the previous prediction.
                    key = b if a not in self.plays and book.live(b, at) else None
                    self.plays[a] = seq, t, key
