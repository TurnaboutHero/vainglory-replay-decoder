"""Test simultaneous support, without selecting an alignment from a screen."""

from bisect import bisect_right
from heapq import merge
from itertools import groupby
from math import floor
from operator import itemgetter

from .hud_clock import FIELDS


_RULES = {'nearest_even': round, 'floor': floor, 'half_up': lambda value: floor(value + 0.5)}
_VISIBLE = itemgetter(0)


def _readings(clock, readings):
    if not isinstance(readings, dict) or not readings:
        raise ValueError('expected a nonempty local alias map')
    # When the recording itself is blocked, validate the shape without
    # interpreting even a syntactically plausible alias as a linked actor.
    aliases = clock.teams or {f'P{n}' for n in range(1, 11)}
    for key, row in readings.items():
        if key not in aliases or not isinstance(row, dict) or not row:
            raise ValueError('expected a supported local alias and a nonempty field map')
        for field, value in row.items():
            if field not in FIELDS or type(value) is not int or not 0 <= value < 2**31:
                raise ValueError('invalid HUD observation')
            yield key, field, value


def _changes(column, expected, convert):
    """Enter or leave the set of matching rows, in original visible order."""
    active = False
    for visible, _, value, _, _ in column:
        current = convert(value) == expected
        if current != active:
            yield visible, 1 if current else -1
            active = current


def _support(streams, book, scopes):
    # Each event changes membership of one cell. Apply all writes made
    # visible by one row together, including delayed roster association.
    out = {name: dict(prefixes=0, tick_ends=0) if bounds else None for name, bounds in scopes.items()}
    active = 0
    start = None
    for seq, changes in groupby(merge(*streams, [(len(book), 0)]), key=_VISIBLE):
        if active == len(streams):
            for name, bounds in scopes.items():
                if not bounds:
                    continue
                lo, hi = max(start, bounds[0]), min(seq, bounds[1])
                if lo < hi:
                    out[name]['prefixes'] += hi - lo
                    following = book.tick_count if hi == len(book) else book.position(hi).tick
                    out[name]['tick_ends'] += following - book.position(lo).tick
        active += sum(delta for _, delta in changes)
        start = seq
    return out


def _classify(cell, column, value, convert, a, b):
    if cell['status'] == 'unavailable':
        return 'unavailable'
    if cell['left_changes'] or cell['left_baseline']:
        return 'left_edge'
    first = bisect_right(column, a, key=_VISIBLE) - 1
    stop = bisect_right(column, b, key=_VISIBLE)
    seen = {convert(row[2]) for row in column[first:stop]}
    if value not in seen:
        return 'no_support'
    return 'invariant' if len(seen) == 1 else 'timing_sensitive'


def _identity(value):
    return value


def compare_hud(clock, second, readings, *, context='unknown', playhead_second=None):
    """Compare integer readings keyed by local aliases bound independently by the caller.

    Count compatible *ordered prefixes* and full tick ends, never a best time.
    Whole-recording support is a necessary-condition check only. It cannot
    approve a missing clock, replace a failed probe or establish identity.
    """
    observed = list(_readings(clock, readings))
    result = clock.window(second, context=context, playhead_second=playhead_second)
    history = clock.view.state.fields
    columns = {(k, f): history.columns.get(k, {}).get(f) for k, f, _ in observed}
    blockers = clock.blockers[:]
    if clock.book.gaps:
        blockers.append('record_gap')
    if any(not column for column in columns.values()):
        blockers.append('unavailable')
    if any(key in history.first_conflict for key in columns):
        blockers.append('checkpoint_conflict')
    recording = None if blockers else (0, len(clock.book))
    projected = cells = None
    if result['status'] == 'conditional':
        a, b = result['left']['seq'], result['last']['seq']
        cells = {}
        projected = a, b + 1
        for k, f, value in observed:
            convert = round if f == 'gold_balance' else _identity
            cell = result['fields'][k][f]
            status = _classify(cell, columns[k, f], value, convert, a, b)
            cells.setdefault(k, {})[f] = status
            if status == 'unavailable':
                projected = None

    tests = {}
    balance_observed = any(f == 'gold_balance' for _, f, _ in observed)
    for name, rule in _RULES.items():
        if not balance_observed and name != 'nearest_even':
            continue
        streams = [_changes(columns[k, f] or (), value, rule if f == 'gold_balance' else _identity)
                   for k, f, value in observed]
        tests[name] = _support(streams, clock.book, dict(recording=recording, projected=projected))
    result['comparison'] = dict(primary='nearest_even', observed_cells=len(observed), cells=cells,
                                recording_blockers=blockers, rules=tests)
    return result
