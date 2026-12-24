"""Read model for one private offline library. Names never establish an account."""

from pathlib import Path
import unicodedata

from vg.core.replay_input import discover_replay_files

from .comparison_inputs import collect
from .comparison_stats import FIELDS, _prefix
from .match_timeline import _timeline_from_state
from .player_state import _read_player_state, _StateHistory


VERSION = 'decoder_v2.match_history.v1'


def _name(row):
    # A literal, isolated label from this recording. No filesystem or ID fallback.
    if any(row.field_status[k].status != 'supported' for k in ('name', 'native_actor_id')):
        return None
    label = (row.name or '').strip()
    if not label or any(unicodedata.category(c) in ('Cc', 'Cf', 'Cs') for c in label):
        return None
    return label


def _reviewed_view(doc, game):
    """The linked viewer must stop exactly where the list and detail do."""
    at = game['at']
    if game['stage'] == 'mid':
        doc = _prefix(doc, dict(stage='mid', at_game_time=game['requested_game_time']))
        ticks = doc['clock']['ticks']
        doc['changes'] = [r for r in doc['changes'] if r['kind'] != 'end_request']
        doc['end_request'] = dict(status='unavailable', boundary=None)
        doc['clock']['projection_reversals'] = sum(a[2] > b[2] for a, b in zip(ticks, ticks[1:]))
        doc['coverage'] = dict(doc['coverage'], last_game_time=ticks[-1][2],
                               last_section=ticks[-1][0], section_count=ticks[-1][0] + 1)
    ticks = doc['clock']['ticks']
    if len(ticks) != at['tick'] + 1 or tuple(ticks[-1][1:]) != (at['record_time'], at['projected_game_time']):
        raise ValueError('observation boundary changed')
    return doc


def _moments(player, ticks):
    # Some independent sections share a timestamp. Only its inclusive end is seekable.
    marks = {}
    for kind, i in player['marks'].items():
        marks.setdefault(i, []).append(kind)
    for change in player['changes']:
        marks.setdefault(change['tick'], []).append('items')
    for i in sorted(marks, reverse=True):
        if i + 1 < len(ticks) and ticks[i][1] == ticks[i + 1][1]:
            continue
        yield dict(tick=i, record_time=ticks[i][1], projected_game_time=ticks[i][2], kinds=marks[i])


def _summary(row):
    return dict(team=row['team'], metrics={k: row['metrics'][k] for k in (*FIELDS, 'slots')},
                screen_fields=row['screen_fields'])


def _game(game, doc, roster, private_names):
    profiles = {}
    for p, row in zip(doc['players'], roster, strict=True):
        profiles[p['key']] = (p, _name(row) if private_names else None)
    players = []
    for row in game['players']:
        profile, label = profiles[row['key']]
        if profile['team'] != row['team'] or profile['hero'] != row['hero']:
            raise ValueError('roster changed')
        players.append(dict(**_summary(row), key=row['key'], display_name=label, hero=row['hero'],
                            items=row['items'], item_state=row['item_state'],
                            moments=list(_moments(row, doc['clock']['ticks']))))
    fields = ('id', 'size', 'stage', 'status', 'clock', 'gaps', 'at', 'requested_game_time')
    # Even a well documented screen does not authenticate a server result.
    return dict(**{k: game[k] for k in fields}, players=players,
                teams=[_summary(t) for t in game['teams']],
                screen_winner_team=game['winner'], screen_winner_basis=game['winner_basis'],
                match_date=None, patch=None, winner=None, server_result=None, duration_seconds=None)


def collect_history(paths, observations=None, screens=None, *, private_names=False, on_match=None):
    """Return a v1 index and the comparison input guard. Stream only selected views.

    The comparison gate owns all source rejection, association and deduplication.
    Reopen only its selected recordings to pair the exact player order with the
    timeline. Recheck the input snapshot after both passes and before publication.
    """
    starts = []
    for path in map(Path, paths):
        if path.is_dir():
            starts.extend(discover_replay_files(path, include_orphans=True))
        else:
            starts.append(path)
    report, _, guard = collect(starts, observations, screens)
    games = []
    for game in report['games']:
        history = _StateHistory()
        state = _read_player_state(starts[int(game['id'][1:]) - 1], history=history)
        doc = _reviewed_view(_timeline_from_state(state, history), game)
        games.append(_game(game, doc, state.players, private_names))
        if on_match is not None:
            on_match(game['id'], doc)
        del state, history, doc
    guard.recheck()
    return dict(schema_version=VERSION, name_mode='private' if private_names else 'aliases',
                counts=report['counts'], inputs=report['inputs'], games=games), guard
