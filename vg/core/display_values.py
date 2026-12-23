from dataclasses import asdict
import json
import math
import re
import struct
import sys


MODEL = 'vg.client-display.windows_2026_10_11.v1'
CLIENT_SHA256 = 'd6717c157f1608c896255a4bc9290a819d428f1f6d9fb1605c65ebb8e6f620cc'


class DisplayEvidenceError(ValueError):
    pass


def parse_display_evidence(data: bytes) -> dict:
    """Load a supplied receipt without silently replacing duplicate fields."""
    def unique_fields(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise DisplayEvidenceError('duplicate field in display observation')
            result[key] = value
        return result

    def finite_number(token):
        value = float(token)
        if not math.isfinite(value):
            raise DisplayEvidenceError('non-finite number in display observation')
        return value

    try:
        receipt = json.loads(data.decode('utf-8'), object_pairs_hook=unique_fields,
                             parse_constant=finite_number, parse_float=finite_number)
    except DisplayEvidenceError:
        raise
    except (ValueError, RecursionError) as error:
        raise DisplayEvidenceError('invalid UTF-8 JSON display observation') from error
    if not isinstance(receipt, dict):
        raise DisplayEvidenceError('display observation must be a JSON object')
    return receipt


def f32(value):
    return struct.unpack('<f', struct.pack('<f', value))[0]


def gold_label(value):
    """Candidate for one formatter call, never an EOF cache reconstruction."""
    return format(f32(value * f32(.001)), '.1f') + 'k'


def _gold_bucket(worth: float) -> int:
    return int(f32(worth * f32(.01)))


class GoldRefreshTracker:
    """Estimate one label per actor from complete groups of equal record times.

    The VGR supplies ordered resource changes. Actual UI refresh times remain
    unknown. Keep just one pending value and one previous high per actor.
    """

    def __init__(self):
        self._pending: dict[int, tuple[float, float]] = {}
        self._high: dict[int, tuple[float, float]] = {}

    @classmethod
    def for_end(cls, requests):
        if len(requests) == 1 and requests[0].request_status == 'queued_request':
            return cls()
        return None

    def _advance(self, actor: int, update: tuple[float, float]) -> tuple[float, float]:
        previous = self._high.get(actor)
        if previous is None or _gold_bucket(update[1]) > _gold_bucket(previous[1]):
            return update
        return previous

    def record(self, actor: int, timestamp: float, worth: float) -> None:
        previous = self._pending.get(actor)
        if previous is not None and previous[0] != timestamp:
            self._high[actor] = self._advance(actor, previous)
        self._pending[actor] = timestamp, worth

    def retained_input(self, actor: int) -> tuple[float, float] | None:
        """Record time and worth behind this estimate, independent of any receipt."""
        pending = self._pending.get(actor)
        return None if pending is None else self._advance(actor, pending)

    def label(self, actor: int) -> str | None:
        retained = self.retained_input(actor)
        return None if retained is None else gold_label(retained[1])


def _number(value):
    return (not isinstance(value, bool) and isinstance(value, (int, float))
            and 0 <= value <= sys.float_info.max)


def _float_bits(value):
    if not isinstance(value, dict) or not _number(value.get('value')):
        raise DisplayEvidenceError('invalid display observation float')
    try:
        encoded = struct.pack('<f', value['value'])
    except (OverflowError, struct.error) as error:
        raise DisplayEvidenceError('display observation float32 overflow') from error
    bits = struct.unpack('<I', encoded)[0]
    if struct.unpack('<f', encoded)[0] != value['value']:
        raise DisplayEvidenceError('display observation value is not exact float32')
    if type(value.get('bits')) is not int or value['bits'] != bits:
        raise DisplayEvidenceError('display observation float bits disagree')
    return value['value']


def _hash(value):
    return isinstance(value, str) and re.fullmatch('[0-9a-f]{64}', value) is not None


def validate_terminal_display(receipt, replay_scope, query, net_worth_by_actor, scope):
    """Validate a receipt against the complete EOF actor set and resource 7 values.

    Missing resources must be represented by None, never dropped from the roster.
    """
    if not isinstance(receipt, dict) or receipt.get('schema_version') != 'vg.terminal-display-observation.v1':
        raise DisplayEvidenceError('unsupported display observation schema')
    if scope != 'recorded_end' or query.cutoff is not None or not query.valid or not net_worth_by_actor:
        raise DisplayEvidenceError('terminal display observations require supported recorded-end state')
    if receipt.get('client_sha256') != CLIENT_SHA256:
        raise DisplayEvidenceError('display observation client is outside the documented model')
    if not all(_hash(receipt.get(k)) for k in ('probe_sha256', 'guard_manifest_sha256')):
        raise DisplayEvidenceError('display observation requires collector hashes')
    cases = receipt.get('cases')
    if not isinstance(cases, list) or not all(isinstance(c, dict) for c in cases):
        raise DisplayEvidenceError('invalid display observation cases')
    cases = [c for c in cases if c.get('replay_scope') == replay_scope]
    if len(cases) != 1:
        raise DisplayEvidenceError('display observation must match exactly one replay scope')
    case = cases[0]
    if (case.get('trace_complete') is not True
            or type(case.get('source_sections_rehashed')) is not int
            or case['source_sections_rehashed'] != len(query.frames)
            or not all(_hash(case.get(k)) for k in ('trace_sha256', 'screenshot_sha256'))):
        raise DisplayEvidenceError('display observation is incomplete')
    counts = case.get('event_counts', {})
    if not isinstance(counts, dict) or any(
            type(counts.get(k)) is not int or counts[k] != 1 for k in ('terminal', 'final')):
        raise DisplayEvidenceError('display observation requires one terminal and final callback')
    rows = case.get('gold')
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        raise DisplayEvidenceError('invalid display observation gold rows')
    ids = [r.get('actor_id') for r in rows]
    if (any(type(i) is not int for i in ids) or len(ids) != len(set(ids))
            or set(ids) != set(net_worth_by_actor)):
        raise DisplayEvidenceError('display observation actor set differs from recorded state')
    # Sequence numbers belong to one trace, including the clock callbacks.
    used_events = set()

    def event_sequence(row, *keys):
        events = [row.get(key) for key in keys]
        if any(type(n) is not int or n <= 0 for n in events):
            raise DisplayEvidenceError('invalid display observation event sequence')
        if used_events.intersection(events):
            raise DisplayEvidenceError('display observation reuses a trace event')
        used_events.update(events)
        return events

    by_actor = {r['actor_id']: r for r in rows}
    for actor, net_worth in net_worth_by_actor.items():
        row = by_actor[actor]
        if net_worth is None or _float_bits(row.get('native7')) != net_worth:
            raise DisplayEvidenceError('display observation raw gold differs from recorded state')
        value = _float_bits(row.get('format_input'))
        if row.get('label') != gold_label(value):
            raise DisplayEvidenceError('display observation label differs from formatter model')
        if any(row.get(k, True) is not True for k in ('screen_label_matches', 'retained_label_matches')):
            raise DisplayEvidenceError('display observation does not match the screen label')
        seqs = event_sequence(row, 'last_format_row_seq', 'format_seq', 'label_seq')
        if not seqs[0] < seqs[1] < seqs[2]:
            raise DisplayEvidenceError('display observation gold call order is invalid')
        previous = row.get('last_format_previous_cache')
        if type(previous) is not int or _gold_bucket(value) <= previous:
            raise DisplayEvidenceError('display observation did not advance the cache bucket')
    clock = case.get('clock')
    if (not isinstance(clock, dict) or 'decoder_eof_seconds' not in clock
            or isinstance(clock['decoder_eof_seconds'], bool)
            or clock['decoder_eof_seconds'] != query.audit.last_game_time):
        raise DisplayEvidenceError('display observation recorded clock differs')
    if _float_bits(clock.get('last_anchor')) != query.frames[-1].anchor_game_time:
        raise DisplayEvidenceError('display observation last anchor differs')
    terminal = _float_bits(clock.get('terminal_clock'))
    formatted = _float_bits(clock.get('time_format_input'))
    if terminal != formatted or clock['terminal_clock']['bits'] != clock['time_format_input']['bits']:
        raise DisplayEvidenceError('terminal clock differs from time formatter input')
    seqs = event_sequence(clock, 'terminal_seq', 'final_seq', 'time_format_seq')
    if not (seqs[0] < seqs[1] < seqs[2] or seqs[2] < seqs[0] < seqs[1]):
        raise DisplayEvidenceError('display observation time call order is invalid')
    seconds = int(formatted)
    if clock.get('screenshot_duration_display') != f'{seconds // 60}:{seconds % 60:02d}':
        raise DisplayEvidenceError('time display differs from formatter input')
    return case, by_actor


def playback_clock_estimate(query, playback_speed):
    """Estimate the display clock at the selected record using a supplied speed."""
    if playback_speed is None:
        return None
    if not _number(playback_speed) or playback_speed <= 0:
        raise DisplayEvidenceError('playback_speed must be finite and positive')
    if not query.valid or not query.audit.game_time_mapping_valid or query.applied_game_time is None:
        return None
    # Only the final included record and most recent included anchor matter.
    last_record = last_anchor = None
    for frame in reversed(query.frames):
        for record in reversed(frame.records):
            if not query.includes(frame, record):
                continue
            if last_record is None:
                last_record = record
            if record.opcode == 0x046f:
                last_anchor = frame
                break
        if last_anchor is not None:
            break
    if last_anchor is None:
        return None
    interval = last_record.timestamp - last_anchor.anchor_record_time
    seconds = last_anchor.anchor_game_time + interval * playback_speed
    if not math.isfinite(seconds):
        raise DisplayEvidenceError('playback clock estimate is outside the finite range')
    return {'status': 'estimated', 'seconds': seconds,
            'last_anchor_seconds': last_anchor.anchor_game_time, 'record_interval_seconds': interval,
            'playback_speed': playback_speed,
            'reason': 'Assumes constant speed and an open clock gate; actual frame deltas, '
                      'pauses, seeks and per-tick float32 rounding are unavailable.'}


def build_display_values(query, players, replay_scope, scope, *, runtime_evidence=None,
                         playback_speed=None, refresh: GoldRefreshTracker | None = None):
    estimate = playback_clock_estimate(query, playback_speed)
    case, observed = None, {}
    if runtime_evidence is not None:
        resources = {p.native_actor_id: p.net_worth if p.field_status['net_worth'].status == 'supported' else None
                     for p in players}
        if len(resources) != len(players):
            raise DisplayEvidenceError('display observation requires distinct recorded actors')
        case, observed = validate_terminal_display(runtime_evidence, replay_scope, query, resources, scope)
    provenance = {'model': MODEL, 'replay_scope': replay_scope, 'scope': scope,
                  'record_boundary': list(query.record_boundary) if query.record_boundary else None,
                  'accepted_for_definitive_analysis': False}
    supplied_source = None if case is None else {
        'trace_sha256': case['trace_sha256'], 'screenshot_sha256': case['screenshot_sha256'],
        'client_sha256': runtime_evidence['client_sha256'],
        'probe_sha256': runtime_evidence['probe_sha256'],
        'guard_manifest_sha256': runtime_evidence['guard_manifest_sha256'],
        'authentication': 'supplied_receipt_not_independently_authenticated'}
    gold = []
    for player in players:
        raw = player.net_worth
        supported = player.field_status['net_worth'].status == 'supported' and _number(raw)
        row = observed.get(player.native_actor_id)
        candidate_label = gold_label(raw) if supported else None
        refresh_label = refresh.label(player.native_actor_id) if supported and refresh is not None else None
        gold.append({'native_actor_id': player.native_actor_id,
            'raw': {'value': raw, 'source': asdict(player.field_status['net_worth'])},
            'observed': None if row is None else {
                'status': 'supplied_runtime_observation', 'label': row['label'],
                'formatter_input': {key: row['format_input'][key] for key in ('value', 'bits')},
                'matches_direct_raw_label': row['label'] == candidate_label,
                'format_seq': row['format_seq'],
                'label_seq': row['label_seq'], 'source': supplied_source},
            'reconstructed': None if row is None else {
                'status': 'reproduced_from_observed_formatter_input',
                'label': gold_label(row['format_input']['value']),
                'cache_bucket': _gold_bucket(row['format_input']['value']),
                'format_seq': row['format_seq'], 'source': supplied_source},
            'recorded_refresh_candidate': None if refresh_label is None else {
                'status': 'estimated', 'label': refresh_label,
                'reason': 'Assumes a UI update after each distinct record time and a refresh '
                          'only when the 100-gold bucket exceeds its previous high.'},
            'direct_raw_candidate': None if not supported else {
                'status': 'estimated', 'label': candidate_label,
                'reason': 'Formats current resource 7; does not reconstruct cached game text.'},
            'reason': 'Gold refresh occurs only on an increasing 100-gold cache bucket; '
                      'EOF resources do not identify the last UI refresh.', **provenance})
    raw_time = query.applied_game_time if query.valid and query.audit.game_time_mapping_valid else None
    clock = None if case is None else case['clock']
    time = {'raw': {'seconds': raw_time, 'source': 'native_anchor_plus_record_interval',
        'status': 'recorded' if raw_time is not None else 'unknown', 'reason': query.reason,
        'last_anchor_seconds': next((frame.anchor_game_time for frame in query.frames
            if query.record_boundary is not None and frame.number == query.record_boundary[0]), None)
            if query.valid else None},
        'observed': None if clock is None else {
            'status': 'supplied_runtime_observation', 'label': clock['screenshot_duration_display'],
            'seconds': clock['time_format_input']['value'], 'format_seq': clock['time_format_seq'],
            'display_minus_projected_whole_seconds': (
                int(clock['time_format_input']['value']) - int(raw_time) if raw_time is not None else None
            ),
            'terminal_seq': clock['terminal_seq'], 'source': supplied_source},
        'reconstructed': None if clock is None else {
            'status': 'reproduced_from_observed_formatter_input',
            'label': clock['screenshot_duration_display'], 'source': supplied_source,
            'format_seq': clock['time_format_seq']},
        'playback_clock_estimate': estimate,
        'reason': 'Anchor resets and playback-speed accumulation determine the UI clock; '
                  'recorded time and client display are not certified match duration.', **provenance}
    return {'schema_version': MODEL, 'gold': gold, 'time': time,
            'server_final_result_certified': False}
