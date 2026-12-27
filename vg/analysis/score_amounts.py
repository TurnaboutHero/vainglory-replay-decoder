"""Resource comparison fixed at the first A unit, before its companion.

The amounts are observed operands. The tested relation does not establish
how much gold a game credited, why it was credited or how a team shared it.
"""
from collections import Counter

from vg.core.native_gold import _float32


def _amount(scores, counter):
    g = scores.routes.gold
    if (g and g.kind == 'marked' and g.actor == counter.actor
            and g.at.seq + 1 == counter.at.seq and g.at.covers(counter.at)):
        return g
    return None


def _fit(limit, amount, formula):
    matches = [n for n in range(1, limit + 1) if formula(n) == amount]
    if len(matches) == 1:
        return matches[0], None
    return None, 'ambiguous' if matches else 'no_fit'


class Amounts:
    """Use a ScoreEvidence row only after processing its physical record.

    A skipped/invalid antecedent never becomes a later candidate. Record
    companion and count results separately, including unscored predictions.
    Controls are fixed from the same prefix. A non-fit counts as no answer.
    """

    def __init__(self, *, retain=True):
        self.retain = retain
        self.rows = {}
        self.counts = Counter()
        self.section = self.prior = self.k = self.test = None

    def summary(self):
        return dict(scope='ordered_resource_amounts', counts=dict(self.counts),
                    pending=self.test is not None, awarded=None)

    def _emit(self, seq, label, **data):
        if self.retain:
            self.rows.setdefault(seq, {})[label] = data

    def _forecast(self, seq, scores):
        window = scores.window
        if not window or window.problem or len(window.members) != 1:
            return
        first = window.members[0]
        if first.at.seq != seq:
            return
        c = self.counts
        c['first'] += 1
        k, a = self.k, _amount(scores, first)
        if not k or not a:
            c['skip.k' if not k else 'skip.a'] += 1
            return
        limit = window.limit
        n, reason = _fit(limit, a.value, lambda v: _float32(k.value / (2 * v)))
        c['ready'] += 1
        c[reason or 'predicted'] += 1
        self._emit(seq, 'amount', opening=window.opening.at.seq, k_input=k.at.seq, a_input=a.at.seq,
                   n=n, reason=reason)
        guesses = dict(one=1,
                       full=_fit(limit, a.value, lambda v: _float32(k.value / v))[0],
                       multiply=_fit(limit, a.value, lambda v: _float32(k.value * _float32(1/v) / 2))[0])
        if self.prior:
            guesses['prior'] = _fit(limit, a.value, lambda v: _float32(self.prior.value / (2 * v)))[0]
        self.test = seq, window.opening.at.seq, n, guesses

    def _match(self, seq, label, actual, later=False):
        first, opening, n, controls = self.test
        c = self.counts
        c[label + '.available'] += 1
        if n is not None:
            c[label + '.checks'] += 1
            c[label + '.equal'] += n == actual
            c[label + '.later'] += later
            c[f'{label}.n{n}'] += 1
        for name, guess in controls.items():
            key = name + '.' + label + '.'
            c[key + 'checks'] += 1
            c[key + 'answered'] += guess is not None
            c[key + 'equal'] += guess == actual
            c[key + 'helps'] += n == actual and guess != actual
            c[key + 'hurts'] += n != actual and guess == actual
        self._emit(seq, label + '_check', first=first, opening=opening, actual=actual,
                   n=n, equal=n == actual if n is not None else None)

    def observe(self, seq, section, scores, row, *, gap=False):
        if scores.unavailable:
            return
        if self.test:
            first, opening, _, _ = self.test
            if seq == first + 1:
                follow = row.get('forecast')
                companion = row.get('companion', {})
                if follow and follow['initial'] == first:
                    self._match(seq, 'weight', follow['total'], companion['later'])
                else:
                    status = companion.get('status')
                    self.counts['weight.' + (status if status in ('other', 'late') else 'held')] += 1
            share = row.get('share')
            if share and share['opening'] == opening:
                self._match(seq, 'count', share['observed'])
                self.test = None
            elif not scores.window or scores.window.opening.at.seq != opening:
                self.counts['count.held'] += 1
                self.test = None
        if (section != self.section or gap or 'assist_hold' in row
                or row.get('held', {}).get('reason') in ('width', 'invalid_counter', 'unbound')):
            self.section = section
            self.k = self.prior = None
        kind = row.get('score', {}).get('kind')
        if kind == 'K':
            self.prior, self.k = self.k, _amount(scores, scores.window.opening)
        elif kind == 'A':
            self._forecast(seq, scores)
