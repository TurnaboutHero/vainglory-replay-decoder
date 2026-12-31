"""Read-only comparison intake. Private keys stay inside this module."""

from collections import Counter, defaultdict
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re

from vg.core.recorded_mode import recorded_game_mode
from vg.core.replay_input import ReplayInputError, discover_replay_files, replay_sections
from vg.core.replay_output import ReportInputs
from vg.core.stat_evidence import frame_scope
from vg.core.vgr_records import VGRRecordError, iter_records

from .comparison_stats import SIDES, Withheld, build_game, summarize
from .match_timeline import decode_timeline
from .player_growth import _HOLD
from .timeline_checks import MAX_GAP_SECONDS, WINDOW_SECONDS


def _unique(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError('duplicate_observation_key')
    return data


def _observations(path):
    doc = json.loads(path.read_text(encoding='utf-8-sig'), object_pairs_hook=_unique)
    if (not isinstance(doc, dict) or doc.get('schema_version') != 'vg.comparison-observations.v1'
            or not isinstance(doc.get('observations'), list)):
        raise ValueError('invalid_manifest')
    by_scope = {}
    for obs in doc['observations']:
        key = obs.get('replay_scope') if isinstance(obs, dict) else None
        if not isinstance(key, str) or not re.fullmatch(r'sha256:[a-f0-9]{64}', key) or key in by_scope:
            raise ValueError('invalid_or_repeated_scope')
        by_scope[key] = obs
    return by_scope


def _conflicting_winner_screens(manifest):
    """Compare literal sides before a local team mapping can hide disagreement."""
    winners = defaultdict(set)
    for obs in (manifest or {}).values():
        image, side = obs.get('screen_sha256'), obs.get('winner_side')
        if (isinstance(image, str) and obs.get('stage') == 'final'
                and obs.get('winner_basis') == 'documented_screen_side' and side in SIDES):
            winners[image].add(side)
    return {image for image, sides in winners.items() if len(sides) > 1}


def _annotation(manifest, scope, screens):
    if manifest is None:
        return None
    if scope not in manifest:
        raise Withheld('not_reviewed')
    obs = manifest[scope]
    if obs.get('stage') == 'mismatch':
        raise Withheld('screen_mismatch')
    image = obs.get('screen_sha256')
    if not isinstance(image, str) or image not in screens:
        raise Withheld('screen_missing')
    match = obs.get('match_reference_sha256')
    if match is not None or obs.get('match_source') is not None:
        if (not isinstance(match, str) or not re.fullmatch('[0-9a-f]{64}', match)
                or obs.get('match_source') != 'documented_match'):
            raise Withheld('invalid_evidence')
    return obs


def _signature(doc, mode):
    """Conservative collision check, not a match identifier.

    Ignore file names, metadata offsets, section cuts, idle ticks and end
    padding. Preserve the full time-ordered player writes and local roster.
    """
    ticks = doc['clock']['ticks']
    actors = [(p['key'], p['team'], p['hero']) for p in doc['players']]
    writes = [(ticks[c['tick']][1], c['player'], c['values']) for c in doc['changes'] if 'player' in c]
    data = json.dumps((mode, actors, writes), allow_nan=False, sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(data.encode()).digest()


@dataclass
class _Candidate:
    audit: dict
    game: dict
    signature: bytes
    annotation: dict
    page: str | None
    disputed_screen: bool = False

    def keys(self):
        yield 'observations', self.signature
        for key in ('screen_sha256', 'match_reference_sha256'):
            if self.annotation.get(key):
                yield key, self.annotation[key]

    def priority(self):
        g = self.game
        return (g['stage'] == 'final', g['winner'] is not None, g['version'] is not None,
                g['status'] == 'included', sum((g['screen_checks'] or {}).values()))


def _components(candidates):
    """Coalesce transitive copies without borrowing fields across sources."""
    parent = list(range(len(candidates)))

    def root(i):
        while i != parent[i]:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    owners = {}
    for i, c in enumerate(candidates):
        for key in c.keys():
            parent[root(i)] = root(owners.setdefault(key, i))
    groups = defaultdict(list)
    for i, c in enumerate(candidates):
        groups[root(i)].append(c)
    return groups.values()


def _resolved(candidates, *, screen_key=None):
    for group in _components(candidates):
        disputed = any(c.disputed_screen for c in group)
        best = max(group, key=lambda c: c.priority())
        if not disputed and screen_key is not None and len(group) > 1:
            # Keep the existing priority. Never break a disputed image tie by input order.
            priority = best.priority()
            checks = defaultdict(set)
            for c in group:
                image = c.annotation.get('screen_sha256')
                if image and c.priority() == priority:
                    checks[image].add(screen_key(c.game))
            disputed = disputed or any(len(keys) > 1 for keys in checks.values())
        if disputed or any(len({c.game[k] for c in group if c.game[k] is not None}) > 1
                           for k in ('mode', 'size', 'winner', 'version')):
            for c in group:
                c.audit.update(status='excluded', reason='conflicting_observations')
            continue
        provenance = Counter(k for c in group for k in c.keys() if k[0] != 'observations')
        for c in group:
            if c is best:
                c.audit.update(status=c.game['status'], reason=None)
            else:
                reason = 'same_match' if any(provenance[k] > 1 for k in c.keys()) else 'same_observations'
                c.audit.update(status='duplicate', reason=reason, copy_of=best.game['id'])
        yield best


def _candidate(start, row, scopes, manifest, screen_hashes, linked, inspect=None):
    if not start.name.endswith('.0.vgr'):
        raise Withheld('missing_start')
    parts = replay_sections(start, require_contiguous=True)
    frames = [(i, p.read_bytes()) for i, p in parts]
    scope = frame_scope(frames)
    if scope in scopes:
        row.update(status='duplicate', reason='same_recording', copy_of=scopes[scope]['id'])
        return
    scopes[scope] = row
    doc = decode_timeline(start)
    if doc['support_status'] == 'mixed_segments':
        raise Withheld('mixed_segments')
    obs = _annotation(manifest, scope, screen_hashes)
    mode = recorded_game_mode(iter_records(frames[0][1]))
    game = build_game(doc, row['id'], mode, obs)
    if inspect is not None:
        inspect(game, doc, frames, obs)
    page = None
    if linked:
        from .timeline_view import render_timeline

        page = render_timeline(doc, include_growth=True, linked_player=True)
    return _Candidate(row, game, _signature(doc, mode), obs or {}, page)


def _sources(paths, observations, screens):
    starts = []
    for p in map(Path, paths):
        if p.is_dir():
            starts.extend(discover_replay_files(p, include_orphans=True))
        else:
            starts.append(p)
    if not starts:
        raise ValueError('no_replay_families')
    if (observations is None) != (screens is None):
        raise ValueError('supply_observations_and_screens_together')
    files = []
    images = []
    if observations is not None:
        if not Path(screens).is_dir():
            raise ValueError('missing_screen_directory')
        images = sorted(p for p in Path(screens).iterdir()
                        if p.is_file() and not p.is_symlink() and p.suffix.lower() in ('.png', '.jpg', '.jpeg'))
        files = [Path(observations), *images]
    sources = ReportInputs(files=files, replays=tuple(dict.fromkeys(starts)))
    manifest = None if observations is None else _observations(Path(observations))
    return starts, sources, manifest, {hashlib.sha256(p.read_bytes()).hexdigest() for p in images}


def _scan(starts, manifest, hashes, *, linked=False, inspect=None, screen_key=None):
    """Share pairing and duplicate rejection. Only chosen rows may be reported."""
    audit, candidates, scopes = [], [], {}
    disputed_screens = _conflicting_winner_screens(manifest)
    for i, start in enumerate(starts, 1):
        row = {'id': f'M{i:03d}', 'status': 'excluded'}
        audit.append(row)
        try:
            c = _candidate(start, row, scopes, manifest, hashes, linked, inspect)
        except ReplayInputError as exc:
            row['reason'] = exc.code
        except Withheld as exc:
            row['reason'] = str(exc)
        except VGRRecordError:
            row['reason'] = 'replay_malformed'
        else:
            if c:
                c.disputed_screen = c.annotation.get('screen_sha256') in disputed_screens
                candidates.append(c)
    chosen = sorted(_resolved(candidates, screen_key=screen_key), key=lambda c: int(c.game['id'][1:]))
    return audit, scopes, chosen


def collect(paths, observations=None, screens=None, *, linked=False):
    """Return a sanitized report, optional linked detail pages and input guard.

    With a manifest only paired rows enter the study. Without one, an audited
    end request permits a recording endpoint but no assertion of a final result.
    """
    starts, sources, manifest, hashes = _sources(paths, observations, screens)
    audit, scopes, chosen = _scan(starts, manifest, hashes, linked=linked)
    games = [c.game for c in chosen]
    pages = {c.game['id']: c.page for c in chosen if c.page is not None}
    sources.recheck()
    counts = Counter(r['status'] for r in audit)
    report = dict(schema_version='decoder_v2.comparison.v1', inputs=audit,
                  counts=dict(total=len(audit), included=len(games), partial=counts['partial'],
                              duplicate=counts['duplicate'], excluded=counts['excluded'],
                              unselected_annotations=len(set(manifest or {}) - set(scopes))),
                  rules=dict(unit='recording', clock='record_time', window_seconds=WINDOW_SECONDS,
                             max_gap_seconds=MAX_GAP_SECONDS, build_hold_seconds=_HOLD,
                             gold_source='net_worth_resource_7',
                             winner_source='documented_screen_side', hero_source='corroborated_roster',
                             labels='explicit_label', rate_unit='per_recorded_minute',
                             group_keys=['size', 'mode', 'stage', 'version']),
                  games=games, cohorts=summarize(games))
    return report, pages, sources
