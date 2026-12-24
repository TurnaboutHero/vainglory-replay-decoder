"""Comparable checkpoints on the recorded clock of an already clipped history view."""

from bisect import bisect_right

from .comparison_stats import _point, _span, _stamp
from .player_growth import analyze_growth
from .timeline_checks import MAX_GAP_SECONDS, WINDOW_SECONDS, projection_cutoff

GAME_TARGETS = (300, 600, 900, 1200)
CHECKPOINTS = (120, *GAME_TARGETS)
RATES = {'net_worth': 'gold_per_minute', 'minion_kills': 'cs_per_minute'}


def _as_of(ticks, target):
    i = bisect_right(ticks, target, key=lambda row: row[1]) - 1
    if i < 0 or target > ticks[-1][1]:
        return None, 'outside'
    # Retain both neighbors until after testing the boundary. An exact left
    # edge remains observable. Never jump into an unobserved future interval.
    if ticks[i][1] < target and ticks[i + 1][1] - ticks[i][1] > MAX_GAP_SECONDS:
        return None, 'gap'
    return i, None


def _player(profile, ticks, i, first, seconds):
    here = _point(profile, ticks, i)
    before = _point(profile, ticks, first) if first is not None else None
    row = dict(key=profile['key'], team=profile['team'], kills=here['kills'])
    for field, rate in RATES.items():
        row[field] = here[field]
        row[rate] = None
        span = _span(profile['series'][field], i)
        if before and span and span['first_tick'] <= first:
            row[rate] = (here[field] - before[field]) * 60 / seconds
    return row


def _teams(series, i, players):
    """Keep only complete player sums corroborated by the timeline at this tick."""
    j = bisect_right(series, i, key=lambda row: row['tick']) - 1
    teams = [dict(team=1), dict(team=2)]
    for field, name in (('net_worth', 'gold_gap'), ('kills', 'kill_gap')):
        gap = None
        if j >= 0 and all(p[field] is not None for p in players):
            a, b = (sum(p[field] for p in players if p['team'] == team) for team in (1, 2))
            if series[j].get(field) == [a, b]:
                gap = a - b
        teams[0][name] = gap
        teams[1][name] = None if gap is None else -gap
    return teams


def sample_windows(doc, targets=CHECKPOINTS, *, growth=None):
    """Use the same supported spans, resets and seek semantics as the growth viewer."""
    growth = growth or analyze_growth(doc)
    if growth['status'] == 'unavailable':
        raise ValueError('unavailable_growth')
    ticks = doc['clock']['ticks']
    samples = []
    for target in targets:
        i, reason = _as_of(ticks, target)
        sample = dict(target=target, at=None, start=None, seconds=None, reason=reason, players=[], teams=[])
        samples.append(sample)
        if i is None:
            continue
        sample['at'] = _stamp(ticks, i)
        first, _ = _as_of(ticks, ticks[i][1] - WINDOW_SECONDS)
        if first is not None:
            sample['start'] = _stamp(ticks, first)
            sample['seconds'] = ticks[i][1] - ticks[first][1]
        rows = [_player(p, ticks, i, first, sample['seconds']) for p in growth['players']]
        sample.update(players=rows, teams=_teams(doc['team_series'], i, rows))
    return samples


def _loadout(profile, ticks, i):
    state = _point(profile, ticks, i)
    states = profile['builds']['states']
    row = dict(key=profile['key'], items=state['items'], item_state=None, since=None,
               net_worth=state['net_worth'], minion_kills=state['minion_kills'])
    if state['items'] is not None:
        j = bisect_right(states, i, key=lambda s: s['start']['tick']) - 1
        bag = states[j]
        row['since'] = bag['start']
        # Later observations may confirm a hold in the full growth report.
        # A checkpoint may only use what was already sustained at its tick.
        confirmed = bag['held_by'] and bag['held_by']['tick'] <= i
        row['item_state'] = bag['kind'] if confirmed else 'edge'
    return row


def game_windows(doc, targets=GAME_TARGETS, *, growth=None):
    """Holdings at projected game times. No fallback to a record-clock sample."""
    growth = growth or analyze_growth(doc)
    if growth['status'] == 'unavailable':
        raise ValueError('unavailable_growth')
    ticks = doc['clock']['ticks']
    samples = []
    for target in targets:
        i, reason = projection_cutoff(doc['clock'], target)
        # A jump in the projected clock may skip the target even where the
        # record clock was continuous. Do not compare a stale projected state.
        if i is not None and ticks[i][2] != target and ticks[i + 1][2] - ticks[i][2] > MAX_GAP_SECONDS:
            i, reason = None, 'gap'
        at = _stamp(ticks, i) if i is not None else None
        players = [_loadout(p, ticks, i) for p in growth['players']] if at else []
        samples.append(dict(target=target, at=at, reason=reason, players=players))
    return samples
