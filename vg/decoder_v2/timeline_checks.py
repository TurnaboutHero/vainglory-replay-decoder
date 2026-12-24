"""Shared record clock and coverage gates for analyses of a decoded timeline."""

import math


MAX_GAP_SECONDS = 5
WINDOW_SECONDS = 60


def valid_number(value):
    return type(value) in (int, float) and math.isfinite(value) and value >= 0


def analysis_blocker(timeline):
    if timeline['schema_version'] != 'decoder_v2.match_timeline.v1':
        return 'unsupported_timeline'
    if timeline['support_status'] not in ('supported', 'partial'):
        return 'unsupported_recording'
    coverage = timeline['coverage']
    if not coverage.get('starts_at_section_zero') or coverage.get('missing_section_ranges'):
        return 'missing_sections'
    if (timeline['team_status'] != 'supported' or timeline['team_size'] not in (3, 5)
            or timeline['team_order'] != [1, 2]):
        return 'unresolved_roster'
    clock = timeline['clock']
    ticks = clock['ticks']
    if not ticks or clock['status'] not in ('accepted', 'record_order_only'):
        return 'unsupported_clock'
    previous = -1
    for _, time, _ in ticks:
        if not valid_number(time) or time < previous:
            return 'unsupported_clock'
        previous = time
    previous = -1
    for row in timeline['team_series']:
        index = row['tick']
        if type(index) is not int or not previous < index < len(ticks):
            return 'invalid_series'
        previous = index
    return None
