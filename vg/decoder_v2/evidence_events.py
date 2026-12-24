"""Cross-check *manual* visual labels against a bounded local timeline.

Counters provide places to look, never an event stream. Neither a successful
cross-check nor a byte digest authenticates the supplied visual observation.
"""

from collections import defaultdict
import json
import re

from .timeline_checks import MAX_GAP_SECONDS


_KINDS = ('kill', 'objective', 'ending')
_ACTIONS = {
    3: {'kraken': 'captured', 'gold_miner': 'captured'},
    5: {'blackclaw': 'captured', 'ghostwing': 'defeated', 'armory': 'destroyed'},
}
_SHARED = {'turret': 'destroyed', 'vain_crystal': 'destroyed'}


def _integers(values, n):
    return isinstance(values, list) and len(values) == n and all(type(v) is int and v >= 0 for v in values)


class CounterIndex:
    """A review queue indexed by reachable record cutoffs, truncated at the screen."""

    def __init__(self, doc, through, *, observations=None):
        self.teams = {p['key']: p['team'] for p in doc['players']}
        self.ticks = doc['clock']['ticks'][:through + 1]
        self.mapped = doc['clock']['status'] == 'accepted'
        self.gaps = {i for i, t in enumerate(self.ticks) if i and
                     t[1] - self.ticks[i - 1][1] > MAX_GAP_SECONDS}
        self.split_times = {a[1] for a, b in zip(self.ticks, self.ticks[1:])
                            if a[1] == b[1] and a[2] != b[2]}
        self.windows = list(self._changes(doc['changes'], observations))

    def _changes(self, changes, observations):
        # All writes at one record second (including section ties) have the
        # same inclusive cutoff. Never use an initial value as an increment.
        last = {t[1]: i for i, t in enumerate(self.ticks)}
        current = {}
        reset = {last[self.ticks[i][1]] for i in self.gaps}
        # Public changes are sparse and may defer a baseline to a later roster
        # record. After a gap use direct field observations, bounded by the same
        # section prefix. A late roster is never evidence of a fresh count.
        first = min(self.gaps) if observations is not None and self.gaps else len(self.ticks)
        visible = {}
        pending = defaultdict(lambda: defaultdict(list))
        for change in changes:
            key = change.get('player')
            if key not in self.teams or change['tick'] >= len(self.ticks):
                continue
            tick = last[self.ticks[change['tick']][1]]
            for field in ('kills', 'deaths'):
                if field in change['values']:
                    visible.setdefault((key, field), tick)
                    if tick < first:
                        pending[tick][key, field].append(change['values'][field])
        if first < len(self.ticks):
            cutoffs = {(s, t): last[t] for s, t, _ in self.ticks[first:]}
            for section, time, key, field, value in observations:
                tick = cutoffs.get((section, time))
                if tick is not None and (key, field) in visible:
                    pending[tick][key, field].append(value)
        for i in sorted(reset | pending.keys()):
            if i in reset:
                current.clear()
            entries = []
            for (key, field), values in pending[i].items():
                old = current.get((key, field))
                new = values[-1]
                if not _integers(values, len(values)):
                    current.pop((key, field), None)
                    continue
                current[key, field] = new
                if old is None or i <= visible[key, field]:
                    continue
                if i >= first:
                    # Collapse identical reads, preserving same-cutoff corrections.
                    values = [v for prev, v in zip([old] + values, values) if v != prev]
                if not values or (new == old and len(values) == 1):
                    continue
                status = ('multiple_writes' if len(values) > 1 else 'decrease' if new < old else
                          'jump' if new - old > 1 else 'unit')
                entries.append(dict(player=key, team=self.teams[key], field=field,
                                    before=old, after=new, status=status))
            if entries:
                _, t, p = self.ticks[i]
                yield dict(tick=i, record_time=t, projected_game_time=p if self.mapped and t not in self.split_times else None,
                           increments=sum(c['status'] == 'unit' for c in entries), changes=entries)

    def bracket(self, seconds):
        """Locate entire displayed seconds without seeking to a convenient offset."""
        if not self.mapped:
            return 'unmapped', []
        clock = [t[2] for t in self.ticks]
        lo, _, hi = seconds
        if lo < clock[0] or hi > clock[-1]:
            return 'out_of_range', []
        marks = []
        for s in seconds:
            inside = [i for i, p in enumerate(clock) if s <= p < s + 1]
            if not inside:
                return 'missing_second', []
            a, b = inside[0], inside[-1]
            if (any(p >= s for p in clock[:a]) or any(p < s + 1 for p in clock[b + 1:]) or
                    (a and self.ticks[a][1] == self.ticks[a - 1][1]) or
                    (b + 1 < len(clock) and self.ticks[b][1] == self.ticks[b + 1][1])):
                return 'ambiguous_clock', []
            marks.append(a)
        end = b
        start = marks[0]
        if any(t[1] in self.split_times for t in self.ticks[start:end + 1]):
            return 'ambiguous_clock', []
        for i in range(start + 1, end + 1):
            if i in self.gaps or clock[i] - clock[i - 1] > MAX_GAP_SECONDS:
                return 'gap', []
            if clock[i] < clock[i - 1]:
                return 'ambiguous_clock', []
        return 'bracketed', marks

    def check_pair(self, event):
        """Check both adjacent counters and the displayed second. No victim attribution."""
        lo, mid, hi = event['seconds']
        changes = [(int(r['projected_game_time']), c) for r in self.windows
                   if r['projected_game_time'] is not None and lo <= r['projected_game_time'] < hi + 1
                   for c in r['changes']]
        if any(s in (lo, hi) or c['status'] != 'unit' for s, c in changes) or len(changes) > 2:
            return 'ambiguous'
        if len(changes) < 2:
            return 'insufficient'
        visible = {(event['killer'], 'kills'), (event['victim'], 'deaths')}
        if {(c['player'], c['field']) for _, c in changes} != visible:
            return 'mismatch'
        for _, c in changes:
            i = int(c['field'] == 'deaths')
            if any(c[k] != event[k][i] for k in ('before', 'after')):
                return 'mismatch'
        return 'matched' if all(s == mid for s, _ in changes) else 'timing_mismatch'


def _identity(event):
    return json.dumps(event, allow_nan=False, sort_keys=True, separators=(',', ':'))


def frame_owners(items, reserved):
    """Reject reuse between games, different labels or a static score screen."""
    owners = defaultdict(set)
    for game, event in items:
        if not isinstance(event, dict) or not isinstance(event.get('frames'), list):
            continue
        identity = (game, _identity(event))
        for digest in event['frames']:
            if isinstance(digest, str):
                owners[digest].add(identity)
    return set(reserved) | {d for d, keys in owners.items() if len(keys) > 1}


def _invalid(kind, reason):
    return dict(kind=kind, status='ambiguous', reason=reason, prediction=None)


def _labels(e, index, game, sides):
    """Return only closed vocabularies, verified roster aliases and numeric counters."""
    if e['kind'] == 'kill':
        k, v = e.get('killer'), e.get('victim')
        if (not isinstance(k, str) or not isinstance(v, str) or k not in index.teams or
                v not in index.teams or index.teams[k] == index.teams[v] or
                e.get('killer_side') not in ('blue', 'orange') or e.get('victim_side') not in ('blue', 'orange') or
                sides[e['killer_side']] != index.teams[k] or sides[e['victim_side']] != index.teams[v]):
            return 'roster_conflict'
        if (e.get('cue') != 'kill_feed' or not _integers(e.get('before'), 2) or
                not _integers(e.get('after'), 2) or e['after'] != [n + 1 for n in e['before']]):
            return 'missing_feed_or_counters'
        return dict(killer=k, victim=v, killer_team=index.teams[k], victim_team=index.teams[v],
                    before=e['before'], after=e['after'])
    if e['kind'] == 'objective':
        target = e.get('target')
        size = game['size']
        mode = game['mode'] or ''
        if (not mode.startswith({3: 'GameMode_HF_', 5: 'GameMode_5v5_'}[size]) or
                not isinstance(target, str) or target not in (_SHARED | _ACTIONS[size]) or
                e.get('transition') != (_SHARED | _ACTIONS[size])[target]):
            return 'mode_or_transition'
        side = e.get('credited_side')
        if e.get('cue') != 'objective_label' or side not in (None, 'blue', 'orange'):
            return 'missing_objective_cue'
        return dict(target=target, transition=e['transition'], credited_team=sides.get(side))
    if game['stage'] != 'final' or e.get('cue') not in ('crystal_shards', 'surrender_message'):
        return 'missing_end_cue'
    return dict(cue=e['cue'])


def _review(index, game, sides, event, images, conflicts):
    if not isinstance(event, dict) or event.get('kind') not in _KINDS:
        return _invalid('other', 'invalid_kind')
    kind = event['kind']
    if event.get('status') in ('ambiguous', 'not_covered'):
        return dict(kind=kind, status=event['status'], reason='manual_status', prediction=None)
    if event.get('status') != 'observed' or event.get('continuous') is not True:
        return _invalid(kind, 'discontinuous')
    if type(event.get('team_size')) is not int or event['team_size'] != game['size']:
        return _invalid(kind, 'layout_conflict')
    if event.get('both_rosters_checked') is not True or event.get('clock_basis') != 'screen_seconds':
        return _invalid(kind, 'unbound_clip')
    frames, seconds = event.get('frames'), event.get('seconds')
    if (not isinstance(frames, list) or len(frames) != 3 or
            not all(isinstance(v, str) and re.fullmatch('[a-f0-9]{64}', v) and v in images for v in frames)):
        return _invalid(kind, 'missing_frames')
    if len(set(frames)) != 3 or conflicts.intersection(frames):
        return _invalid(kind, 'frame_conflict')
    if not _integers(seconds, 3) or not seconds[0] < seconds[1] < seconds[2]:
        return _invalid(kind, 'frame_order')
    values = _labels(event, index, game, sides)
    if isinstance(values, str):
        return _invalid(kind, values)
    alignment, ticks = index.bracket(seconds)
    if game['stage'] == 'mid' and alignment != 'bracketed':
        return _invalid(kind, 'outside_prefix')
    check = index.check_pair(event) if kind == 'kill' and ticks else 'unavailable'
    return dict(kind=kind, status='observed', seconds=seconds, alignment=alignment,
                ticks=ticks, counter_check=check, prediction=None, **values)


def review_events(index, game, sides, events, images, conflicts):
    """Keep unresolved and repeated submissions out of observed denominators."""
    unique = {_identity(e): e for e in events}
    rows = [_review(index, game, sides, e, images, conflicts) for e in unique.values()]
    # Distinct frame exports can depict the same death, objective or ending.
    # Do not select a convenient version of contested or indistinguishable cues.
    seen = defaultdict(list)
    for i, r in enumerate(rows):
        if r['status'] == 'observed':
            kind = r['kind']
            key = (kind,) if kind == 'ending' else (kind, r['seconds'][1], r.get('victim', r.get('target')))
            seen[key].append(i)
    for group in seen.values():
        if len(group) > 1:
            for i in group:
                rows[i] = _invalid(rows[i]['kind'], 'label_conflict')
    return dict(events=rows, duplicates=len(events) - len(unique))
