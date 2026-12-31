"""Atomic batch import of completed files or sealed local copies into the history store."""

import ast
from collections import Counter
from datetime import datetime, timezone
import hashlib
from importlib.machinery import SourceFileLoader
import json
import os
from pathlib import Path
import re
import sys
from types import CodeType, FunctionType

from vg.core import native_gold, native_stats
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
from .player_state import _read_player_state, _reader_bindings, _StateHistory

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


_SOURCES = 'reader_ast_sha256_v1'
_RULES_REPORT = 'vg.history-reader-rules.v1'


def _reader_digest(module, binding, entry, helper):
    """Hash only validated function definitions. Compile the module for comparison, never run it."""
    reader, bindings = binding
    loader = module.__loader__
    if type(loader) is not SourceFileLoader or reader is not getattr(module, entry):
        return None
    source = loader.get_source(module.__name__)
    if not source:
        return None
    tree = ast.parse(source)
    compiled = compile(tree, '<reader>', 'exec', dont_inherit=True)
    digest = hashlib.sha256(b'vg.native-reader-ast.v1\0')
    # Starting with Python 3.13, ast.dump omits empty lists by default.
    options = {'show_empty': True} if sys.version_info >= (3, 13) else {}
    for name, bound in zip((entry, helper), bindings, strict=True):
        func = getattr(module, name)
        if (bound is None or type(func) is not FunctionType or func.__globals__ is not vars(module)
                or bound[0] is not func or bound[1] is not func.__code__):
            return None
        code, = (c for c in compiled.co_consts if isinstance(c, CodeType) and c.co_name == name)
        node, = (n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name)
        if node.decorator_list or code != func.__code__:
            return None
        # Default values live on the function, outside the code object. False and 0 differ.
        args = node.args
        kw = {a.arg: v for a, v in zip(args.kwonlyargs, args.kw_defaults) if v is not None}
        for positional, named in (bound[2:], (func.__defaults__ or (), func.__kwdefaults__ or {})):
            if kw.keys() != named.keys():
                return None
            pairs = list(zip(args.defaults, positional, strict=True))
            pairs.extend((v, named[k]) for k, v in kw.items())
            for expr, value in pairs:
                if not isinstance(expr, ast.Constant) or type(expr.value) is not type(value) or expr.value != value:
                    return None
        # Signature annotations and docstrings need not survive in the executed code.
        node.returns = None
        for arg in ast.walk(node.args):
            if isinstance(arg, ast.arg):
                arg.annotation = None
        if ast.get_docstring(node, clean=False) is not None:
            del node.body[0]
        digest.update(ast.dump(node, **options).encode('utf-8') + b'\0')
    return digest.hexdigest()


def _reader_sources(readers):
    """The counter and gold rule pair is optional and all-or-nothing."""
    if not readers:
        return None
    try:
        counters, gold = readers
        stats_id = _reader_digest(native_stats, counters, 'read_native_stats', '_integer')
        gold_id = _reader_digest(native_gold, gold, 'read_native_gold', '_float32')
    except (AttributeError, ImportError, LookupError, OSError, SyntaxError, TypeError, ValueError,
            OverflowError, RecursionError):
        return None
    if stats_id and gold_id:
        return dict(kda_cs=stats_id, gold=gold_id)
    return None


def installed_rules():
    """A comparison reference only. This path never opens a database."""
    return dict(schema_version=_RULES_REPORT, scope='installed',
                reader_ast_sha256=_reader_sources(_reader_bindings()))


def stored_rules(db):
    """Use local history aliases and never substitute the installed code for a saved fingerprint."""
    from .history_catalog import index

    # The normal index checks snapshot seals and assigns M aliases in recording ID order.
    inputs = index(db)['inputs']
    descriptors = db.execute('SELECT descriptor FROM recordings ORDER BY id')
    rows = []
    for row, (raw,) in zip(inputs, descriptors, strict=True):
        fields = json.loads(raw).get(_SOURCES) if raw and row['status'] != 'excluded' else None
        if not (isinstance(fields, dict) and fields.keys() == {'kda_cs', 'gold'}
                and all(isinstance(s, str) and re.fullmatch('[0-9a-f]{64}', s) for s in fields.values())):
            fields = None
        state = 'withheld' if row['status'] == 'excluded' else 'recorded' if fields else 'unknown'
        rows.append(dict(id=row['id'], status=row['status'], provenance=state, reader_ast_sha256=fields))
    return dict(schema_version=_RULES_REPORT, scope='stored', recordings=rows)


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
    return _decoded_snapshot(doc, mode, review, state.players, private, history.native_readers)


def _decoded_snapshot(doc, mode, review, roster, private, readers):
    # No M alias is persisted. The export assigns one after resolving the collection.
    game = build_game(doc, None, mode, review)
    prefix = _reviewed_view(doc, game)
    endpoint = _game(game, prefix, roster, private)
    validate_game(endpoint, private)
    del endpoint['id']
    provenance = {key: review[key] for key in ('screen_sha256', 'match_reference_sha256')
                  if review and key in review}
    descriptor = dict(signature=_signature(doc, mode).hex(), evidence=provenance,
                      values={k: game[k] for k in ('mode', 'size', 'winner', 'version', 'stage',
                                                   'status', 'screen_checks')})
    timeline = pack(prefix)
    sources = _reader_sources(readers)
    if sources:
        descriptor[_SOURCES] = sources
    return descriptor, endpoint, timeline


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
