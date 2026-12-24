"""Record-local growth curves and retrospective inventory comparisons.

The input is a trusted match_timeline result. Data never crosses a recording,
an unsupported field or a clock gap. All windows use recorded seconds.
"""

from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict

from .match_timeline import decode_timeline
from .timeline_checks import MAX_GAP_SECONDS, WINDOW_SECONDS, analysis_blocker, valid_number


_HOLD = 2
_FIELDS = ('net_worth', 'minion_kills', 'kills', 'deaths', 'assists')
_RATES = ('net_worth', 'minion_kills')


class _Axis:
    """Index the last tick reachable at each inclusive record-time cutoff."""

    def __init__(self, clock):
        ticks = clock['ticks']
        self.times = [t[1] for t in ticks]
        self.projections = [t[2] if clock['status'] == 'accepted' else None for t in ticks]
        self.last_at = {t: i for i, t in enumerate(self.times)}
        self.breaks = {i for i in range(1, len(ticks))
                       if self.times[i] - self.times[i - 1] > MAX_GAP_SECONDS}

    def instant(self, tick):
        return self.last_at[self.times[tick]]

    def before(self, tick):
        """Last reachable tick strictly before this entire record-time group."""
        return bisect_left(self.times, self.times[tick], 0, tick + 1) - 1

    def stamp(self, tick):
        return dict(tick=tick, record_time=self.times[tick], projected_game_time=self.projections[tick])

    def spans(self, updates, normalize, *, cumulative=False):
        """Yield sparse runs with inclusive bounds. Require a new value after each break."""
        points = []
        for tick in sorted(self.breaks | updates.keys()):
            value = normalize(updates.get(tick))
            if points and (value is None or tick in self.breaks or
                           (cumulative and value < points[-1][1])):
                yield points, self.before(tick)
                points = []
            if value is not None and (not points or points[-1][1] != value):
                points.append((tick, value))
        if points:
            yield points, len(self.times) - 1


def _peak(axis, points, last):
    """Largest positive gain, earliest end on ties. A plateau can win at the
    very first complete window. After that, only increases can improve it.
    """
    first = points[0][0]
    ready = bisect_left(axis.times, axis.times[first], first, last + 1,
                        key=lambda t: t - WINDOW_SECONDS)
    if ready > last:
        return False, None
    ready = axis.instant(ready)
    best = None
    left = 0
    for i, (tick, value) in enumerate(points):
        if tick < ready and i + 1 < len(points) and points[i + 1][0] <= ready:
            continue
        right = max(tick, ready)
        cutoff = axis.times[right] - WINDOW_SECONDS
        start = bisect_right(axis.times, cutoff, first, right) - 1
        while left + 1 < len(points) and points[left + 1][0] <= start:
            left += 1
        old = points[left][1]
        gain = value - old
        if gain > 0 and (best is None or gain > best['gain']):
            seconds = axis.times[right] - axis.times[start]
            best = dict(start={**axis.stamp(start), 'value': old}, end={**axis.stamp(right), 'value': value},
                        start_cutoff=cutoff, elapsed_seconds=seconds, gain=gain, per_minute=gain * 60 / seconds)
    return True, best


def _series(axis, updates, name):
    def normalize(v):
        if valid_number(v) and (name == 'net_worth' or type(v) is int):
            return v

    spans, peak, ready = [], None, False
    for points, last in axis.spans(updates, normalize, cumulative=True):
        spans.append(dict(first_tick=points[0][0], last_tick=last, last_record_time=axis.times[last],
                          points=[[i, axis.times[i], axis.projections[i], v] for i, v in points]))
        if name in _RATES:
            full, window = _peak(axis, points, last)
            ready |= full
            if window and (peak is None or window['gain'] > peak['gain']):
                peak = window
    result = dict(status='supported' if spans else 'unavailable', spans=spans)
    if name in _RATES:
        result.update(largest_gain=peak, window_ready=ready)
    return result


def _inventory(items):
    """A definition owns a multiset of per-instance quantities. Zero still occupies a slot."""
    if not isinstance(items, list):
        return None
    groups, names = defaultdict(list), {}
    for item in items:
        if not isinstance(item, dict):
            return None
        key, quantity, name = (item.get(k) for k in ('definition_id', 'quantity', 'name'))
        if (type(key) is not int or key <= 0 or type(quantity) is not int or quantity < 0
                or not isinstance(name, str) or not name or names.setdefault(key, name) != name):
            return None
        groups[key].append(quantity)
    return [dict(definition_id=k, name=names[k], quantities=sorted(groups[k])) for k in sorted(groups)]


def _difference(before, after):
    old = {item['definition_id']: item for item in before}
    new = {item['definition_id']: item for item in after}
    for key in sorted(old.keys() | new.keys()):
        a = old[key]['quantities'] if key in old else []
        b = new[key]['quantities'] if key in new else []
        if a != b:
            yield dict(definition_id=key, name=(new.get(key) or old[key])['name'], before=a, after=b)


def _builds(axis, updates):
    """Only compare states that survived the display filter in the same span.

    A later clock tick proves elapsed recording time, not another independent
    inventory sample. Preserve brief, interrupted and tail snapshots separately.
    """
    states = []
    for run, last in axis.spans(updates, _inventory):
        resumed = bool(states)
        previous = None
        for i, (tick, items) in enumerate(run):
            final = i + 1 == len(run)
            end = last if final else axis.before(run[i + 1][0])
            held = bisect_left(axis.times, _HOLD, tick, end + 1, key=lambda t: t - axis.times[tick])
            difference, held_by = [], None
            if held > end:
                kind = 'edge' if final else 'brief'
            else:
                held_by = axis.stamp(axis.instant(held))
                if previous is None:
                    kind = 'resumed' if resumed else 'baseline'
                else:
                    difference = list(_difference(previous, items))
                    kind = 'change' if difference else 'return'
                previous = items
            states.append(dict(start=axis.stamp(tick), through=axis.stamp(end), held_by=held_by,
                               kind=kind, items=items, difference=difference))
    return dict(status='supported' if states else 'unavailable', states=states)


def _validate(timeline):
    reason = analysis_blocker(timeline)
    if reason:
        return reason
    size = timeline['team_size']
    players = timeline['players']
    keys = {p['key'] for p in players}
    if (Counter(p['team'] for p in players) != {1: size, 2: size}
            or keys != {f'P{i + 1}' for i in range(2 * size)}):
        return 'unresolved_roster'
    last = -1
    for event in timeline['changes']:
        i = event['tick']
        if type(i) is not int or not last <= i < len(timeline['clock']['ticks']) or i < 0:
            return 'invalid_changes'
        if event.get('kind') != 'end_request' and event.get('player') not in keys:
            return 'invalid_changes'
        last = i
    return None


def _profiles(timeline, axis):
    # Collapse writes at one *record time* to its final reachable tick. The
    # underlying timeline still contains every intermediate section and write.
    updates = {p['key']: defaultdict(dict) for p in timeline['players']}
    for event in timeline['changes']:
        if event.get('kind') == 'end_request':
            continue
        tick = axis.instant(event['tick'])
        for name, value in event['values'].items():
            if name in _FIELDS or name == 'items':
                updates[event['player']][name][tick] = value
    for profile in timeline['players']:
        key = profile['key']
        support = profile['support']
        series = {}
        for name in _FIELDS:
            group = 'gold' if name == 'net_worth' else 'counters'
            rows = updates[key][name] if support.get(group) == 'supported' else {}
            series[name] = _series(axis, rows, name)
        inventory = updates[key]['items'] if support.get('items') == 'supported' else {}
        yield dict(key=key, team=profile['team'], hero=profile['hero'], series=series,
                   builds=_builds(axis, inventory))


def analyze_growth(timeline: dict) -> dict:
    """Compare only supported fields of one decoder_v2.match_timeline.v1."""
    clock = timeline['clock']
    reason = _validate(timeline)
    profiles, gaps = [], None
    if not reason:
        axis = _Axis(clock)
        gaps = len(axis.breaks)
        profiles = list(_profiles(timeline, axis))
        if not any(v['spans'] for p in profiles for v in p['series'].values()) and not any(
                p['builds']['states'] for p in profiles):
            profiles, reason = [], 'no_player_fields'
    partial = (timeline['support_status'] == 'partial' or gaps or
               any(not p['builds']['states'] or any(not s['spans'] for s in p['series'].values())
                   for p in profiles))
    return {
        'schema_version': 'decoder_v2.player_growth.v1',
        'scope': 'recorded_player_changes',
        'status': 'unavailable' if reason else 'partial' if partial else 'supported',
        'reason': reason,
        'source_status': timeline['support_status'],
        'team_size': timeline['team_size'],
        'clock': dict(axis='record_time', status=clock['status'], long_gaps=gaps,
                      projection_reversals=clock['projection_reversals']),
        'point_fields': ['tick', 'record_time', 'projected_game_time', 'value'],
        'rules': dict(window_seconds=WINDOW_SECONDS, max_gap_seconds=MAX_GAP_SECONDS,
                      build_hold_seconds=_HOLD, rate_unit='per_recorded_minute',
                      gold_source='net_worth_resource_7'),
        'players': profiles,
        'end_request_status': timeline['end_request']['status'],
        'winner': None,
        'duration_seconds': None,
    }


def decode_growth(replay_file) -> dict:
    """Audit one offline recording and summarize its player growth."""
    return analyze_growth(decode_timeline(replay_file))
