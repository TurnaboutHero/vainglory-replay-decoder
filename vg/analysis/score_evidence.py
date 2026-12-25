"""Opt-in checks of ordered score writes, separate from the scoreboard."""
from collections import Counter

from .score_checks import AssistWindow, compare
from .score_routes import Routes
from .score_signals import Bindings, PARTNER, Point, WIDTHS, word


class ScoreEvidence:
    """Feed every audited record in wire order, including unknown records."""

    def __init__(self, players, *, identities, unavailable=None, retain=True):
        self.book = Bindings(players, identities)
        self.retain, self.unavailable = retain, unavailable
        self.rows = {}
        self.counts = Counter()
        self.routes = Routes(self.book, self.counts, self._emit)
        self.section = self.stamp = None
        self.tick = -1
        self.next_pair = self.window = self.previous = self.reset = None

    def summary(self):
        return dict(scope='ordered_score_operands', unavailable=self.unavailable,
                    counts=dict(self.counts), teammate_limit=self.book.limit,
                    pending=dict(companion=self.next_pair is not None, assists=self.window is not None,
                                 route=self.routes.route is not None),
                    kill_credit=None, applied_damage=None, assist_allocation=None, winner=None)

    def _emit(self, seq, label, **data):
        if self.retain:
            self.rows.setdefault(seq, {})[label] = data

    def _cut(self, at, reason):
        self.routes.cut(at, reason)
        if self.next_pair:
            self.counts[self.next_pair.kind + '.censored'] += 1
            self._emit(at.seq, 'pair_hold', counter=self.next_pair.at.seq, reason=reason)
        if self.window:
            self.counts['share.held.' + reason] += 1
            self._emit(at.seq, 'assist_hold', opening=self.window.opening.at.seq, reason=reason)
        self.next_pair = self.window = self.previous = self.reset = None

    def _close(self, at, why):
        if self.window:
            self.previous = self.window.close(at, why, self.counts, self._emit, self.previous)
            self.window = None

    def _next(self, at, signal):
        old = self.next_pair
        self.next_pair = None
        if old and compare(old, signal, at, self.counts, self._emit):
            if old.kind == 'A' and self.window:
                self.window.read(signal, self._emit)
            if old.kind in ('D', 'K'):
                self.reset = old
            return
        if signal and signal.kind == 'reset':
            who = self.reset
            kind = who.kind if who and who.at.covers(at) and who.actor == signal.actor else 'other'
            self.counts[f'reset.{signal.index}.{kind}'] += 1
            if kind == 'other':
                self.reset = None
        else:
            self.reset = None

    def _score(self, signal):
        at, kind = signal.at, signal.kind
        self.counts[kind + '.target'] += 1
        self.next_pair = signal
        self._emit(at.seq, 'score', player=signal.name, origin=signal.actor.origin.seq,
                   kind=kind, expected=PARTNER[kind])
        if kind == 'A':
            if self.window:
                self.window.member(signal)
            else:
                self.counts['share.outside'] += 1
        else:
            self._close(at, 'counter')
            if kind == 'K':
                self.counts['share.opened'] += 1
                self.window = AssistWindow(signal, self.book.limit)

    def _remove(self, key, at, reason):
        # Do not bridge loss of an actor used by a test. Unrelated entity
        # destruction between two score writes must not erase a comparison.
        if key in self.book.players:
            self._cut(at, reason)
        self.routes.remove(key, at)
        self.book.forget(key)

    def observe(self, seq, section, record, *, gap=False):
        if self.unavailable:
            return
        stamp = record.timestamp
        start = section != self.section
        if start or gap or stamp != self.stamp:
            self.tick += 1
        at = Point(seq, stamp, self.tick)
        self.section, self.stamp = section, stamp
        if start or gap:
            self._cut(at, 'gap' if gap else 'section')
            if start:
                self.book.begin()
            else:
                self.book.active.clear()
        op, p = record.opcode, record.payload
        if op in WIDTHS and len(p) not in WIDTHS[op]:
            self._cut(at, 'width')
            self.counts['held.width'] += 1
            self._emit(seq, 'held', reason='width')
            if op in (0x03f2, 0x03f3, 0x040b, 0x0430, 0x0432):
                self.book.active.clear()
            return
        if self.window and not self.window.opening.at.covers(at):
            self._close(at, 'limit')
        signal = None
        if op in (0x03f2, 0x03f3):
            key, reason = self.book.spawn(at, op, p)
            if reason:
                self.routes.cut(at, reason)
                self._remove(key, at, reason)
                self.counts['held.' + reason] += 1
        elif op in (0x040b, 0x0432):
            self._remove(word(p)[0], at, 'lifetime')
        elif op in (0x041c, 0x041d):
            signal = self.book.signal(at, op, p, self.counts)
            if isinstance(signal, str):
                if signal in ('invalid_counter', 'unbound'):
                    self._cut(at, signal)
                if signal == 'invalid_gold':
                    self.routes.stop(at, signal)
                self.counts['held.' + signal] += 1
                self._emit(seq, 'held', reason=signal)
                signal = None
        self._next(at, signal)
        self.routes.observe(at, op, p, signal)
        if op == 0x0430:
            self._close(at, 'action')
        if signal:
            if signal.kind in PARTNER:
                self._score(signal)
            elif signal.kind == 'partner':
                self.counts[f'positive.{signal.index}'] += 1
