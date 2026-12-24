"""Separate recording endpoints, paired screens and documented result sides.

The input to build_game is the decoder's own timeline. Never accept actor names
or caller-provided hero names as substitutes for its corroborated roster.
"""

from bisect import bisect_right
from collections import Counter, defaultdict
from itertools import chain
import re
from statistics import fmean, median

from .player_growth import analyze_growth
from .timeline_checks import MAX_GAP_SECONDS, WINDOW_SECONDS, analysis_blocker, valid_number


FIELDS = ('kills', 'deaths', 'assists', 'minion_kills', 'net_worth')
METRICS = (*FIELDS, 'gold_per_minute', 'cs_per_minute', 'slots')
DIMENSIONS = ('hero', 'team', 'position', 'role')
POSITIONS = ('lane', 'top', 'middle', 'bottom', 'jungle', 'roam')
ROLES = ('captain', 'carry', 'jungler')
SIDES = ('blue', 'orange')


class Withheld(ValueError):
    """A reason code safe to include in a local report."""


def _check(condition, reason='invalid_evidence'):
    if not condition:
        raise Withheld(reason)


def _explicit(field, choices=None):
    if field is None:
        return None
    _check(isinstance(field, dict) and field.get('source') == 'explicit_label')
    v = field.get('value')
    _check(isinstance(v, str) and (v in choices if choices else re.fullmatch(r'[0-9]{1,4}(?:\.[0-9]{1,5}){1,3}', v)))
    return v


def _prefix(doc, obs):
    stage = obs['stage'] if obs is not None else 'recorded'
    ticks = doc['clock']['ticks']
    if stage != 'mid':
        status = doc['end_request']['status']
        _check(status == 'queued_request', 'missing_end' if status == 'missing' else 'ambiguous_end')
        _check(obs is None or obs.get('at_game_time') is None)
        return doc

    # Retrospective filters and peaks must not use post-screen ticks.
    target = obs.get('at_game_time')
    _check(valid_number(target))
    _check(doc['clock']['status'] == 'accepted', 'unmapped_time')
    times = [t[2] for t in ticks]
    _check(all(valid_number(t) for t in times) and times[0] <= target <= times[-1], 'unmapped_time')
    count = sum(t <= target for t in times)
    _check(all(t <= target for t in times[:count]), 'ambiguous_time')
    if count < len(ticks):
        # Check both neighbors before clipping hides the gap. An exact observation
        # at the left edge needs no evidence from the other side of the break.
        interval = ticks[count][1] - ticks[count - 1][1]
        _check(interval > 0, 'ambiguous_time')
        _check(times[count - 1] == target or interval <= MAX_GAP_SECONDS, 'ambiguous_time')
    return dict(doc, clock=dict(doc['clock'], ticks=ticks[:count]),
                changes=[c for c in doc['changes'] if c['tick'] < count],
                team_series=[r for r in doc['team_series'] if r['tick'] < count],
                end_request={'status': 'not_evaluated'})


def _labels(doc, obs):
    if obs is None:
        return {}, None, None, None
    _check(obs['stage'] in ('mid', 'final'))
    people = {p['key']: p for p in doc['players']}
    rows = obs.get('rows')
    _check(isinstance(rows, list) and len(rows) == len(people), 'screen_mismatch')
    # Reproduce the original as-of table only to check pairing. Sparse values
    # carried over a gap never license a measurement in the growth analysis.
    direct = defaultdict(dict)
    for e in doc['changes']:
        if 'player' in e:
            direct[e['player']].update(e['values'])
    labels, sides = {}, {}
    coverage = Counter()
    for row in rows:
        _check(isinstance(row, dict))
        key, side = row.get('player'), row.get('side')
        _check(isinstance(key, str) and key in people and key not in labels and side in SIDES, 'screen_mismatch')
        team = people[key]['team']
        _check(sides.setdefault(side, team) == team, 'screen_mismatch')
        labels[key] = dict(position=_explicit(row.get('position'), POSITIONS),
                           role=_explicit(row.get('role'), ROLES), screen_fields=[])
        state = direct[key]
        for k in ('kills', 'deaths', 'assists', 'cs', 'slots'):
            x = row.get(k)
            if k in ('cs', 'slots') and x is None:
                continue
            _check(type(x) is int and x >= 0)
            if k == 'slots':
                observed = len(state['items']) if state.get('items') is not None else None
            else:
                observed = state.get('minion_kills' if k == 'cs' else k)
            _check(x == observed, 'screen_mismatch')
            coverage[k] += 1
            labels[key]['screen_fields'].append('minion_kills' if k == 'cs' else k)
    _check(set(sides.values()) == {1, 2}, 'screen_mismatch')
    winner = obs.get('winner_side')
    if winner is not None:
        _check(obs['stage'] == 'final' and winner in SIDES and
               obs.get('winner_basis') == 'documented_screen_side')
    else:
        _check(obs.get('winner_basis') is None)
    return labels, sides.get(winner), _explicit(obs.get('version')), dict(coverage)


def _stamp(ticks, i):
    return dict(tick=i, record_time=ticks[i][1], projected_game_time=ticks[i][2])


def _span(series, tick):
    rows = series['spans']
    idx = bisect_right(rows, tick, key=lambda s: s['first_tick']) - 1
    if idx >= 0 and tick <= rows[idx]['last_tick']:
        return rows[idx]


def _point(profile, ticks, i):
    point = _stamp(ticks, i)
    for k in FIELDS:
        span = _span(profile['series'][k], i)
        point[k] = None
        if span:
            pts = span['points']
            point[k] = pts[bisect_right(pts, i, key=lambda p: p[0]) - 1][3]
    states = profile['builds']['states']
    j = bisect_right(states, i, key=lambda s: s['start']['tick']) - 1
    state = states[j] if j >= 0 and i <= states[j]['through']['tick'] else None
    return dict(point, items=state['items'] if state else None, item_state=state['kind'] if state else None)


def _player(p, labels, ticks):
    last = len(ticks) - 1
    current = _point(p, ticks, last)
    metrics = {k: current[k] for k in FIELDS}
    items = current['items']
    metrics['slots'] = None if items is None else sum(len(x['quantities']) for x in items)
    idx = bisect_right(ticks, ticks[last][1] - WINDOW_SECONDS, key=lambda t: t[1]) - 1
    marks = {'observation': last}
    for k, short in (('net_worth', 'gold'), ('minion_kills', 'cs')):
        series = p['series'][k]
        span = _span(series, last)
        rate = None
        if span and idx >= span['first_tick']:
            marks['window_start'] = idx
            delta = current[k] - _point(p, ticks, idx)[k]
            rate = delta * 60 / (ticks[last][1] - ticks[idx][1])
        metrics[short + '_per_minute'] = rate
        if peak := series['largest_gain']:
            for edge in ('start', 'end'):
                marks[f'peak_{short}_{edge}'] = peak[edge]['tick']
    changes = [dict(tick=s['start']['tick'], held_tick=s['held_by']['tick'], difference=s['difference'])
               for s in p['builds']['states'] if s['kind'] == 'change']
    indices = set(marks.values()) | {i for e in changes for i in (e['tick'], e['held_tick'])}
    return dict(key=p['key'], team=p['team'], hero=p['hero'], position=labels.get('position'),
                role=labels.get('role'), screen_fields=labels.get('screen_fields', []),
                metrics=metrics, items=items, item_state=current['item_state'],
                unconfirmed_hold=current['item_state'] == 'edge', marks=marks, changes=changes,
                points=[_point(p, ticks, i) for i in sorted(indices)])


def _team(players, team):
    members = [p for p in players if p['team'] == team]
    metrics = {}
    for k in METRICS:
        values = [p['metrics'][k] for p in members]
        metrics[k] = sum(values) if None not in values else None
    inventories = [p['items'] for p in members]
    checked = [k for k in METRICS if all(k in p['screen_fields'] for p in members)]
    return dict(team=team, metrics=metrics, screen_fields=checked,
                unconfirmed_hold=any(p['unconfirmed_hold'] for p in members),
                items=list(chain.from_iterable(inventories))
                if None not in inventories else None)


def build_game(doc, alias, mode, obs=None):
    """One observed endpoint per accepted recording, never a prediction."""
    _check(obs is None or isinstance(obs, dict) and obs.get('stage') in ('final', 'mid'))
    if reason := analysis_blocker(doc):
        raise Withheld(reason)
    prefix = _prefix(doc, obs)
    ticks = prefix['clock']['ticks']
    growth = analyze_growth(prefix)
    _check(growth['status'] != 'unavailable', growth['reason'])
    labels, winner, version, coverage = _labels(prefix, obs)
    players = [_player(p, labels.get(p['key'], {}), ticks) for p in growth['players']]
    partial = growth['status'] == 'partial' or any(None in p['metrics'].values() for p in players)
    return dict(id=alias, size=doc['team_size'], mode=mode, version=version,
                status='partial' if partial else 'included', stage=obs['stage'] if obs else 'recorded',
                at=_stamp(ticks, len(ticks) - 1), requested_game_time=obs.get('at_game_time') if obs else None,
                clock=growth['clock']['status'], gaps=growth['clock']['long_gaps'], screen_checks=coverage,
                end_status=prefix['end_request']['status'],
                winner=winner, winner_basis='documented_screen_side' if winner else None,
                players=players, teams=[_team(players, t) for t in (1, 2)])


def _metric(values):
    available = [v for v in values if v is not None]
    return dict(n=len(available), missing=len(values) - len(available),
                mean=fmean(available) if available else None, median=median(available) if available else None)


def _inventory(entries):
    holders, slots, builds = Counter(), Counter(), Counter()
    known = 0
    for _, row in entries:
        if row['items'] is None:
            continue
        known += 1
        bag = defaultdict(list)
        for item in row['items']:
            bag[item['definition_id'], item['name']].extend(item['quantities'])
        holders.update(bag.keys())
        slots.update({k: len(v) for k, v in bag.items()})
        builds[tuple(sorted((k, tuple(sorted(v))) for k, v in bag.items()))] += 1
    items = [dict(definition_id=k[0], name=k[1], slots=slots[k], holders=holders[k])
             for k in sorted(holders, key=lambda k: (-holders[k], -slots[k], k))]
    sets = [dict(n=n, items=[dict(definition_id=k, name=name, quantities=list(q))
                             for (k, name), q in build]) for build, n in builds.most_common()]
    return dict(known=known, missing=len(entries) - known, items=items, configurations=sets,
                unconfirmed_hold=sum(row['unconfirmed_hold'] for _, row in entries if row['items'] is not None))


def _group(value, entries):
    by_game = defaultdict(set)
    winners = {}
    for game, row in entries:
        by_game[game['id']].add(row['team'])
        winners[game['id']] = game['winner']
    # A mirror pick, unknown label or unobserved outcome cannot be a win or
    # loss. A repeated pick on the same side is still just one result.
    results = [winners[k] in teams for k, teams in by_game.items()
               if value is not None and len(teams) == 1 and winners[k] is not None]
    return dict(value=value, games=len(by_game), n=len(entries),
                results=dict(known=len(results), missing=len(by_game) - len(results),
                             wins=sum(results), rate=fmean(results) if results else None),
                metrics={k: _metric([row['metrics'][k] for _, row in entries]) for k in METRICS},
                # A hidden slot or CS field can be present in the recording
                # without contributing to independently comparable observations.
                comparable={k: sum(k in row['screen_fields'] and row['metrics'][k] is not None
                                   for _, row in entries) for k in METRICS},
                inventory=_inventory(entries))


def _cohort(key, games):
    players = [p for game in games for p in game['players']]
    groups = {}
    for dim in DIMENSIONS:
        bucket = defaultdict(list)
        for game in games:
            for row in game['teams' if dim == 'team' else 'players']:
                bucket[row[dim]].append((game, row))
        order = sorted(bucket, key=lambda v: (v is None, -len(bucket[v]), v))
        groups[dim] = [_group(v, bucket[v]) for v in order]
    coverage = {field: sum(p[field] is not None for p in players) for field in ('hero', 'position', 'role')}
    return dict(size=key[0], mode=key[1], stage=key[2], version=key[3],
                ids=[game['id'] for game in games], recordings=len(games), players=len(players),
                coverage=coverage, known_winners=sum(g['winner'] is not None for g in games),
                partial=sum(g['status'] == 'partial' for g in games), groups=groups)


def summarize(games):
    """No pooled estimate across modes, observation stages or version labels."""
    sets = defaultdict(list)
    for g in games:
        sets[g['size'], g['mode'], g['stage'], g['version']].append(g)
    return [_cohort(key, group) for key, group in sorted(sets.items(), key=lambda kv: -len(kv[1]))]
