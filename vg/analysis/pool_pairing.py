"""Fixed, magnitude-blind arithmetic contrasts for two serialized observations."""
from typing import NamedTuple

from vg.analysis.combat_pools import equal, resource
from vg.analysis.companion_windows import residual_step
from vg.analysis.pool_paths import project


class Write(NamedTuple):
    seq: int
    lane: int | None  # None is a signed 041e, otherwise a direct 041d.
    mode: int | None
    value: float


PATHS = {'R': 'residual4', 'S': 'staged', 'B': 'bounded_debit', 'P': 'staged_primary'}
PAIRS = ('RR', 'RS', 'SR', 'SS')


def _run(state, cap, operations, path):
    for op in operations:
        if op.lane is not None:
            state = resource(state, cap, op.lane, op.mode, op.value)
        elif path == 'R':
            state = residual_step(state, cap, op.value)
        else:
            state = project(state, cap, op.value, PATHS[path])
    return state


def _mask(before, cap, suffix):
    """No measured withdrawal or later header may enter the replacement."""
    remaining = resource(before['S'], cap, 5, 0, -before['R'][2])[2]
    predicted = {}
    for pair in PAIRS:
        header, debit = pair
        state = resource(before[header], cap, 5, 0, -before[debit][2])
        predicted[pair] = _run(state, cap, suffix, header)
    # An explicit zero is observationally equivalent to deducting the
    # full staged balance. Skipping the write is a different control.
    predicted['skip'] = _run(before['S'], cap, suffix, 'S')
    return predicted, remaining


def _hits(forecasts, observed):
    return [name for name, x in forecasts.items() if equal(x, observed)]


def compare_pair(initial, cap, writes, grant, debit, observed, *, middle=None):
    """Replay exactly one opening and its next direct lane-5 write.

    Order and sign are given. Only that write's magnitude is masked. Other
    later inputs stay fixed. For a crossing, middle=(index, words) denotes
    the first operation of the second section and the intervening header.
    """
    if not 0 <= grant < debit < len(writes):
        raise ValueError('invalid interval')
    if any(a.seq >= b.seq for a, b in zip(writes, writes[1:])):
        raise ValueError('expected strictly ordered writes')
    if _run(initial, cap, writes[:grant], 'R')[2] != 0:
        raise ValueError('expected an opening from zero')
    start, stop = writes[grant], writes[debit]
    if (start.lane != 5 or start.mode != 0 or start.value <= 0
            or stop.lane != 5 or stop.mode != 0 or stop.value >= 0
            or any(op.lane == 5 for op in writes[grant + 1:debit])):
        raise ValueError('expected consecutive lane-5 grant and withdrawal')

    prefix, suffix = writes[:debit], writes[debit + 1:]
    before = {p: _run(initial, cap, prefix, p) for p in PATHS}
    masked, remaining = _mask(before, cap, suffix)
    amount = {k: state[2] for k, state in before.items()}
    r, s = amount['R'], amount['S']
    result = dict(grant=start.seq, debit=stop.seq, before=amount, remaining=remaining,
                  band='untouched' if r == start.value else 'partial' if r else 'zero',
                  direction='higher' if s > r else 'lower' if s < r else 'equal',
                  suffix=len(suffix), later_direct=sum(op.lane == 5 for op in suffix))
    if middle is not None:
        index, words = middle
        if not grant < index <= debit:
            raise ValueError('invalid intervening observation')
        mid = {p: _run(initial, cap, writes[:index], p) for p in PATHS}
        result['middle_hits'] = _hits(mid, words)
        # Only this control restarts from the intermediate observation.
        result['reset'] = {p: _run(words, cap, writes[index:debit], p)[2] for p in 'RS'}

    actual = -stop.value
    direct_hits = [p for p, x in amount.items() if x == actual]
    result.update(withdrawal=actual, direct_hits=direct_hits)
    if observed is not None:
        conditional = {p: _run(state, cap, writes[debit:], p) for p, state in before.items()}
        result.update(conditional=conditional, observed=observed, masked=masked,
                      header_hits=_hits(conditional, observed), masked_hits=_hits(masked, observed))
        # Joint is a single comparison. If the predicted debit is correct,
        # masked and measured replay necessarily agree for the same path.
        result['joint'] = [p for p in PAIRS if p in result['masked_hits'] and p[1] in direct_hits]
    return result
