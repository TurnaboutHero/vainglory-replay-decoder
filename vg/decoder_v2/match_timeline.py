"""An ordered, recording-local view built from the same writes as player state.

No raw payloads, player names, native actor IDs, paths or recording identifiers
belong in this report. Match statistics can still be identifying. Keep it local.
"""

from collections import Counter
from itertools import groupby
from pathlib import Path

from vg.analysis.final_screen_checks import end_request_timeline
from vg.core.native_stats import NativePlayerStats
from vg.core.recorded_mode import nominal_layout, recorded_game_mode
from vg.core.stat_evidence import end_match_requests
from .export_roster import framed_group
from .player_state import PlayerStateResult, _read_player_state, _StateHistory


def _profiles(state: PlayerStateResult, history: _StateHistory):
    """Full-recording labels require consistent identity and raw team evidence."""
    profiles = {}
    first_observation = {}
    for index, (row, source) in enumerate(zip(state.players, history.roster.players, strict=True), 1):
        actor = row.native_actor_id
        reliable = (row.field_status['native_actor_id'].status == 'supported'
                    and actor == source.entity_id
                    and all(o.definition_index == row.definition_index for o in source.observations))
        group = framed_group(source) if reliable else 'unknown'
        profiles[actor] = {
            'key': f'P{index}',
            'hero': row.hero_name if reliable else None,
            'team': {'left': 1, 'right': 2}.get(group),
            'support': {
                name: row.field_status[field].status if reliable else 'identity_unproved'
                for name, field in (('counters', 'kda'), ('gold', 'net_worth'), ('items', 'items'))
            },
        }
        first = source.observations[0]
        first_observation[actor] = (first.section, first.record_offset)
    return profiles, first_observation


def _writes(history, profiles, first_observation):
    """Coalesce readers at one record, without joining different records at equal times."""
    writes = {}

    def add(actor, location, kind, values):
        profile = profiles[actor]
        if profile['support'][kind] != 'supported':
            return
        # A roster may appear after the actor's first snapshot. Expose the
        # then-current baseline only when that association is observable.
        key = max(location, first_observation[actor])
        row = writes.setdefault(key, {'player': profile['key'], 'kind': kind, 'values': {}})
        row['values'].update(values)

    for section, offset, player in history.writes:
        if isinstance(player, NativePlayerStats):
            fields = ('kills', 'deaths', 'assists', 'minion_kills')
            kind = 'counters'
        else:
            fields = ('gold_balance', 'net_worth')
            kind = 'gold'
        add(player.entity_id, (section, offset), kind,
            {field: getattr(player, field) for field in fields})
    for row in history.inventory:
        if row.changed and row.after is not None:
            # Preserve repeated instances and zero quantities, but omit system
            # entries and do not expose the recording's instance identifiers.
            items = [{'definition_id': item.definition_id, 'name': item.name, 'quantity': item.quantity}
                     for item in row.after if not item.hud_hidden]
            add(row.entity_id, (row.section, row.record_offset), 'items', {'items': items})
    return writes


def _team_totals(members, players):
    def total(team, field):
        values = [players.get(key, {}).get(field) for key in team]
        return None if None in values else sum(values)

    return {field: [total(team, field) for team in members]
            for field in ('kills', 'net_worth', 'gold_balance')}


def _series(query, writes, members, request):
    # A tick ends after every record with this timestamp *in this section*.
    # Adjacent sections can share a record time but project to different times.
    ticks, changes, series = [], [], []
    current = {}
    last_totals = None
    reversals = 0
    mapped = query.valid and query.audit.game_time_mapping_valid
    for frame in query.frames:
        for time, records in groupby(frame.records, key=lambda record: record.timestamp):
            projected = frame.game_time(time) if mapped else None
            if mapped and ticks and projected < ticks[-1][2]:
                reversals += 1
            tick = len(ticks)
            ticks.append([frame.number, time, projected])
            changed = False
            for record in records:
                location = (frame.number, record.offset)
                if location == request:
                    changes.append({'kind': 'end_request', 'tick': tick, 'record_offset': record.offset})
                write = writes.get(location)
                if write is None:
                    continue
                key = write['player']
                kind = write['kind'] if key in current else 'baseline'
                previous = current.setdefault(key, {})
                values = {k: v for k, v in write['values'].items() if previous.get(k) != v}
                if values:
                    previous.update(values)
                    changes.append({'kind': kind, 'tick': tick, 'record_offset': record.offset,
                                    'player': key, 'values': values})
                    changed = True
            if members and changed:
                totals = _team_totals(members, current)
                if totals != last_totals:
                    series.append({'tick': tick, **totals})
                    last_totals = totals
    return {
        'status': query.audit.status,
        'tick_fields': ['section', 'record_time', 'projected_game_time'],
        'ticks': ticks,
        'projection_reversals': reversals if mapped else None,
    }, changes, series


def decode_timeline(replay_file: str | Path) -> dict:
    """Return supported changes over an entire audited replay in record order.

    Apply changes through the last tick at or before a record-time cutoff.
    Only use a game-time cutoff if mapped, in coverage and selecting a prefix.
    Unknown values have no baseline. Empty inventory and measured zero are
    explicit values. A late reader failure withholds that actor's entire
    affected history, without suppressing independent fields.
    """
    history = _StateHistory()
    state = _read_player_state(replay_file, history=history)
    return _timeline_from_state(state, history)


def _timeline_from_state(state: PlayerStateResult, history: _StateHistory) -> dict:
    """Build the anonymous projection from one validated roster and its writes."""
    query = history.frames.query
    profiles, first = _profiles(state, history)
    modes = {recorded_game_mode(frame.records) for frame in query.frames}
    size, _ = nominal_layout(next(iter(modes)) if len(modes) == 1 else None)
    counts = Counter(p['team'] for p in profiles.values())
    members = []
    if size and history.roster.valid and counts == {1: size, 2: size}:
        members = [[p['key'] for p in profiles.values() if p['team'] == team] for team in (1, 2)]
    request = None
    terminal = {'status': 'unavailable', 'boundary': None}
    if query.valid:
        queued, terminal = end_request_timeline(query, end_match_requests(history.frames), None)
        if queued is not None:
            request = (queued.frame_index, queued.record_offset)
    clock, changes, totals = _series(query, _writes(history, profiles, first), members, request)
    status = state.support_status
    if status == 'supported' and any(value != 'supported' for profile in profiles.values()
                                      for value in profile['support'].values()):
        status = 'partial'
    return {
        'schema_version': 'decoder_v2.match_timeline.v1',
        'scope': 'recorded_changes',
        'support_status': status,
        'coverage': state.query_timing['coverage'],
        'clock': clock,
        'players': list(profiles.values()),
        'team_size': size,
        'team_status': 'supported' if members else 'unresolved_roster',
        'changes': changes,
        'team_order': [1, 2],
        'team_series': totals,
        'end_request': terminal,
        'winner': None,
        'duration_seconds': None,
        'recording_client': {'status': state.recording_client.status},
        'definitive_analysis': state.definitive_analysis,
    }
