"""Same-stamp input order vs separately observed recipients in the v7 window."""
from collections import Counter
from dataclasses import dataclass
import math
import struct

from .score_signals import RESOURCE, WIDTHS


@dataclass(slots=True)
class _Prior:
    at: int
    zero: int | None
    actors: list
    earlier: set
    through: set | None
    source: str | None


def _measure(counts, key, expected, actual, baseline):
    counts[key + '.checks'] += 1
    counts[key + '.exact'] += expected == actual
    counts[key + '.hit'] += len(expected & actual)
    counts[key + '.extra'] += len(expected - actual)
    counts[key + '.missing'] += len(actual - expected)
    counts[key + '.better'] += expected == actual and baseline != actual
    counts[key + '.worse'] += expected != actual and baseline == actual
    return expected == actual


class Contacts:
    """Preserve input order including repeats. Never rewrite earlier actor sets."""

    def __init__(self, *, retain=True):
        self.retain = retain
        self.rows = {}
        self.counts = Counter()
        self.pending = self.clock = None
        self.inputs = {}
        self.crossing = {}
        self.unsupported = set()

    def summary(self):
        return dict(counts=dict(self.counts), pending=self.pending is not None,
                    applied_damage=None, kill_credit=None, assist_allocation=None)

    def _emit(self, seq, name, **kwargs):
        if self.retain:
            self.rows.setdefault(seq, {})[name] = kwargs

    def _impact(self, seq, p, scores, combat):
        target, source, signed = struct.unpack_from('>IIf', p)
        name = scores.book.players.get(target)
        if not name:
            return
        if not math.isfinite(signed):
            self.unsupported.add(name)
            return
        if signed >= 0:
            return
        step = combat.rows.get(seq, {}).get('step')
        if not step:
            self.unsupported.add(name)
        elif step['before'][0] > 0 and step['predicted'][0] == 0:
            if name in self.crossing:
                self.unsupported.add(name)
            self.crossing[name] = seq
        actor = scores.book.players.get(source)
        if actor:
            self.inputs.setdefault(name, []).append((seq, actor))

    def _open(self, seq, prior, scores):
        tied, subject = set(prior['tied']), prior['subject']
        if not tied:
            return
        ordered = [(n, a) for n, a in self.inputs.get(subject, ()) if a in tied]
        if {a for n, a in ordered} != tied:
            self.counts['unresolved'] += 1
            return
        earlier = {a for a, n in prior['inputs']}
        zero = None if subject in self.unsupported else self.crossing.get(subject)
        through = None if zero is None else earlier | {a for n, a in ordered if n <= zero}
        # Keep the action word as a separate check. It never selects the stopping point.
        source = scores.rows.get(seq, {}).get('action', {}).get('source')
        self.pending = _Prior(seq, zero, ordered, earlier, through, source)
        self.counts['opened'] += 1
        self._emit(seq, 'contact', rows=[list(x) for x in ordered], subject=subject, zero=zero,
                   through=sorted(through) if through is not None else None,
                   earlier=sorted(earlier), multiple=len(tied) > 1)

    def _close(self, seq, check):
        q, self.pending = self.pending, None
        if q is None:
            return
        if q.at != check['opening']:
            self._emit(seq, 'contact_hold', opening=q.at, reason='order')
            self.counts['held'] += 1
            return
        actual = {a for a, n in check['recipients']}
        tied = {a for n, a in q.actors}
        group = 'multi' if len(tied) > 1 else 'single'
        all_inputs = tied | q.earlier
        c = self.counts
        c[group + '.checks'] += 1
        c[group + '.repeated'] += len(tied) < len(q.actors)
        tests = dict(earlier=q.earlier, all=all_inputs,
                     first=q.earlier | {q.actors[0][1]}, last=q.earlier | {q.actors[-1][1]},
                     through=q.through)
        matches = {}
        for label, candidate in tests.items():
            if candidate is None:
                matches[label] = None
                c[group + '.held'] += 1
                continue
            matches[label] = _measure(c, group + '.' + label, candidate, actual, all_inputs)
            if q.through is not None:
                _measure(c, group + '.joint.' + label, candidate, actual, q.through)
        later = None
        if q.zero is not None:
            later = {a for n, a in q.actors if n > q.zero} - q.through
            c[group + '.later_only'] += len(later)
            c[group + '.later_in_set'] += len(later & actual)
            crossing = next((p for n, p in q.actors if n == q.zero), None)
            if crossing:
                c[group + '.bound_zero'] += 1
                c[group + '.zero_action'] += crossing == q.source
                c[group + '.zero_k'] += crossing == check['recipients'][0][0]
        self._emit(seq, 'contact_check', opening=q.at, group=group, equal=matches,
                   surplus=sorted(tied - actual - q.earlier), missing=sorted(actual - all_inputs),
                   after_zero=sorted(later) if later is not None else None,
                   recipients=check['recipients'])

    def observe(self, seq, section, record, scores, combat, context, *, gap=False):
        """After v4 combat and v7 actor observers for this same physical record."""
        current = section, record.timestamp
        if gap or self.clock != current:
            self.clock = current
            self.inputs.clear()
            self.crossing.clear()
            self.unsupported.clear()
        if 'hold' in context and self.pending:
            self._emit(seq, 'contact_hold', opening=self.pending.at, reason=context['hold']['reason'])
            self.counts['held'] += 1
            self.pending = None
        if 'check' in context:
            self._close(seq, context['check'])
        op, p = record.opcode, record.payload
        if op in WIDTHS and len(p) not in WIDTHS[op]:
            self.inputs.clear()
            self.crossing.clear()
            self.unsupported.update(scores.book.players.values())
        elif op == 0x041e:
            self._impact(seq, p, scores, combat)
        elif op == 0x041d and self.crossing:
            target, value, index, mode, _, _ = RESOURCE(p)
            name = scores.book.players.get(target)
            # A fresh HP SET can invalidate a boundary even with no second crossing.
            if index == 0 and mode and name in self.crossing and (value > 0 or not math.isfinite(value)):
                self.unsupported.add(name)
        if 'prior' in context:
            self._open(seq, context['prior'], scores)
