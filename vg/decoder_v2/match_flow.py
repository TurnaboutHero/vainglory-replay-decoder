"""Retrospective navigation over supported team totals from match_timeline.

Durations and window boundaries always use recorded seconds. A smaller
deficit, a lead or a change in the gap says nothing about the match result.
"""

from dataclasses import dataclass
import math

from .match_timeline import decode_timeline


_HOLD = 20
_WINDOW = 60
_MAX_GAP = 5
_LIMIT = 3
# Per-team margins, absolute one-minute change, smaller remaining deficit.
_THRESHOLDS = {
    'net_worth': (500, 2000, 1000),
    'kills': (1, 3, 2),
}


@dataclass(frozen=True, slots=True)
class _Point:
    tick: int
    time: float
    projected: float | None
    first: float
    second: float

    @property
    def gap(self):
        return self.first - self.second

    def snapshot(self):
        return dict(tick=self.tick, record_time=self.time, projected_game_time=self.projected,
                    values=[self.first, self.second], gap=self.gap)


def _valid_number(value):
    return type(value) in (int, float) and math.isfinite(value) and value >= 0


def _unavailable(timeline):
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
        if not _valid_number(time) or time < previous:
            return 'unsupported_clock'
        previous = time
    previous = -1
    for row in timeline['team_series']:
        index = row['tick']
        if type(index) is not int or not previous < index < len(ticks):
            return 'invalid_series'
        previous = index
    return None


def _observations(timeline, metric):
    """Expand sparse totals only at observed instants, keeping equal-time writes atomic."""
    ticks = timeline['clock']['ticks']
    mapped = timeline['clock']['status'] == 'accepted'
    series = iter(timeline['team_series'])
    row = next(series, None)
    pair = None
    for i, (_, time, projected) in enumerate(ticks):
        if row is not None and row['tick'] == i:
            pair = row.get(metric)
            row = next(series, None)
        # A record-time seek includes the last occurrence across adjacent sections.
        if i + 1 < len(ticks) and ticks[i + 1][1] == time:
            continue
        if (not pair or len(pair) != 2 or not all(_valid_number(v) for v in pair)
                or (metric == 'kills' and not all(type(v) is int for v in pair))):
            yield None
        else:
            yield _Point(i, time, projected if mapped else None, *pair)


def _leads(points, threshold):
    """A run needs actual supporting ticks at both ends of the hold interval."""
    previous = None
    start = confirmed = None
    for i, point in enumerate(points):
        side = 1 if point.gap >= threshold else 2 if point.gap <= -threshold else None
        if start is not None and side != team:
            if confirmed is not None:
                yield _lead(previous, team, start, confirmed, points[i - 1])
                previous = team
            start = confirmed = None
        if side is not None:
            if start is None:
                start, team = point, side
            if confirmed is None and point.time - start.time >= _HOLD:
                confirmed = point
    if confirmed is not None:
        yield _lead(previous, team, start, confirmed, points[-1])


def _lead(previous, team, start, confirmed, end):
    kind = 'first' if previous is None else 'repeat' if previous == team else 'switch'
    return dict(team=team, kind=kind, start=start.snapshot(), confirmed=confirmed.snapshot(),
                end=end.snapshot(), seconds=end.time - start.time)


@dataclass(frozen=True, slots=True)
class _Window:
    start: _Point
    end: _Point

    @property
    def change(self):
        return self.end.gap - self.start.gap

    def summary(self):
        return dict(team=1 if self.change > 0 else 2, change=abs(self.change),
                    start_cutoff=self.end.time - _WINDOW,
                    start=self.start.snapshot(), end=self.end.snapshot())


def _windows(points, swing, recovery):
    """One pass over end ticks. The start is the inclusive as-of state 60s earlier."""
    left = 0
    # A recovery may end in a tie. It cannot pass through a tie or a reversal.
    sign_start = 0
    for right, end in enumerate(points):
        cutoff = end.time - _WINDOW
        while left < right and points[left + 1].time <= cutoff:
            left += 1
        start = points[left]
        if start.time <= cutoff:
            window = _Window(start, end)
            if abs(window.change) >= swing:
                yield 'swings', window
            if (left >= sign_start and start.gap * end.gap >= 0
                    and abs(start.gap) - abs(end.gap) >= recovery):
                yield 'recoveries', window
        if right and points[right - 1].gap * end.gap <= 0:
            sign_start = right


def _rank(windows):
    """Greedy by magnitude, earliest ending first on ties. Shared endpoints are OK."""
    result = []
    for candidate in sorted(windows, key=lambda w: -abs(w.change)):
        if all(candidate.start.tick >= previous.end.tick or candidate.end.tick <= previous.start.tick
               for previous in result):
            result.append(candidate)
            if len(result) == _LIMIT:
                break
    return [window.summary() for window in result]


def _metric(timeline, name):
    margin, swing, recovery = _THRESHOLDS[name]
    spans, leads = [], []
    candidates = {'swings': [], 'recoveries': []}
    points = []
    missing = 0

    def finish():
        if points:
            spans.append(dict(first_tick=points[0].tick, last_tick=points[-1].tick))
            leads.extend(_leads(points, margin))
            for kind, window in _windows(points, swing, recovery):
                candidates[kind].append(window)
            points.clear()

    for point in _observations(timeline, name):
        if point is None:
            missing += 1
            finish()
        else:
            if points and point.time - points[-1].time > _MAX_GAP:
                finish()
            points.append(point)
    finish()
    return dict(status='supported' if spans else 'unavailable', missing_instants=missing,
                lead_margin=margin, swing_threshold=swing, recovery_threshold=recovery,
                spans=spans, leads=leads, **{k: _rank(v) for k, v in candidates.items()})


def analyze_flow(timeline: dict) -> dict:
    """Summarize a decoder_v2.match_timeline.v1 result without mutating it.

    Gaps are team 1 minus team 2. Projected times are annotations only. A
    missing metric or a recording gap resets every run and window for the
    affected series. No data from a scoreboard or another recording is used.
    """
    clock = timeline['clock']
    reason = _unavailable(timeline)
    metrics = {}
    gaps = None
    if reason is None:
        ticks = clock['ticks']
        gaps = sum(b[1] - a[1] > _MAX_GAP for a, b in zip(ticks, ticks[1:]))
        metrics = {key: _metric(timeline, key) for key in _THRESHOLDS}
        if not any(v['spans'] for v in metrics.values()):
            reason = 'no_comparable_totals'
    partial = timeline['support_status'] == 'partial' or any(not v['spans'] for v in metrics.values())
    return {
        'schema_version': 'decoder_v2.match_flow.v1',
        'scope': 'recorded_team_gaps',
        'status': 'unavailable' if reason else 'partial' if partial else 'supported',
        'reason': reason,
        'source_status': timeline['support_status'],
        'team_size': timeline['team_size'],
        'team_order': [1, 2],
        'end_request_status': timeline['end_request']['status'],
        'clock': {'axis': 'record_time', 'status': clock['status'], 'long_gaps': gaps,
                  'projection_reversals': clock['projection_reversals']},
        'rules': {'hold_seconds': _HOLD, 'window_seconds': _WINDOW,
                  'max_gap_seconds': _MAX_GAP, 'max_windows_per_category': _LIMIT},
        'metrics': metrics,
        'winner': None,
        'duration_seconds': None,
    }


def decode_flow(replay_file) -> dict:
    """Audit one recording through the timeline reader and summarize its team gaps."""
    return analyze_flow(decode_timeline(replay_file))
