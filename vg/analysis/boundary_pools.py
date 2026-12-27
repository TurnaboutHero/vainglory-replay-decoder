"""Prospective pool scenarios and independent, same-subject 0430 row checks.

Pool comparisons share the arithmetic of the combat trace. The action
window is timed from the opening even when that proposal never gets a reply.
Only the +0 reference is compared. It says nothing about who caused a change.
"""
from collections import defaultdict, deque
import math

from .combat_pools import entity_step, impact


WINDOW = 2.2  # recorded seconds, including the right endpoint


def project(seq, state, cap, magnitude):
    if not 0 < magnitude < math.inf:
        return None
    try:
        if len(state) == 1:
            full = plain = [entity_step(state[0], -magnitude)]
        else:
            full = list(impact(state, cap, -magnitude))
            plain = list(impact(state, cap, -magnitude, split=False))
    except ValueError:
        return None
    return dict(seq=seq, seed=list(state), full=full, plain=plain, magnitude=magnitude,
                alert=len(state) == 1 and state[0] > 0 and full[0] == 0)


def classify(before, after, magnitude):
    if abs(before[0] - after[0] - magnitude) <= max(.001, 2e-6 * magnitude):
        return 'linear'
    if not before[0]:
        return 'already_zero'
    moved = ''.join(str(i + 3) for i in range(1, len(before)) if before[i] != after[i])
    if moved:
        return 'aux' + moved + ('_zero' if not after[0] else '')
    return 'remaining' if after[0] else 'floor'


def compare_step(proposal, step, value):
    if not step or value is None or not value < 0:
        return None
    a, b = step['before'], step['predicted']
    delta = a[0] - b[0]
    out = dict(bucket=classify(a, b, -value), decrease=delta, previous=step['previous'])
    if proposal:
        tol = max(.001, 2e-6 * -value)
        initial = proposal['seed'][0]
        out.update(isolated=step['previous'] == proposal['seq'],
                   scalar=abs(delta - proposal['magnitude']) <= tol,
                   plain=abs(delta - (initial - proposal['plain'][0])) <= tol,
                   full=abs(delta - (initial - proposal['full'][0])) <= tol)
    return out


class ActionWatch:
    """Track open non-roster flags by lifetime. A row can close several flags."""

    def __init__(self):
        self.pending = defaultdict(deque)

    def add(self, actor, spawn, seq, time):
        self.pending[actor].append((seq, spawn, time))

    @staticmethod
    def _result(entry, test, reason):
        seq, spawn, _ = entry
        return dict(opening=seq, anchor=spawn, test=test, reason=reason)

    def expire(self, stamp):
        result = []
        for actor in list(self.pending):
            entries = self.pending[actor]
            while entries and stamp > entries[0][2] + WINDOW:
                result.append(self._result(entries.popleft(), 'false', 'elapsed'))
            if not entries:
                del self.pending[actor]
        return result

    def resolve(self, actor, stamp, reason):
        result = []
        for entry in self.pending.pop(actor, ()):
            if reason == 'action' and entry[2] < stamp <= entry[2] + WINDOW:
                result.append(self._result(entry, 'true', reason))
            else:
                result.append(self._result(entry, 'withheld', 'tie' if reason == 'action' else reason))
        return result

    def close(self, last_stamp):
        result = []
        for entries in self.pending.values():
            for entry in entries:
                covered = last_stamp >= entry[2] + WINDOW
                result.append(self._result(entry, 'false' if covered else 'withheld',
                                           'elapsed' if covered else 'cut'))
        self.pending.clear()
        return result
