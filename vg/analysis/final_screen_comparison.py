import argparse
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import re

from vg.analysis.deferred_gold import DeferredGoldRefresh, compare_deferred
from vg.analysis.final_screen_checks import (
    comparison, duration_projection, end_request_timeline, gold_comparison, team_checks,
    display_diagnostics, playback_projection, terminal_checks, winner_request, WorthCheckpoints,
)
from vg.core.display_values import GoldRefreshTracker, parse_display_evidence, validate_terminal_display
from vg.core.native_gold import read_native_gold
from vg.core.native_query import AuditedFrames
from vg.core.native_stats import read_native_stats
from vg.core.replay_output import ReportInputs, validate_report_outputs, write_report_output
from vg.core.stat_evidence import inspect_replay_metadata
from vg.core.vgr_parser import VGRParser
from vg.decoder_v2.completeness import load_frames
from vg.decoder_v2.export_roster import export_roster
from vg.decoder_v2.player_state import checked_reader_results


FIELDS = {'kills': 'kills', 'deaths': 'deaths', 'assists': 'assists', 'cs': 'minion_kills'}


def _count(value, label: str) -> int:
    if type(value) is not int or value < 0:
        raise ValueError(f'{label} must be a non-negative integer')
    return value


def _gold_label(value, key: str) -> None:
    if value is None:
        return
    if not isinstance(value, str) or not re.fullmatch(r'[0-9]+(?:\.[0-9]+)?k?', value):
        raise ValueError(f'{key} must retain the displayed number')


def _validate_observation(observation: dict) -> None:
    if not isinstance(observation, dict):
        raise ValueError('Observation must be an object')
    if observation.get('schema_version') != 'vg.final-screen-observation.v1':
        raise ValueError('Unsupported observation schema_version')
    if observation.get('capture_stage') != 'final_screen':
        raise ValueError('Observation must identify a final_screen capture')
    for key, pattern in [('replay_scope', r'sha256:[0-9a-f]{64}'),
                         ('screenshot_sha256', r'[0-9a-f]{64}')]:
        value = observation.get(key)
        if not isinstance(value, str) or not re.fullmatch(pattern, value):
            raise ValueError(f'Missing or invalid {key}')
    provenance = observation.get('provenance')
    if not isinstance(provenance, dict) or provenance.get('transcription_method') != 'manual_visual':
        raise ValueError('provenance must identify manual_visual transcription')
    if not isinstance(provenance.get('observed_at_utc'), str) or not provenance['observed_at_utc'].strip():
        raise ValueError('provenance requires observed_at_utc')
    mapping = observation.get('screen_side_to_team')
    if (not isinstance(mapping, dict) or set(mapping) != {'blue', 'orange'}
            or not all(isinstance(value, str) for value in mapping.values())
            or set(mapping.values()) != {'left', 'right'}):
        raise ValueError('screen_side_to_team must map blue/orange to distinct left/right teams')
    winner = observation.get('winner_screen_side')
    if 'winner_screen_side' not in observation or (winner is not None and (
            not isinstance(winner, str) or winner not in mapping)):
        raise ValueError('winner_screen_side must be an observed side or explicit null')
    if 'result_display' in observation and (
            not isinstance(observation['result_display'], str) or not observation['result_display'].strip()):
        raise ValueError('result_display must retain nonempty displayed text')
    if 'duration_display' not in observation:
        raise ValueError('duration_display requires the visible clock or explicit null')
    duration = observation['duration_display']
    if duration is not None and (
            not isinstance(duration, str) or not re.fullmatch(r'[0-9]+:[0-5][0-9]', duration)):
        raise ValueError('duration_display must retain the displayed minutes:seconds')
    for key, validate in (('team_kills', _count), ('team_gold_display', _gold_label)):
        if key in observation:
            values = observation[key]
            if not isinstance(values, dict) or set(values) != set(mapping):
                raise ValueError(f'{key} must include both blue and orange')
            for value in values.values():
                validate(value, key)
    rows = observation.get('players')
    if not isinstance(rows, list) or not rows:
        raise ValueError('players must contain the complete observed roster')
    ids = set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError('Player observation must be an object')
        eid = _count(row.get('entity_id_be'), 'entity_id_be')
        if not 0 < eid < 0xffffffff or eid in ids:
            raise ValueError('Player entity IDs must be unique positive native actor IDs below 0xffffffff')
        ids.add(eid)
        if not isinstance(row.get('screen_side'), str) or row['screen_side'] not in mapping:
            raise ValueError('Player screen_side is missing or unsupported')
        for key in FIELDS:
            if key == 'cs' and key in row and row[key] is None:
                continue
            _count(row.get(key), key)
        if 'gold_display' not in row:
            raise ValueError('gold_display requires the visible label or explicit null')
        _gold_label(row['gold_display'], 'gold_display')


def _inputs(replay_file, observation_file, screenshot_file, display_evidence_file) -> ReportInputs:
    replay = Path(replay_file)
    if not replay.is_file() or not replay.name.endswith('.0.vgr'):
        raise ValueError('Use one explicit .0.vgr replay file')
    files = [Path(observation_file), Path(screenshot_file)]
    if display_evidence_file is not None:
        files.append(Path(display_evidence_file))
    return ReportInputs(files=files, replays=(replay,))


def compare_final_screen(replay_file: str, observation_file: str, screenshot_file: str,
                         *, display_evidence_file: str | Path | None = None,
                         playback_speed: float | None = None,
                         defer_gold_side: str | None = None, explain_display: bool = False) -> dict:
    inputs = _inputs(replay_file, observation_file, screenshot_file, display_evidence_file)
    return _compare(inputs, playback_speed, defer_gold_side=defer_gold_side, explain_display=explain_display)


def _compare(inputs: ReportInputs, playback_speed: float | None = None, *,
             defer_gold_side: str | None = None, explain_display: bool = False) -> dict:
    if type(explain_display) is not bool:
        raise ValueError('explain_display must be boolean')
    if defer_gold_side is not None and defer_gold_side not in ('blue', 'orange'):
        raise ValueError('defer_gold_side must be blue or orange')
    replay_file = str(inputs.replays[0])
    observation_file, screenshot_file, *receipt_files = inputs.files
    raw_observation = observation_file.read_bytes()
    observation = parse_display_evidence(raw_observation)
    _validate_observation(observation)
    with screenshot_file.open('rb') as image:
        if not image.peek(1):
            raise ValueError('An empty screenshot cannot establish a final screen')
        screenshot_hash = hashlib.file_digest(image, 'sha256').hexdigest()
    if screenshot_hash != observation['screenshot_sha256']:
        raise ValueError('screenshot hash does not match the observation')
    frames = AuditedFrames(tuple(load_frames(replay_file)))
    metadata = inspect_replay_metadata(frames)
    evidence = metadata.evidence
    if not evidence.recording_valid or not frames.query.valid:
        raise ValueError(f'Recording invalid: {evidence.recording_reason}. {frames.query.reason}')
    if evidence.replay_scope != observation['replay_scope']:
        raise ValueError('Replay scope does not match the observation')
    # Only old marker-only recordings use the legacy 16-bit parser. Never
    # let a missing framed actor turn an incomplete transcription into a match.
    teams = {} if metadata.has_framed_roster else VGRParser(replay_file, auto_truth=False).parse()['teams']
    identities, reason = export_roster(teams, frames, metadata.has_framed_roster)
    if reason:
        raise ValueError(reason)
    roster = {player.entity_id_be: player for player in identities}
    if set(roster) != {row['entity_id_be'] for row in observation['players']}:
        raise ValueError('Observed player IDs do not cover the exact recorded roster')
    mapping = observation['screen_side_to_team']
    for row in observation['players']:
        player = roster[row['entity_id_be']]
        if mapping[row['screen_side']] != player.team:
            raise ValueError('Observed screen side contradicts the recorded roster mapping')
        if 'name' in row and row['name'] != player.name:
            raise ValueError('Observed name does not match its recorded entity')
    native = read_native_stats(frames, roster, allow_partial=True)
    by_id, _ = checked_reader_results(native, roster, frames.query.record_boundary)
    duration = observation['duration_display']
    projection = duration_projection(duration, frames.query.applied_game_time)
    request, timeline = end_request_timeline(frames.query, evidence.terminal_requests,
                                             projection['observed_seconds'])
    refresh = (GoldRefreshTracker.for_end(evidence.terminal_requests)
               if metadata.has_framed_roster and request is not None else None)
    both_teams = metadata.has_framed_roster and {p.team for p in identities} == {'left', 'right'}
    deferred = None
    if defer_gold_side is not None and refresh is not None and both_teams:
        selected = {eid for eid, player in roster.items() if player.team == mapping[defer_gold_side]}
        deferred = DeferredGoldRefresh(frames.query, selected)

    def record_worth(actor, timestamp, value):
        refresh.record(actor, timestamp, value)
        if deferred is not None:
            deferred.record(actor, timestamp, value)

    checkpoints = {actor: WorthCheckpoints() for actor in roster} if explain_display else {}

    def checkpoint(actor, timestamp, accumulated, repeated):
        checkpoints[actor].record(timestamp, accumulated, repeated)

    gold = read_native_gold(frames, roster, allow_partial=True,
                            on_net_worth=record_worth if refresh is not None else None,
                            on_worth_checkpoint=checkpoint if explain_display else None)
    resources, _ = checked_reader_results(gold, roster, frames.query.record_boundary)
    worth = {actor: resources[actor].net_worth if actor in resources else None for actor in roster}
    case, labels, receipt_hash = None, {}, None
    if receipt_files:
        if not metadata.has_framed_roster:
            raise ValueError('A terminal display receipt requires a framed actor roster')
        raw_receipt = receipt_files[0].read_bytes()
        receipt_hash = hashlib.sha256(raw_receipt).hexdigest()
        case, labels = validate_terminal_display(
            parse_display_evidence(raw_receipt), evidence.replay_scope, frames.query, worth, 'recorded_end')
        if case['screenshot_sha256'] != screenshot_hash:
            raise ValueError('Terminal display screenshot differs from this observation')
    inputs.recheck()
    players = []
    matched = unavailable = hidden = 0
    observed_fields = set()
    for row in observation['players']:
        eid = row['entity_id_be']
        fields = {}
        for observed_key, native_key in FIELDS.items():
            actual = getattr(by_id[eid], native_key) if eid in by_id else None
            status = comparison(row[observed_key], actual)
            if status == 'not_observed':
                hidden += 1
            else:
                observed_fields.add(native_key)
                matched += status == 'matched'
                unavailable += status == 'unavailable'
            fields[observed_key] = {'native': actual, 'observed': row[observed_key], 'status': status}
        refresh_label = refresh.label(eid) if refresh is not None and eid in resources else None
        players.append({'entity_id_be': eid, 'name': roster[eid].name,
                        'team': roster[eid].team, 'screen_side': row['screen_side'], 'fields': fields,
                        'gold': gold_comparison(row['gold_display'], worth[eid], labels.get(eid), refresh_label)})
    total = len(players) * len(FIELDS) - hidden
    status = 'unavailable' if unavailable else ('matched' if matched == total else 'mismatch')
    winner_side = observation['winner_screen_side']
    team_kills, team_gold = team_checks(observation, players, worth if refresh is not None else None)
    checks = {
        'server_final_result_certified': False,
        'team_kills': team_kills, 'team_gold': team_gold,
        'winner_request': winner_request(winner_side, mapping, request, framed_teams=both_teams),
        'end_request_timeline': timeline,
        'duration_projection': projection,
        'playback_projection': playback_projection(frames.query, projection['observed_seconds'], playback_speed),
        'terminal_display': None if case is None else terminal_checks(case, receipt_hash, duration, players),
    }
    if explain_display:
        checks['display_diagnostics'] = display_diagnostics(
            frames.query, checks, players, worth, refresh, labels, checkpoints)
    if defer_gold_side is not None:
        checks['deferred_gold'] = compare_deferred(defer_gold_side, players, resources, deferred)
    return {'schema_version': 'vg.final-screen-comparison.v1',
            'scope': 'recording_specific_final_screen', 'accepted_for_index': False,
            'compared_field_names': [field for field in FIELDS.values() if field in observed_fields],
            **({'not_observed_fields': hidden} if hidden else {}),
            'observation_only_fields': ['gold', 'winner', 'duration', 'result'],
            'comparison_scope': 'K/D/A/CS counters for this recording and the supplied hash-bound screenshot and manual transcription.',
            'comparison_status': status, 'matched_fields': matched, 'compared_fields': total - unavailable,
            'unavailable_fields': unavailable, 'mismatched_fields': total - unavailable - matched,
            'replay_scope': evidence.replay_scope, 'screenshot_sha256': screenshot_hash,
            'observation_sha256': hashlib.sha256(raw_observation).hexdigest(),
            'provenance': observation['provenance'],
            'transcription_status': 'caller_asserted_manual_visual',
            'native_status': native.status, 'native_reason': native.reason,
            'as_of_game_time': native.as_of_game_time, 'recording_evidence': asdict(evidence),
            'players': players, 'result_checks': checks,
            'observed_winner': {'screen_side': winner_side,
                                'recorded_team': mapping.get(winner_side) if both_teams else None,
                                'status': 'observation_only' if winner_side is not None else 'not_observed'},
            'observed_result': {'display': observation.get('result_display'),
                                'status': 'observation_only' if 'result_display' in observation else 'not_observed'},
            'observed_duration': {'display': duration, 'native_seconds': None,
                                  'status': 'not_observed' if duration is None else 'observation_only'}}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description='Compare recorded K/D/A/CS with one transcribed screenshot. Separate checks show '
                    'team kills, the queued request, time projection and optional display labels. '
                    'These observations cannot authorize final index statistics.')
    parser.add_argument('replay', help='Explicit numbered .0.vgr file')
    parser.add_argument('--observation', required=True)
    parser.add_argument('--screenshot', required=True)
    parser.add_argument('--display-evidence',
                        help='Optional terminal display receipt for this exact replay and screenshot')
    parser.add_argument('--playback-speed', type=float,
                        help='Compare a conditional EOF clock estimate at a known constant playback speed')
    parser.add_argument('--defer-gold-side', choices=('blue', 'orange'),
                        help='Separately test a delayed gold refresh during death intervals on this screen side')
    parser.add_argument('--explain-display', action='store_true',
                        help='Show recorded worth checkpoints, refresh inputs, team sums and clock differences')
    parser.add_argument('-o', '--output')
    args = parser.parse_args(argv)
    try:
        inputs = _inputs(args.replay, args.observation, args.screenshot, args.display_evidence)
        if args.output:
            validate_report_outputs(inputs, (Path(args.output),))
        diagnostics = {}
        if args.defer_gold_side is not None:
            diagnostics['defer_gold_side'] = args.defer_gold_side
        if args.explain_display:
            diagnostics['explain_display'] = True
        result = _compare(inputs, args.playback_speed, **diagnostics)
        payload = json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False) + '\n'
        if args.output:
            write_report_output(inputs, Path(args.output), payload)
        else:
            inputs.recheck()
            print(payload, end='')
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    checks = result['result_checks']
    receipt = checks['terminal_display']
    if receipt and receipt['status'] != 'matched':
        return 1
    if any(row['status'] not in ('matched', 'not_observed') for row in checks['team_kills'].values()):
        return 1
    return 0 if result['comparison_status'] == 'matched' else 1


if __name__ == '__main__':
    raise SystemExit(main())
