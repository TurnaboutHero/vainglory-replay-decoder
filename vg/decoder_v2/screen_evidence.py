"""Local client evidence with separate visual, recording and comparison columns."""

from collections import Counter, defaultdict

from vg.analysis.final_screen_checks import comparison
from vg.core.display_values import playback_clock_estimate
from vg.core.native_query import AuditedFrames
from vg.core.native_roster import read_native_roster
from vg.core.native_stats import read_native_stats
from vg.core.stat_evidence import end_match_requests

from .comparison_inputs import _scan, _sources
from .comparison_stats import SIDES, Withheld
from .evidence_events import CounterIndex, frame_owners, review_events
from .timeline_checks import MAX_GAP_SECONDS, valid_number


_REVIEW = {'source', 'banner', 'display_seconds', 'team_kills', 'outer_icons',
           'playback', 'assumed_speed', 'events'}
_KINDS = ('kill', 'objective', 'ending')
_FINAL = ('banner', 'winner_side', 'end_cue', 'exact_end', 'server_result', 'ending')


def _require(condition):
    if not condition:
        raise Withheld('invalid_review')


def _header(obs):
    review = obs.get('review')
    if review is None:
        return dict(banner=None, display_seconds=None, team_kills=None, outer_icons=None,
                    playback='unknown', assumed_speed=None), []
    _require(isinstance(review, dict) and review.keys() <= _REVIEW and review.get('source') == 'manual_visual')
    screen = {k: review.get(k) for k in sorted(_REVIEW - {'source', 'events'})}
    screen['playback'] = review.get('playback', 'unknown')
    _require(screen['playback'] in ('unknown', 'full', 'seek'))
    events = review.get('events', [])
    _require(isinstance(events, list))
    for k in ('team_kills', 'outer_icons'):
        pair = screen[k]
        _require(pair is None or isinstance(pair, list) and len(pair) == 2 and
                 all(type(v) is int and v >= 0 for v in pair))
    if screen['team_kills'] is not None:
        _require(screen['team_kills'] == [sum(r['kills'] for r in obs['rows'] if r['side'] == side)
                                         for side in SIDES])
    seconds, speed = screen['display_seconds'], screen['assumed_speed']
    _require(seconds is None or type(seconds) is int and seconds >= 0)
    if obs['stage'] == 'mid':
        _require(screen['banner'] in (None, 'in_play') and speed is None and
                 (seconds is None or seconds == obs['at_game_time']))
    else:
        _require(screen['banner'] in (None, 'surrender', 'victory', 'defeat'))
        _require(speed is None or valid_number(speed) and speed > 0 and screen['playback'] != 'seek')
    return screen, events


def _teams(game, obs):
    by_key = {p['key']: p['team'] for p in game['players']}
    return {r['side']: by_key[r['player']] for r in obs['rows']}


def _clock(screen, candidate):
    observed = screen['display_seconds']
    value = None if not valid_number(candidate) else int(candidate)
    status = 'seek_excluded' if screen['playback'] == 'seek' else comparison(observed, value)
    return dict(seconds=value, status=status, delta=observed - value if status in ('matched', 'mismatch') else None)


def _terminal(doc, frames, screen, documented):
    # The shared final gate checked the count of all end records, not just
    # known layouts. The team and reason remain raw request evidence.
    requests = end_match_requests(frames)
    if len(requests) != 1 or requests[0].request_status != 'queued_request':
        raise Withheld('ambiguous_end')
    request, = requests
    team = request.winning_team_raw if request.winning_team_raw in (1, 2) else None
    boundary = doc['end_request']['boundary']
    tick, = (c['tick'] for c in doc['changes'] if c['kind'] == 'end_request')
    marker = dict(tick=tick, record_time=request.record_time, reason_code=request.end_reason,
                  team=team, projected_game_time=boundary['projected_game_seconds'],
                  following_same_time=boundary['following_same_time'], following_later_time=boundary['following_later_time'])
    speed = screen['assumed_speed']
    scenario = None
    if speed is not None:
        estimate = playback_clock_estimate(AuditedFrames(tuple(frames)).query, speed)
        scenario = _clock(screen, estimate and estimate['seconds'])
    return dict(request=marker, side_check=comparison(documented, team),
                display=_clock(screen, doc['clock']['ticks'][-1][2]), conditional=scenario)


def _status(events, kind):
    choices = {r['status'] for r in events if r['kind'] == kind}
    return next((s for s in ('observed', 'ambiguous') if s in choices), 'not_covered')


def _counter_observations(frames, profiles):
    """Read only for gapped reviews. Keep raw observations out of the public timeline."""
    audited = AuditedFrames(tuple(frames))
    roster = read_native_roster(audited)
    if not roster.valid or len(roster.players) != len(profiles):
        return
    # Profiles use recording roster order, never display names or sorted actor IDs.
    keys = {actor.entity_id: p['key'] for actor, p in zip(roster.players, profiles)
            if p['support']['counters'] == 'supported'}
    observed = []

    def checkpoint(section, time, actor, field, value):
        observed.append((section, time, actor, field, value))

    stats = read_native_stats(audited, keys, allow_partial=True, on_counter_observation=checkpoint)
    supported = {p.entity_id for p in stats.players}
    for section, time, actor, field, value in observed:
        if actor in supported:
            yield section, time, keys[actor], field, value


def _inspect(game, doc, frames, obs, images, conflicts):
    screen, labels = _header(obs)
    sides = _teams(game, obs)
    observations = _counter_observations(frames, doc['players'])
    index = CounterIndex(doc, game['at']['tick'], observations=observations)
    evidence = review_events(index, game, sides, labels, images, conflicts)
    for w in index.windows:
        entries = w['changes']
        if w['increments'] != len(entries):
            pattern = 'complex'
        elif len(entries) == 1:
            pattern = 'single'
        elif len(entries) == 2 and entries[0]['field'] != entries[1]['field']:
            pattern = 'same_tick'
        else:
            pattern = 'complex'
        w['pattern'] = pattern
    events = evidence['events']
    final = game['stage'] == 'final'
    banner = screen['banner']
    documented = game['winner']
    terminal = dict(request=None, side_check=None, display=None, conditional=None)
    if final:
        terminal = _terminal(doc, frames, screen, documented)
    status = {kind: _status(events, kind) for kind in _KINDS}
    uncertain = 'ambiguous' if final and banner else 'not_covered'
    cue = status['ending']
    if banner == 'surrender':
        cue = 'observed'
    elif cue == 'not_covered':
        cue = uncertain
    status.update(
        banner='observed' if final and banner else 'not_covered',
        display_clock='observed' if screen['display_seconds'] is not None else 'not_covered',
        winner_side='observed' if documented is not None else uncertain,
        end_cue=cue, exact_end='not_covered', server_result='not_covered')
    fresh = {t['team']: t['metrics']['kills'] for t in game['teams']}
    info = {k: game[k] for k in ('id', 'size', 'stage', 'clock', 'gaps', 'at', 'requested_game_time')}
    return dict(**info, recording=game['status'], status=status, team_by_side=sides,
                fresh_team_kills=[fresh[sides[s]] for s in SIDES],
                screen=screen, documented_team=documented, windows=index.windows,
                exact_end_seconds=None, server_result=None, **terminal, **evidence)


def _agreement(checks):
    counts = Counter(checks)
    matches = counts['matched']
    mismatches = counts['mismatch'] + counts['timing_mismatch']
    n = matches + mismatches
    return dict(eligible=sum(counts.values()), compared=n, matched=matches, mismatch=mismatches,
                timing_mismatch=counts['timing_mismatch'],
                excluded={k: v for k, v in counts.items() if k not in ('matched', 'mismatch', 'timing_mismatch')},
                agreement=matches / n if n else None)


def summarize(games):
    """Never divide by change windows, player rows, repeated screens or submissions."""
    finals = [g for g in games if g['stage'] == 'final']
    coverage = {}
    for field in (*_FINAL, 'kill', 'objective', 'display_clock'):
        eligible = finals if field in _FINAL else games
        counts = Counter(g['status'][field] for g in eligible)
        coverage[field] = dict(eligible=len(eligible), observed=counts['observed'],
                               ambiguous=counts['ambiguous'], not_covered=counts['not_covered'])
    labels = [e for g in games for e in g['events']]
    events = {}
    for kind in (*_KINDS, 'other'):
        counts = Counter(e['status'] for e in labels if e['kind'] == kind)
        events[kind] = dict(submitted=sum(counts.values()), observed=counts['observed'],
                            ambiguous=counts['ambiguous'], not_covered=counts['not_covered'],
                            predictions=0, precision=None, total_events=None)
    agreement = dict(
        queued_team=_agreement(g['side_check'] for g in finals),
        display=_agreement(g['display']['status'] for g in finals),
        scenario=_agreement((g['conditional'] or g['display'])['status'] for g in finals),
        supplied_speed_only=_agreement(g['conditional']['status'] for g in finals if g['conditional']),
        counter_bracket=_agreement(e['counter_check'] for e in labels
                                   if e['kind'] == 'kill' and e['status'] == 'observed'))
    patterns = Counter(w['pattern'] for g in games for w in g['windows'])
    return dict(coverage=coverage, event_labels=events, agreement=agreement,
                window_counts={k: patterns[k] for k in ('same_tick', 'single', 'complex')})


def _conflicts(manifest):
    reserved, items = set(), []
    headers = defaultdict(lambda: defaultdict(set))
    for scope, obs in manifest.items():
        image = obs.get('screen_sha256')
        if isinstance(image, str):
            reserved.add(image)
        review = obs.get('review')
        if not isinstance(review, dict):
            continue
        if isinstance(review.get('events'), list):
            items.extend((scope, e) for e in review['events'])
        if isinstance(image, str):
            for field in ('banner', 'display_seconds', 'team_kills', 'outer_icons'):
                if review.get(field) is not None:
                    headers[image][field].add(repr(review[field]))
    bad = {digest for digest, values in headers.items() if any(len(s) > 1 for s in values.values())}
    return bad, frame_owners(items, reserved)


def audit_screens(paths, observations, screens, *, pages=None):
    """Bind local manifests once. Discard every review not selected by the pairing gates."""
    if observations is None or screens is None:
        raise ValueError('paired_inputs_required')
    starts, guard, manifest, images = _sources(paths, observations, screens)
    contested, conflicts = _conflicts(manifest)
    inspected, previews = {}, {}

    def inspect(game, doc, frames, obs):
        if obs['screen_sha256'] in contested:
            raise Withheld('screen_conflict')
        inspected[game['id']] = _inspect(game, doc, frames, obs, images, conflicts)
        if pages is not None:
            from .evidence_export import detail_page

            previews[game['id']] = detail_page(doc, obs)

    def terminal_key(game):
        # Compare inputs to the checks, regardless of which one matches the screen.
        # Different record offsets can still yield the same display second.
        if game['stage'] != 'final':
            return None
        review = inspected[game['id']]
        request, screen = review['request'], review['screen']
        return (request['team'], request['reason_code'], review['display']['seconds'],
                screen['display_seconds'] is not None, screen['playback'] == 'seek',
                screen['assumed_speed'], (review['conditional'] or {}).get('seconds'))

    inputs, scopes, chosen = _scan(starts, manifest, images, inspect=inspect, screen_key=terminal_key)
    games = [inspected[c.game['id']] for c in chosen]
    status = Counter(r['status'] for r in inputs)
    counts = dict(total=len(inputs), included=len(games), partial=status['partial'],
                  duplicate=status['duplicate'], excluded=status['excluded'],
                  unselected_annotations=len(set(manifest) - set(scopes)),
                  duplicate_labels=sum(g['duplicates'] for g in games),
                  counter_windows=sum(len(g['windows']) for g in games))
    guard.recheck()
    if pages is not None:
        pages.update((g['id'], previews[g['id']]) for g in games)
    return dict(schema_version='decoder_v2.screen_evidence.v1', inputs=inputs, counts=counts,
                max_gap_seconds=MAX_GAP_SECONDS, games=games, server_result_certified=False,
                **summarize(games)), guard
