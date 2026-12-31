"""Atomic batch import of completed files or sealed local copies into the history store."""

from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re

from vg.core.recorded_mode import recorded_game_mode
from vg.core.replay_input import ReplayInputError
from vg.core.replay_output import ReplayOutputError, ReportInputs
from vg.core.vgr_records import VGRRecordError, iter_records

from .comparison_inputs import _annotation, _observations, _signature
from .comparison_stats import SIDES, Withheld, build_game
from .history_data import _game, _reviewed_view
from .history_sources import SourceError, snapshot, starts
from .history_storage import check_snapshot, connect, encode, pack, project, seal, validate_game
from .match_timeline import _timeline_from_state
from .player_state import _read_player_state, _StateHistory

DECODER = 'decoder_v2.match_timeline.v1'


class BatchError(ValueError):
    def __init__(self, failed):
        super().__init__('batch_rolled_back')
        self.failed = failed


def _reviews(observations, screens):
    if observations is None and screens is None:
        return ReportInputs(), None, set()
    if observations is None or screens is None:
        raise ValueError('pair_observations_and_screens')
    labels, root = Path(observations), Path(screens)
    if labels.is_symlink() or not labels.is_file() or root.is_symlink() or not root.is_dir():
        raise ValueError('invalid_review_sources')
    files = [p for p in root.iterdir() if p.is_file() and not p.is_symlink()
             and p.suffix.lower() in ('.png', '.jpg', '.jpeg')]
    guard = ReportInputs(files=(labels, *files))
    return guard, _observations(labels), {f.digest for f in guard.identities[1:]}


def _remember_sides(db, manifest):
    # Include unselected labels. An opposite literal side can conflict before
    # a screen is mapped to a recording's local team numbers.
    for scope, obs in (manifest or {}).items():
        image, side = obs.get('screen_sha256'), obs.get('winner_side')
        if not isinstance(image, str) or not re.fullmatch('[a-f0-9]{64}', image):
            image = None
        if (not image or obs.get('stage') != 'final'
                or obs.get('winner_basis') != 'documented_screen_side' or side not in SIDES):
            side = None
        old = db.execute('SELECT screen,side FROM annotations WHERE scope=?', (scope,)).fetchone()
        if old is not None and any(a is not None and a != b for a, b in zip(old, (image, side))):
            raise ValueError('review_conflict')
        if old != (image, side):
            db.execute('INSERT INTO annotations VALUES (?,?,?) ON CONFLICT(scope) DO UPDATE '
                       'SET screen=excluded.screen,side=excluded.side', (scope, image, side))


def _decode(start, scope, manifest, images, private):
    history = _StateHistory()
    state = _read_player_state(start, history=history)
    if state.replay_scope != scope:
        raise SourceError('input_changed')
    doc = _timeline_from_state(state, history)
    if doc['schema_version'] != DECODER:
        raise ValueError('unsupported_decoder')
    if doc['support_status'] == 'mixed_segments':
        raise Withheld('mixed_segments')
    review = _annotation(manifest, scope, images)
    mode = recorded_game_mode(iter_records(history.frames[0][1]))
    # No M alias is persisted. The export assigns one after resolving the collection.
    game = build_game(doc, None, mode, review)
    prefix = _reviewed_view(doc, game)
    endpoint = _game(game, prefix, state.players, private)
    validate_game(endpoint, private)
    del endpoint['id']
    provenance = {key: review[key] for key in ('screen_sha256', 'match_reference_sha256')
                  if review and key in review}
    descriptor = dict(signature=_signature(doc, mode).hex(), evidence=provenance,
                      values={k: game[k] for k in ('mode', 'size', 'winner', 'version', 'stage',
                                                   'status', 'screen_checks')})
    return descriptor, endpoint, pack(prefix)


def _snapshot_id(db, start, info, manifest, images, private):
    old = db.execute('SELECT id,annotation,private_names,reason,decoder FROM recordings WHERE scope=?',
                     (info.scope,)).fetchone()
    review = (manifest or {}).get(info.scope)
    stamp = None
    if review is not None:
        stamp = hashlib.sha256(json.dumps(review, sort_keys=True, allow_nan=False).encode()).hexdigest()
    if old:
        key, previous, names, reason, decoder = old
        check_snapshot(db, key)
        if decoder != DECODER:
            raise ValueError('unsupported_decoder')
        if previous is not None and stamp not in (None, previous):
            raise ValueError('review_conflict')
        # Missing context must not undo an existing review or promote a
        # rejected capture to an apparently clean decoder-only observation.
        if stamp is None and (previous is not None or reason or manifest is not None):
            return key, 'reused'
        if stamp == previous and review and not reason and review.get('screen_sha256') not in images:
            raise SourceError('screen_missing')
        if stamp == previous and reason != 'screen_missing' and (names or not private or reason):
            return key, 'reused'
        private = private or bool(names)

    try:
        descriptor, endpoint, timeline = _decode(start, info.scope, manifest, images, private)
        reason = None
    except Withheld as exc:
        descriptor = endpoint = timeline = None
        reason = str(exc)
    except (ReplayInputError, ReplayOutputError) as exc:
        raise SourceError(exc.code) from exc
    except VGRRecordError as exc:
        raise SourceError('replay_malformed') from exc
    if old and old[3] == 'screen_missing' and reason == 'screen_missing':
        return key, 'reused'
    data = (stamp, int(private), reason, encode(descriptor) if descriptor else None,
            encode(endpoint) if endpoint else None)
    if old:
        db.execute('UPDATE recordings SET annotation=?,private_names=?,reason=?,descriptor=?,endpoint=? '
                   'WHERE id=?', (*data, key))
        for table in ('timelines', 'participants', 'observations'):
            db.execute(f'DELETE FROM {table} WHERE recording_id=?', (key,))
    else:
        now = datetime.now(timezone.utc).isoformat()
        key = db.execute('INSERT INTO recordings(scope,parsed_at,decoder,annotation,private_names,reason,'
                         'descriptor,endpoint) VALUES (?,?,?,?,?,?,?,?)', (info.scope, now, DECODER, *data)).lastrowid
        db.executemany('INSERT INTO sections VALUES (?,?,?,?)', ((key, *s) for s in info.sections))
    if endpoint:
        db.execute('INSERT INTO timelines VALUES (?,?,?,?)', (key, *timeline))
        project(db, key, endpoint, descriptor)
    seal(db, key)
    return key, 'refreshed' if old else 'inserted'


def _one(db, start, sealed, manifest, images, private):
    info = snapshot(start, sealed=sealed)
    key, action = _snapshot_id(db, start, info, manifest, images, private)
    locator = os.fsencode(os.path.normcase(start.resolve()))
    digest = hashlib.sha256(b'vg-local-source-v1\0' + locator).hexdigest()
    seen = db.execute('INSERT INTO sightings VALUES (?,?,?) ON CONFLICT DO NOTHING',
                      (key, digest, 'spool' if sealed else 'file')).rowcount
    return info, action, seen


def ingest(path, paths=(), *, spool=None, observations=None, screens=None, private_names=False,
           allow_partial=False, spool_scope=None):
    """Commit the batch or report ordinal failures. Explicit partial mode skips input faults only."""
    if spool_scope is not None and (paths or spool is None):
        raise SourceError('single_export_required')
    sources = starts(paths, spool)
    if spool_scope is not None:
        # A one-recording retry must never admit other copies from the queue.
        sources = [(p, sealed) for p, sealed in sources if sealed and 'sha256:' + p.parent.name == spool_scope]
        if len(sources) != 1:
            raise SourceError('invalid_seal')
    guard, manifest, images = _reviews(observations, screens)
    counts, failed, consumed = Counter(), [], []
    with connect(path, write=True) as db:
        _remember_sides(db, manifest)
        for i, (start, sealed) in enumerate(sources, 1):
            db.execute('SAVEPOINT family')
            try:
                info, action, seen = _one(db, start, sealed, manifest, images, private_names)
            except SourceError as exc:
                db.execute('ROLLBACK TO family')
                failed.append(dict(input=i, reason=str(exc)))
                if not allow_partial:
                    raise BatchError(failed) from exc
            else:
                counts[action] += 1
                counts['sightings'] += seen
                consumed.append((start, sealed, info))
            finally:
                db.execute('RELEASE family')
        if not consumed:
            raise BatchError(failed)
        # A changing export or a torn hand-off invalidates the transaction, even
        # with partial intake enabled. No persistent path is needed for retries.
        for start, sealed, info in consumed:
            if snapshot(start, sealed=sealed) != info:
                raise SourceError('input_changed')
        guard.recheck()
    return dict(sources=len(sources), inserted=counts['inserted'], refreshed=counts['refreshed'],
                reused=counts['reused'], new_sightings=counts['sightings'], failed=failed)
