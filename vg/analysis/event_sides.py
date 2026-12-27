"""Check a same-side reference against future raw counters in physical order.

By design, this can surface words rejected by the regular side or capacity
gates. It never alters those gates or assigns a player to a game event.
"""
from collections import Counter
from dataclasses import dataclass, field

from .score_signals import Point, WIDTHS, word


@dataclass(slots=True)
class _Follow:
    start: Point
    source: str
    subject: str
    code: int
    team: int
    action: Point | None = None
    death: int | None = None
    writes: dict = field(default_factory=dict)


class SideCounters:
    """At most one outstanding comparison per roster slot."""

    def __init__(self):
        self.active = {}
        self.blocked = {}
        self.section = None
        self.counts = Counter()

    def summary(self):
        return dict(counts=dict(self.counts), pending=len(self.active), attribution=None)

    def _stop(self, row, q, reason):
        self.active.pop(q.subject)
        self.counts['stop.' + reason] += 1
        self.counts['absent' if reason == 'timeout' else 'held'] += 1
        row.setdefault('side_stops', []).append(dict(input=q.start.seq, reason=reason))

    def _cut(self, row, reason):
        for q in list(self.active.values()):
            self._stop(row, q, reason)
        self.blocked.clear()

    def _start(self, at, item, row, book):
        self.counts['observed'] += 1
        name = item['recipient']
        q = self.active.get(name)
        if q:
            self._stop(row, q, 'overlap')
            self.blocked[name] = at.stamp
        if name in self.blocked and at.stamp - self.blocked[name] <= 5:
            self.blocked[name] = at.stamp
            self.counts['overlap'] += 1
            row['side_blocked'] = True
            return
        self.blocked.pop(name, None)
        self.active[name] = _Follow(at, item['source'], name, item['code'], book.identities[name][1])
        self.counts['opened'] += 1

    def _close(self, row, q, book):
        if not q.writes:
            return self._stop(row, q, 'no_d' if q.death is None else 'no_k')
        self.active.pop(q.subject)
        same = [p for p in q.writes if book.identities[p][1] == q.team]
        hit = q.source in same
        key = 'code10' if q.code == 10 else 'other'
        self.counts['closed'] += 1
        self.counts[key + '.checks'] += 1
        self.counts[key + '.hit'] += hit
        self.counts[key + '.others'] += len(same) - hit
        row.setdefault('side_checks', []).append(dict(
            input=q.start.seq, action=q.action.seq, death=q.death, subject=q.subject,
            source=q.source, elapsed=q.action.stamp - q.start.stamp, code=q.code,
            writes=[list(pair) for pair in q.writes.items()], same=same, found=hit))

    def _advance(self, row, q, point, action, signal, book):
        if action or not q.action.covers(point):
            return self._close(row, q, book)
        if not signal:
            return
        who, kind = signal['player'], signal['kind']
        if q.death is None:
            if kind != 'D' or who != q.subject:
                return self._stop(row, q, 'subject')
            q.death = point.seq
        elif not q.writes and kind != 'K':
            self._stop(row, q, 'order')
        elif q.writes and kind != 'A':
            self._close(row, q, book)
        elif who in q.writes:
            self._stop(row, q, 'repeated')
        else:
            q.writes[who] = point.seq

    def observe(self, seq, section, record, scores, row, *, gap=False):
        """Consume the current v7 row and current relay result exactly once."""
        book = scores.book
        if gap or section != self.section:
            self._cut(row, 'gap' if gap else 'section')
            self.section = section
        op, p = record.opcode, record.payload
        if op in WIDTHS and len(p) not in WIDTHS[op]:
            return self._cut(row, 'width')
        result = scores.rows.get(seq, {})
        if result.get('held', {}).get('reason') in ('invalid_counter', 'unbound'):
            return self._cut(row, 'unresolved')
        if op in (0x03f2, 0x03f3) and word(p, 8)[0] in book.players:
            return self._cut(row, 'identity')
        if op in (0x040b, 0x0432) and word(p)[0] in book.players:
            return self._cut(row, 'lifetime')
        point = Point(seq, record.timestamp, scores.tick)
        is_action = op == 0x0430
        actor = book.players.get(word(p)[0]) if is_action else None
        for q in list(self.active.values()):
            if q.action:
                self._advance(row, q, point, is_action, result.get('score'), book)
            elif point.stamp - q.start.stamp > 5:
                self._stop(row, q, 'timeout')
            elif actor == q.subject:
                if result.get('action', {}).get('subject') == actor:
                    q.action = point
                else:
                    self._stop(row, q, 'unresolved')
            elif actor == q.source:
                self._stop(row, q, 'lifetime')
        if 'same_side' in row:
            self._start(point, row['same_side'], row, book)
