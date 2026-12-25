"""One-row companion checks and a separate, quota-blind assist window."""
from .score_signals import DENOMINATOR, PARTNER


class AssistWindow:
    """Predict the number of A writes from the first A companion alone.

    The stop depends on event boundaries and the clock, never the forecast.
    Missing or conflicting *later* weights cannot erase a failed prediction.
    """

    def __init__(self, opening, limit):
        self.opening = opening
        self.limit = limit
        self.members = []
        self.first = None
        self.expected = None
        self.same_weight = 0
        self.problem = None if limit else 'roster'

    def member(self, signal):
        if self.problem:
            return
        if signal.actor.team != self.opening.actor.team:
            self.problem = 'team'
        elif signal.actor == self.opening.actor or any(m.actor == signal.actor for m in self.members):
            self.problem = 'repeated'
        elif len(self.members) >= self.limit:
            self.problem = 'overflow'
        else:
            self.members.append(signal)

    def read(self, signal, emit):
        if self.problem:
            return
        n = DENOMINATOR[signal.value]
        if len(self.members) == 1:
            if n > self.limit:
                self.problem = 'capacity'
                return
            self.expected = n
            self.first = signal.at.seq
            emit(self.first, 'forecast', total=n, remaining=n-1, opening=self.opening.at.seq,
                 initial=self.members[0].at.seq)
        self.same_weight += n == self.expected

    def close(self, at, stop, counts, emit, previous):
        if self.problem:
            reason = self.problem
        elif not self.members:
            counts['share.empty'] += 1
            return previous
        elif self.first is None:
            reason = 'no_first_weight'
        else:
            reason = None
        if reason:
            counts['share.held.' + reason] += 1
            emit(at.seq, 'assist_hold', opening=self.opening.at.seq, reason=reason)
            return previous
        n = len(self.members)
        p = self.expected
        counts['share.checks'] += 1
        counts['share.equal'] += n == p
        counts['share.weights_complete'] += self.same_weight == n
        counts['share.one'] += n == 1
        counts['share.maximum'] += n == self.limit
        counts['share.plus_one'] += n == p + 1
        counts['share.multi'] += p > 1
        counts['share.multi_equal'] += p > 1 and p == n
        counts[f'share.n{p}.observed{n}'] += 1
        if previous is not None:
            counts['share.prior_checks'] += 1
            counts['share.prior_equal'] += previous == n
            counts['share.current_equal'] += p == n
        emit(at.seq, 'share', opening=self.opening.at.seq, first=self.first, stop=stop,
             initial=self.members[0].at.seq, predicted=p, observed=n, equal=p == n,
             weights_complete=self.same_weight == n,
             members=[[s.at.seq, s.name] for s in self.members])
        return p


def compare(counter, signal, at, counts, emit):
    """One physical successor; an unrelated row is a counterexample."""
    kind = counter.kind
    right_word = signal is not None and signal.kind == 'partner' and signal.index == PARTNER[kind]
    same = signal is not None and signal.actor == counter.actor
    eligible = counter.at.covers(at)
    match = eligible and right_word and same
    status = 'match' if match else 'other' if eligible else 'late'
    counts[kind + '.' + status] += 1
    counts[kind + '.other_actor'] += bool(eligible and right_word and not same)
    counts[kind + '.later'] += at.stamp > counter.at.stamp
    if eligible and same and signal.kind == 'partner':
        keys = tuple(PARTNER)
        counts[kind + '.rotated'] += signal.index == PARTNER[keys[(keys.index(kind)+1) % len(keys)]]
    emit(at.seq, 'companion', counter=counter.at.seq, kind=kind, player=counter.name,
         expected=PARTNER[kind], status=status, later=at.stamp > counter.at.stamp)
    return match
