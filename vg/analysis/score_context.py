"""Compare earlier actor pairs with later, independently delimited score writes."""
from collections import Counter
from dataclasses import dataclass, field
import math
import struct

from vg.analysis.score_signals import Point, WIDTHS, word


LOOKBACK = 5.0  # recorded seconds; a comparison horizon, not a game rule


@dataclass(slots=True)
class _Check:
    opening: Point
    subject: str
    options: set
    tests: dict
    death: int | None = None
    targets: dict = field(default_factory=dict)


def _measure(c, name, candidate, actual, size):
    overlap = len(candidate & actual)
    c[name + '.exact'] += candidate == actual
    c[name + '.hit'] += overlap
    c[name + '.extra'] += len(candidate) - overlap
    c[name + '.missing'] += len(actual) - overlap
    c[name + '.neither'] += size - len(candidate | actual)


class ActorContext:
    """A time-bounded, role-neutral comparison. Never return inferred game events.

    Call after ScoreEvidence.observe with the current sparse evidence row.
    Keep only two distinct stamps per signed, directed roster pair. The older
    one is needed when the latest write shares the action's recorded timestamp.
    """

    def __init__(self, *, retain=True):
        self.retain = retain
        self.rows = {}
        self.counts = Counter()
        self.section = self.pending = self.since = None
        self.history = {}

    def summary(self):
        return dict(scope='roster_input_sets', seconds=LOOKBACK, counts=dict(self.counts),
                    pending=self.pending is not None, effect=None, causal_attribution=None)

    def _emit(self, seq, name, **row):
        if self.retain:
            self.rows.setdefault(seq, {})[name] = row

    def _stop(self, at, reason):
        q = self.pending
        if q:
            self.pending = None
            self.counts['stop.' + reason] += 1
            self._emit(at.seq, 'hold', opening=q.opening.seq, reason=reason)

    def _clear(self, at, reason):
        self._stop(at, reason)
        self.since = at.stamp
        self.history.clear()

    def _remember(self, at, p, book):
        a, b, value = struct.unpack_from('>IIf', p)
        if a == b or a not in book.players or b not in book.players:
            return
        target, source = book.live(a, at), book.live(b, at)
        if not target or not source or not math.isfinite(value):
            self._clear(at, 'unresolved')
            return
        if not value:
            return
        key = target.player, source.player, value < 0
        prior, latest = self.history.get(key, (None, None))
        if latest and at.stamp == latest.stamp:
            self.counts['same_pair_repeat'] += 1
            return
        self.history[key] = latest, at

    def _choose(self, at, subject, friends, others):
        earlier, tied = {}, {}
        for edge, (past, last) in self.history.items():
            if last.stamp == at.stamp:
                tied[edge] = last
                last = past
            if last and 0 < at.stamp - last.stamp <= LOOKBACK:
                earlier[edge] = last
        pivot = friends[(friends.index(subject) + 1) % len(friends)]
        direct = {x: earlier[subject, x, True] for x in others if (subject, x, True) in earlier}
        names = set(direct)
        same = {x for x in others if (subject, x, True) in tied}
        supplement = {x for x in others if any((y, x, False) in earlier for y in names)}
        reverse = {x for x in others if any((x, y, False) in earlier for y in names)}
        tests = dict(earlier=names, plus_tied=names | same, tied_only=same,
                     short={x for x, p in direct.items() if at.stamp - p.stamp <= 1.0},
                     other={x for x in others if (pivot, x, True) in earlier},
                     reverse={x for x in others if (x, subject, True) in earlier},
                     positive={x for x in others if (subject, x, False) in earlier},
                     with_positive=names | supplement, reverse_positive=names | reverse)
        witness = sorted([[x, p.seq] for x, p in direct.items()])
        return tests, witness

    def _open(self, at, subject, book):
        c = self.counts
        c['actions'] += 1
        if book.limit is None:
            c['skip.roster'] += 1
            return
        if at.stamp - self.since < LOOKBACK:
            c['skip.history'] += 1
            return
        teams = {}
        for key, name in book.players.items():
            actor = book.bound(key, at)
            if not actor or actor.origin.stamp >= at.stamp - LOOKBACK or (
                    name != subject and key in book.down):
                c['skip.lifetime'] += 1
                return
            teams[name] = actor.team
        friends = [x for x in teams if teams[x] == teams[subject]]
        options = set(teams) - set(friends)
        tests, links = self._choose(at, subject, friends, options)
        c['open'] += 1
        self.pending = _Check(at, subject, options, tests)
        self._emit(at.seq, 'prior', subject=subject, inputs=links,
                   tied=sorted(tests['tied_only']), candidates=len(options))

    def _close(self, at, why):
        q = self.pending
        if not q:
            return
        if not q.targets:
            return self._stop(at, 'no_k' if q.death is not None else 'no_d')
        c = self.counts
        self.pending = None
        c['checks'] += 1
        c['end.' + why] += 1
        c['choices'] += len(q.options)
        actual = set(q.targets)
        c['recipients'] += len(actual)
        c['empty_prior'] += not q.tests['earlier']
        c['tied_competition'] += len(q.tests['tied_only']) > 1
        for name, candidate in q.tests.items():
            _measure(c, name, candidate, actual, len(q.options))
            if name != 'earlier':
                c[name + '.helps'] += candidate == actual and q.tests['earlier'] != actual
                c[name + '.hurts'] += candidate != actual and q.tests['earlier'] == actual
        self._emit(at.seq, 'check', opening=q.opening.seq, death=q.death, stop=why,
                   expected=sorted(q.tests['earlier']), recipients=[list(x) for x in q.targets.items()],
                   equal=q.tests['earlier'] == actual)

    def _score(self, at, s):
        q = self.pending
        kind, player = s['kind'], s['player']
        if q.death is None:
            if kind == 'D' and q.subject == player:
                q.death = at.seq
                return
            return self._stop(at, 'subject')
        if not q.targets and kind != 'K':
            return self._stop(at, 'order')
        if q.targets and kind != 'A':
            return self._close(at, 'counter')
        if player not in q.options or player in q.targets:
            return self._stop(at, 'recipient')
        q.targets[player] = at.seq

    def observe(self, seq, section, record, scores, row, *, gap=False):
        if scores.unavailable:
            return
        op, p = record.opcode, record.payload
        at = Point(seq, record.timestamp, scores.tick)
        book = scores.book
        if gap or section != self.section:
            self.section = section
            self._clear(at, 'gap' if gap else 'section')
        if op in WIDTHS and len(p) not in WIDTHS[op]:
            self._clear(at, 'width')
            return
        if op in (0x03f2, 0x03f3):
            key = word(p, 8)[0]
            if key in book.players and key not in book.active:
                self._clear(at, 'identity')
                return
        if op in (0x040b, 0x0432) and word(p)[0] in book.players:
            self._clear(at, 'lifetime')
            return
        if row.get('held', {}).get('reason') in ('unbound', 'invalid_counter'):
            self._stop(at, 'unresolved')
        if self.pending and not self.pending.opening.covers(at):
            self._close(at, 'limit')
        if op == 0x041e:
            self._remember(at, p, book)
        if op == 0x0430:
            self._close(at, 'action')
            subject = row.get('action', {}).get('subject')
            if subject:
                self._open(at, subject, book)
        if self.pending and 'score' in row:
            self._score(at, row['score'])
