"""Read-only hero cohorts over the exact, owner-local history projections."""

from collections import Counter
import json
import re

from vg.core.recorded_mode import nominal_layout

from .comparison_inputs import _unique
from .hero_stats import Entry, summarize_heroes
from .hero_windows import CHECKPOINTS, GAME_TARGETS, game_windows, sample_windows
from .history_catalog import _endpoint, _view, catalog, verify
from .history_contract import VERSION, validate_index
from .player_growth import _HOLD, analyze_growth
from .timeline_checks import MAX_GAP_SECONDS, WINDOW_SECONDS


def patch_evidence(path):
    """A reviewer may explicitly identify what a stored version label referred to.

    Only a reference to that exact, already paired screen is accepted. This
    checks binding and conflicts. The reviewer remains responsible for reading it.
    """
    obj = json.loads(path.read_text(encoding='utf-8-sig'), object_pairs_hook=_unique)
    if (obj.keys() != {'schema_version', 'patches'} or obj['schema_version'] != 'vg.history-patches.v1'
            or not isinstance(obj['patches'], list)):
        raise ValueError('invalid_patch_evidence')
    result = {}
    for row in obj['patches']:
        if (row.keys() != {'replay_scope', 'screen_sha256', 'source', 'patch'}
                or row['source'] != 'visible_patch_on_paired_screen'
                or not re.fullmatch('sha256:[a-f0-9]{64}', row['replay_scope'])
                or not re.fullmatch('[a-f0-9]{64}', row['screen_sha256'])
                or not re.fullmatch(r'[0-9]{1,4}(?:\.[0-9]{1,5}){1,3}', row['patch'])
                or row['replay_scope'] in result):
            raise ValueError('invalid_patch_evidence')
        result[row['replay_scope']] = row['screen_sha256'], row['patch']
    return result


def _labels(db, key, game, patches):
    labels = {k: json.loads(v) if v is not None else None for k, v in db.execute(
        "SELECT field,value_json FROM observations WHERE recording_id=? AND subject='game' "
        "AND field IN ('mode','labeled_version')", (key,))}
    mode, version = labels['mode'], labels['labeled_version']
    scope, descriptor = db.execute('SELECT scope,descriptor FROM recordings WHERE id=?', (key,)).fetchone()
    proof = patches.pop(scope, None)
    if proof is not None:
        screen = json.loads(descriptor)['evidence'].get('screen_sha256')
        if (game['stage'] not in ('mid', 'final') or not version or proof != (screen, version)
                or db.execute('SELECT screen FROM annotations WHERE scope=?', (scope,)).fetchone() != (screen,)):
            raise ValueError('invalid_patch_evidence')
    return mode, version, version if proof else None


def analyze(db, *, private_names=False, patches=None, on_match=None):
    """Resolve the entire store before stratifying. Local aliases are links only."""
    verify(db)  # Includes projection grades, local slots, sections and compressed timeline integrity.
    result = catalog(db, stable_ties=True)
    remaining = dict(patches or {})
    games, entries, windows, mapped = [], [], {}, {}
    for key, alias in result.selected.items():
        game = _endpoint(db, key, alias, private_names)
        doc = _view(db, key, game)
        games.append(game)
        mode, version, patch = _labels(db, key, game, remaining)
        if nominal_layout(mode)[0] != game['size']:
            raise ValueError('inconsistent_projection')
        growth = analyze_growth(doc)
        windows[alias] = sample_windows(doc, growth=growth)
        mapped[alias] = game_windows(doc, growth=growth)
        del growth
        entries.append(Entry(key, game, mode, version, patch, windows[alias], mapped[alias]))
        if on_match is not None:
            on_match(alias, doc)
        del doc
    if remaining:
        raise ValueError('invalid_patch_evidence')
    history = dict(schema_version=VERSION, name_mode='private' if private_names else 'aliases',
                   inputs=result.inputs, counts=result.counts, games=games)
    validate_index(history)
    reasons = Counter(r['reason'] for r in result.inputs if r['reason'])
    return dict(schema_version='decoder_v2.hero_observations.v1', history=history,
                eligible=len(entries), reasons=dict(sorted(reasons.items())),
                unit='selected_recording', unique_match_count=None, account_count=None,
                rules=dict(axis='record_time', targets=list(CHECKPOINTS), window_seconds=WINDOW_SECONDS,
                           max_gap_seconds=MAX_GAP_SECONDS, hold_seconds=_HOLD,
                           item_axis='projected_game_time', item_targets=list(GAME_TARGETS),
                           gold_source='resource_7', patch_source='reviewed_paired_screen_only',
                           team_unit='recording_team', row_unit='recording_roster_slot'),
                cohorts=summarize_heroes(entries), windows=windows, mapped=mapped)
