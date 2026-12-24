"""Closed v1 transport shape. These checks cannot establish screen provenance."""

from collections import Counter
import math
import re
import unicodedata

from .comparison_stats import FIELDS
from .timeline_checks import valid_number


VERSION = 'decoder_v2.match_history.v1'
_METRICS = {*FIELDS, 'slots'}
_UNSUPPORTED = {'match_date', 'patch', 'winner', 'server_result', 'duration_seconds'}
_TIMES = {'record_time', 'projected_game_time', 'tick'}
_MARKS = {'observation', 'window_start', 'items', 'peak_cs_start', 'peak_cs_end',
          'peak_gold_start', 'peak_gold_end'}


def safe_label(value):
    return (isinstance(value, str) and bool(value.strip())
            and not any(unicodedata.category(c) in ('Cc', 'Cf', 'Cs') for c in value))


def _check(ok):
    if not ok:
        raise ValueError('invalid match history index')


def _count(n):
    return type(n) is int and 0 <= n <= 2 ** 53 - 1


def _time(row, mapped):
    _check(_count(row['tick']) and valid_number(row['record_time']))
    t = row['projected_game_time']
    _check((type(t) in (float, int) and math.isfinite(t)) if mapped else t is None)


def _summary(row, stage):
    values = row['metrics']
    _check(type(row['team']) is int and row['team'] in (1, 2) and values.keys() == _METRICS)
    for k, n in values.items():
        _check(n is None or (valid_number(n) if k == 'net_worth' else _count(n)))
    _check(isinstance(row['screen_fields'], list))
    for field in row['screen_fields']:
        _check(stage != 'recorded' and field in _METRICS - {'net_worth'} and values[field] is not None)


def _player(p, game, mode):
    _check(p.keys() == {'key', 'display_name', 'hero', 'team', 'metrics', 'items',
                        'item_state', 'screen_fields', 'moments'})
    _check(p['display_name'] is None or (mode != 'aliases' and safe_label(p['display_name'])))
    _check(p['hero'] is None or safe_label(p['hero']))
    _summary(p, game['stage'])
    items = p['items']
    if items is None:
        _check(p['metrics']['slots'] is None and p['item_state'] is None)
    else:
        _check(isinstance(items, list) and p['item_state'] in
               ('baseline', 'resumed', 'return', 'change', 'edge', 'brief'))
        for i in items:
            _check(i.keys() == {'definition_id', 'name', 'quantities'} and _count(i['definition_id']))
            _check(i['name'] is None or safe_label(i['name']))
            _check(isinstance(i['quantities'], list) and i['quantities'] and all(map(_count, i['quantities'])))
        _check(p['metrics']['slots'] == sum(len(i['quantities']) for i in items))

    moments = p['moments']
    _check(isinstance(moments, list) and moments)
    for j, mark in enumerate(moments):
        _check(mark.keys() == _TIMES | {'kinds'} and isinstance(mark['kinds'], list) and mark['kinds'])
        _check(set(mark['kinds']) <= _MARKS and ('observation' in mark['kinds']) == (j == 0))
        _time(mark, game['clock'] == 'accepted')
        if j == 0:
            _check(all(mark[k] == game['at'][k] for k in _TIMES))
        else:
            _check(all(mark[k] < moments[j - 1][k] for k in ('tick', 'record_time')))


def _game(g, mode):
    _check(g.keys() == _UNSUPPORTED | {'id', 'size', 'stage', 'status', 'clock', 'gaps', 'at',
           'requested_game_time', 'teams', 'players', 'screen_winner_team', 'screen_winner_basis'})
    _check(all(g[k] is None for k in _UNSUPPORTED))
    _check(g['stage'] in ('mid', 'final', 'recorded') and _count(g['gaps']))
    _check(type(g['size']) is int and g['size'] in (3, 5))
    _check(g['clock'] in ('accepted', 'record_order_only') and g['at'].keys() == _TIMES)
    _time(g['at'], g['clock'] == 'accepted')
    if g['stage'] == 'mid':
        _check(valid_number(g['requested_game_time']) and g['clock'] == 'accepted')
        _check(g['at']['projected_game_time'] <= g['requested_game_time'])
    else:
        _check(g['requested_game_time'] is None)
    side = g['screen_winner_team']
    if side is None:
        _check(g['screen_winner_basis'] is None)
    else:
        _check(g['stage'] == 'final' and type(side) is int and side in (1, 2)
               and g['screen_winner_basis'] == 'documented_screen_side')

    _check(isinstance(g['teams'], list) and isinstance(g['players'], list))
    _check([t['team'] for t in g['teams']] == [1, 2])
    _check([p['key'] for p in g['players']] == [f'P{i + 1}' for i in range(2 * g['size'])])
    for p in g['players']:
        _player(p, g, mode)
    for team in g['teams']:
        _check(team.keys() == {'team', 'metrics', 'screen_fields'})
        _summary(team, g['stage'])
        members = [p for p in g['players'] if p['team'] == team['team']]
        _check(len(members) == g['size'])
        for k, value in team['metrics'].items():
            values = [p['metrics'][k] for p in members]
            _check(value == (None if None in values else sum(values)))


def validate_index(data):
    """Return local keys only. Reject extra fields, including paths and native identifiers."""
    try:
        _check(data.keys() == {'schema_version', 'name_mode', 'games', 'inputs', 'counts'})
        _check(data['schema_version'] == VERSION and data['name_mode'] in ('aliases', 'private', 'synthetic'))
        _check(isinstance(data['inputs'], list) and isinstance(data['games'], list))
        counts = data['counts']
        _check(counts.keys() == {'total', 'included', 'partial', 'excluded', 'duplicate', 'unselected_annotations'})
        _check(all(map(_count, counts.values())) and counts['total'] == len(data['inputs']))
        selected = []
        for i, r in enumerate(data['inputs'], 1):
            _check(r['id'] == f'M{i:03d}' and r['status'] in ('included', 'partial', 'excluded', 'duplicate'))
            _check(r.keys() == ({'id', 'status', 'reason', 'copy_of'} if r['status'] == 'duplicate'
                                else {'id', 'status', 'reason'}))
            if r['status'] in ('included', 'partial'):
                _check(r['reason'] is None)
                selected.append((r['id'], r['status']))
            else:
                _check(re.fullmatch('[a-z0-9_]+', r['reason']))
                if r['status'] == 'duplicate':
                    _check(re.fullmatch('M[0-9]{3,}', r['copy_of']))
        statuses = Counter(r['status'] for r in data['inputs'])
        _check(all(counts[k] == statuses[k] for k in ('partial', 'excluded', 'duplicate')))
        _check(counts['included'] == len(selected))
        _check(selected == [(g['id'], g['status']) for g in data['games']])
        for g in data['games']:
            _game(g, data['name_mode'])
        return {key for key, _ in selected}
    except (AttributeError, KeyError, TypeError, OverflowError, IndexError) as exc:
        raise ValueError('invalid match history index') from exc
