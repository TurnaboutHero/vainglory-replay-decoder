"""Diagnostics for one final screen, kept separate from counter acceptance."""

from dataclasses import asdict, dataclass
import math

from vg.core.display_values import gold_label, playback_clock_estimate
from vg.core.native_query import NativeQuery
from vg.core.stat_evidence import EndMatchObservation, end_record_count


def comparison(observed, candidate) -> str:
    if observed is None:
        return 'not_observed'
    if candidate is None:
        return 'unavailable'
    return 'matched' if observed == candidate else 'mismatch'


def _difference(observed: int | None, projected: int | None) -> int | None:
    return None if observed is None or projected is None else observed - projected


def duration_projection(display: str | None, eof_seconds: float | None) -> dict:
    observed = None
    if display is not None:
        minutes, seconds = map(int, display.split(':'))
        observed = minutes * 60 + seconds
    # A rendered label contains whole seconds. The underlying clock, if
    # available, is a projection and can vary from the clock at UI refresh.
    whole = None if eof_seconds is None else int(eof_seconds)
    return {'observed_seconds': observed, 'eof_seconds': eof_seconds,
            'observed_minus_eof_whole_seconds': _difference(observed, whole),
            'status': comparison(observed, whole)}


def playback_projection(query: NativeQuery, observed_seconds: int | None,
                        playback_speed: float | None) -> dict | None:
    """Compare a caller-specified EOF estimate independently of either display input."""
    if playback_speed is None:
        return None
    estimate = playback_clock_estimate(query, playback_speed)
    whole = None if estimate is None else int(estimate['seconds'])
    return {'scope': 'recorded_end', 'estimate': estimate,
            'observed_minus_estimated_whole_seconds': _difference(observed_seconds, whole),
            'status': comparison(observed_seconds, whole)}


def end_request_timeline(query: NativeQuery, requests: tuple[EndMatchObservation, ...],
                         observed_seconds: int | None) -> tuple[EndMatchObservation | None, dict]:
    """Locate a single queued action in an audited, uncut recording."""
    count = end_record_count(query)
    unsupported = count - len(requests)
    if unsupported:
        status = 'unsupported_layout'
    elif not count:
        status = 'missing'
    elif count > 1:
        status = 'multiple'
    else:
        status = requests[0].request_status
    timeline = {'status': status, 'record_count': count,
                'unsupported_layout_count': unsupported, 'boundary': None}
    if status != 'queued_request':
        return None, timeline

    request = requests[0]
    projected = None
    same = later = 0
    for frame in query.frames:
        if frame.number < request.frame_index:
            continue
        for record in frame.records:
            if frame.number == request.frame_index and record.offset <= request.record_offset:
                # A later anchor, even at the same timestamp, cannot supply
                # the clock in effect at the request.
                if record.opcode == 0x046f and query.audit.game_time_mapping_valid:
                    projected = frame.game_time(request.record_time)
                continue
            if record.timestamp == request.record_time:
                same += 1
            else:
                later += 1  # The recording audit excludes backward timestamps.
    whole = None if projected is None else int(projected)
    timeline['boundary'] = {
        'following_same_time': same, 'following_later_time': later,
        'record_seconds_to_eof': query.frames[-1].records[-1].timestamp - request.record_time,
        'projected_game_seconds': projected,
        'observed_minus_projected_whole_seconds': _difference(observed_seconds, whole),
        'projection_status': comparison(observed_seconds, whole),
    }
    return request, timeline


def winner_request(observed_side: str | None, mapping: dict, request: EndMatchObservation | None,
                   *, framed_teams: bool) -> dict:
    """Compare only an identified side with a single, unambiguous queued request."""
    observed_id = {'left': 1, 'right': 2}.get(mapping.get(observed_side)) if framed_teams else None
    queued_id = None
    if request is not None:
        team = request.winning_team_raw & 0xff
        if team in (1, 2):
            queued_id = team
    return {'observed_team_id': observed_id, 'queued_team_id': queued_id,
            'status': 'unavailable' if observed_side and not framed_teams else comparison(observed_id, queued_id)}


def gold_comparison(display: str | None, net_worth: float | None, terminal_row: dict | None,
                    refresh_label: str | None = None) -> dict:
    label = None if net_worth is None else gold_label(net_worth)
    return {'display': display, 'exact_value': None,
            'status': 'not_observed' if display is None else 'observation_only',
            'direct_eof': {'label': label, 'status': comparison(display, label)},
            'recorded_refresh': {'label': refresh_label, 'status': comparison(display, refresh_label)},
            'terminal_display': None if terminal_row is None else {
                'label': terminal_row['label'], 'status': comparison(display, terminal_row['label'])}}


@dataclass
class WorthCheckpoints:
    compared: int = 0
    mismatched: int = 0
    unusable: int = 0
    first_mismatch_record_time: float | None = None

    def record(self, timestamp: float, accumulated: float, repeated: float | None) -> None:
        if repeated is None:
            self.unusable += 1
            return
        self.compared += 1
        if repeated != accumulated:
            if not self.mismatched:
                self.first_mismatch_record_time = timestamp
            self.mismatched += 1

    def report(self) -> dict:
        if self.mismatched:
            status = 'conflict'
        elif self.unusable:
            status = 'incomplete'
        else:
            status = 'consistent' if self.compared else 'not_observed'
        return {'status': status, **asdict(self)}


def _clock_difference(formatter: float | None, projected: float | None) -> dict | None:
    if formatter is None or projected is None:
        return None
    delta = formatter - projected
    whole = int(formatter) - int(projected)
    return {'seconds': delta, 'whole_seconds': whole,
            'subsecond_boundary_crossed': abs(delta) < 1 and whole != 0}


def _recorded_sum(members, worth) -> float | None:
    values = [worth[p['entity_id_be']] for p in members] if worth is not None else []
    return math.fsum(values) if values and None not in values else None


def display_diagnostics(query, checks, players, worth, refresh, labels, checkpoints) -> dict:
    """Explain recorded inputs independently of the manually transcribed labels."""
    gold = []
    for index, player in enumerate(players):
        actor = player['entity_id_be']
        raw = worth[actor]
        retained = refresh.retained_input(actor) if refresh is not None and raw is not None else None
        gold.append({'player_index': index, 'eof_net_worth': raw,
                     'refresh_input': None if retained is None else {
                         'record_time': retained[0], 'net_worth': retained[1]},
                     'formatter_input': labels[actor]['format_input']['value'] if actor in labels else None,
                     'checkpoints': None if raw is None else checkpoints[actor].report()})
    sums = {side: _recorded_sum([p for p in players if p['screen_side'] == side],
                                worth if refresh is not None else None)
            for side in ('blue', 'orange')}
    frame = query.frames[-1]
    receipt = checks['terminal_display']
    formatter = receipt['duration']['formatter_seconds'] if receipt is not None else None
    estimate = (checks['playback_projection'] or {}).get('estimate')
    clock = {'mapping_valid': query.audit.game_time_mapping_valid,
             'last_anchor_game_seconds': frame.anchor_game_time,
             'record_interval_seconds': frame.records[-1].timestamp - frame.anchor_record_time,
             'formatter_minus_eof': _clock_difference(formatter, checks['duration_projection']['eof_seconds']),
             'formatter_minus_playback': _clock_difference(formatter, estimate['seconds'] if estimate else None)}
    return {'gold': gold, 'team_eof_net_worth': sums, 'clock': clock}


def team_checks(observation: dict, players: list[dict],
                worth: dict[int, float | None] | None = None) -> tuple[dict, dict]:
    kills, gold = {}, {}
    for side in ('blue', 'orange'):
        members = [p for p in players if p['screen_side'] == side]
        rows = [p['fields']['kills'] for p in members]
        recorded = (sum(row['native'] for row in rows)
                    if rows and all(row['native'] is not None for row in rows) else None)
        scoreboard = observation.get('team_kills', {}).get(side)
        kills[side] = {'scoreboard': scoreboard, 'recorded_player_sum': recorded,
                       'transcribed_player_sum': sum(row['observed'] for row in rows) if rows else None,
                       'status': comparison(scoreboard, recorded)}
        # A rounded player label is not an exact contribution to team gold.
        label = observation.get('team_gold_display', {}).get(side)
        total = _recorded_sum(members, worth)
        candidate = gold_label(total) if total is not None else None
        gold[side] = {'display': label, 'exact_value': None,
                      'recorded_sum': {'label': candidate, 'status': comparison(label, candidate)},
                      'status': 'not_observed' if label is None else 'observation_only'}
    return kills, gold


def terminal_checks(case: dict, evidence_hash: str, duration: str | None, players: list[dict]) -> dict:
    """Use only an already validated receipt for the same screen and recording."""
    clock = case['clock']
    label = clock['screenshot_duration_display']
    time_status = comparison(duration, label)
    statuses = [p['gold']['terminal_display']['status'] for p in players]
    statuses.append(time_status)
    missing = statuses.count('not_observed')
    matched = statuses.count('matched')
    total = len(statuses) - missing
    status = 'matched' if matched == total else 'mismatch'
    return {'status': status if total else 'not_observed',
            'matched_fields': matched, 'compared_fields': total,
            'not_observed_fields': missing,
            'evidence_sha256': evidence_hash, 'screenshot_sha256': case['screenshot_sha256'],
            'authentication': 'supplied_receipt_not_independently_authenticated',
            'duration': {'label': label, 'formatter_seconds': clock['time_format_input']['value'],
                         'status': time_status}}
