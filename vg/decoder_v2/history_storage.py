"""Versioned owner-local SQLite storage. No raw replay bytes or external identities."""

from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import stat
import tempfile
import unicodedata
import zlib

from .history_contract import VERSION, validate_index

APPLICATION_ID = 0x56474853  # VGHS
SCHEMA = 3
MAX_DOCUMENT = 128 * 1024 * 1024
_V1 = (
    """CREATE TABLE recordings(
        id INTEGER PRIMARY KEY,
        scope TEXT NOT NULL UNIQUE,
        parsed_at TEXT NOT NULL,
        match_date TEXT CHECK(match_date IS NULL),
        decoder TEXT NOT NULL,
        annotation TEXT,
        private_names INTEGER NOT NULL CHECK(private_names IN (0,1)),
        reason TEXT,
        descriptor TEXT,
        endpoint TEXT,
        CHECK((reason IS NULL) = (endpoint IS NOT NULL)),
        CHECK((descriptor IS NULL) = (endpoint IS NULL))
    ) STRICT""",
    """CREATE TABLE sections(
        recording_id INTEGER NOT NULL REFERENCES recordings(id),
        number INTEGER NOT NULL CHECK(number>=0),
        bytes INTEGER NOT NULL CHECK(bytes>0),
        sha256 TEXT NOT NULL CHECK(length(sha256)=64),
        PRIMARY KEY(recording_id,number)
    ) STRICT""",
    """CREATE TABLE timelines(
        recording_id INTEGER PRIMARY KEY REFERENCES recordings(id),
        sha256 TEXT NOT NULL,
        size INTEGER NOT NULL CHECK(size>0),
        compressed BLOB NOT NULL
    ) STRICT""",
    """CREATE TABLE annotations(
        scope TEXT PRIMARY KEY,
        screen TEXT, side TEXT CHECK(side IN ('blue','orange'))
    ) STRICT""",
)
# Derived from the v1 endpoints. A migration does not need the original files.
_V2 = (
    """CREATE TABLE participants(
        recording_id INTEGER NOT NULL REFERENCES recordings(id),
        roster_ordinal INTEGER NOT NULL CHECK(roster_ordinal>0),
        team INTEGER NOT NULL CHECK(team IN (1,2)),
        display_name TEXT,
        normalized TEXT NOT NULL,
        PRIMARY KEY(recording_id,roster_ordinal)
    ) STRICT""",
    """CREATE TABLE sightings(
        recording_id INTEGER NOT NULL REFERENCES recordings(id),
        locator_sha256 TEXT NOT NULL CHECK(length(locator_sha256)=64),
        source_kind TEXT NOT NULL CHECK(source_kind IN ('file','spool')),
        PRIMARY KEY(recording_id,locator_sha256)
    ) STRICT""",
    'CREATE INDEX by_locator ON sightings(locator_sha256,recording_id)',
    """CREATE TABLE observations(
        recording_id INTEGER NOT NULL REFERENCES recordings(id),
        subject TEXT NOT NULL CHECK(subject IN ('game','player','team')),
        ordinal INTEGER NOT NULL CHECK(ordinal>=0),
        field TEXT NOT NULL,
        tick INTEGER NOT NULL,
        value_json TEXT,
        source TEXT NOT NULL,
        grade TEXT NOT NULL CHECK(grade IN ('missing','recorded','derived','screen_checked','documented')),
        CHECK((grade='missing') = (value_json IS NULL)),
        PRIMARY KEY(recording_id,subject,ordinal,field)
    ) STRICT""",
    'CREATE INDEX by_field ON observations(field,grade,recording_id)',
)


_V3 = (
    """CREATE TABLE snapshot_checks(
        recording_id INTEGER PRIMARY KEY REFERENCES recordings(id),
        digest TEXT NOT NULL CHECK(length(digest)=64)
    ) STRICT""",
)
_NEW_FACTS = {'mode', 'labeled_version', 'tick', 'record_time', 'projected_game_time'}


def normalized(text):
    """Match history.js: NFKC, lowercase, collapse whitespace, literal substring."""
    return ' '.join(unicodedata.normalize('NFKC', text).lower().split())


def encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


def pack(document):
    raw = encode(document).encode()
    if len(raw) > MAX_DOCUMENT:
        raise ValueError('timeline_too_large')
    return hashlib.sha256(raw).hexdigest(), len(raw), zlib.compress(raw, 6)


def unpack(digest, size, compressed):
    if not 0 < size <= MAX_DOCUMENT:
        raise ValueError('invalid_timeline_size')
    reader = zlib.decompressobj()
    try:
        raw = reader.decompress(compressed, size + 1)
    except zlib.error as exc:
        raise ValueError('damaged_timeline') from exc
    if (len(raw) != size or not reader.eof or reader.unused_data or
            hashlib.sha256(raw).hexdigest() != digest):
        raise ValueError('damaged_timeline')
    return json.loads(raw)


def validate_game(game, names):
    # Validate a single materialized endpoint with the same closed transport
    # contract as history export, independently of the database's local ID.
    partial = int(game['status'] == 'partial')
    validate_index(dict(schema_version=VERSION, name_mode='private' if names else 'aliases',
                        inputs=[dict(id='M001', status=game['status'], reason=None)],
                        counts=dict(total=1, included=1, partial=partial, excluded=0, duplicate=0,
                                    unselected_annotations=0), games=[dict(game, id='M001')]))


def facts(game, descriptor):
    """One row per expected value, including unavailable values. Team totals are derived."""
    values = descriptor.get('values', {})
    yield 'game', 'mode', values.get('mode'), 'mode_anchor', 'recorded'
    yield 'game', 'labeled_version', values.get('version'), 'explicit_label', 'documented'
    for field in ('size', 'stage', 'clock', 'gaps', 'at', 'requested_game_time', 'screen_winner_team',
                  'screen_winner_basis', 'match_date', 'patch', 'winner', 'duration_seconds', 'server_result'):
        documented = field in ('screen_winner_team', 'screen_winner_basis', 'requested_game_time') or (
            field == 'stage' and game['stage'] != 'recorded')
        yield 'game', field, game[field], ('screen_label' if documented else 'timeline'), (
            'documented' if documented else 'derived' if field in ('gaps', 'clock', 'at') else 'recorded')
    for field, source, grade in (('tick', 'timeline_index', 'derived'),
                                 ('record_time', 'record_clock', 'recorded'),
                                 ('projected_game_time', 'clock_mapping', 'derived')):
        yield 'game', field, game['at'][field], source, grade
    sources = {'kills': 'attribute_41', 'deaths': 'attribute_42', 'assists': 'resource_11',
               'minion_kills': 'resource_14_scoreboard_cs', 'net_worth': 'resource_7', 'slots': 'visible_inventory'}
    for row in game['players'] + game['teams']:
        key = row.get('key')
        subject = key or f"T{row['team']}"
        for field, value in row['metrics'].items():
            grade = 'recorded' if key else 'derived'
            checked = field in row['screen_fields']
            if key and checked:
                grade = 'screen_checked'
            total = 'sum_of_checked_players' if checked else 'member_sum'
            yield subject, field, value, sources[field] if key else total, grade
        if key:
            for field in ('team', 'hero', 'display_name'):
                yield key, field, row[field], 'roster', 'recorded'
            yield key, 'items', row['items'], 'visible_inventory', 'recorded'
            yield key, 'item_state', row['item_state'], 'inventory_timing', 'derived'


def projection(recording_id, game, descriptor):
    # Export labels are presentation only. A roster slot is local to the exact
    # numbered series and never joins another recording, even with the same name.
    players = [(recording_id, i, p['team'], p['display_name'], normalized(p['display_name'] or ''))
               for i, p in enumerate(game['players'], 1)]
    slots = {p['key']: ('player', i) for i, p in enumerate(game['players'], 1)}
    slots.update(game=('game', 0), T1=('team', 1), T2=('team', 2))
    rows = [(recording_id, *slots[key], field, game['at']['tick'], None if value is None else encode(value),
             source if value is not None else 'unavailable', grade if value is not None else 'missing')
            for key, field, value, source, grade in facts(game, descriptor)]
    return players, rows


def project(db, recording_id, game, descriptor):
    players, rows = projection(recording_id, game, descriptor)
    db.executemany('INSERT INTO participants VALUES (?,?,?,?,?)', players)
    db.executemany('INSERT INTO observations VALUES (?,?,?,?,?,?,?,?)', rows)


def _checksum(db, key):
    """Detect accidental metadata changes without retaining source bytes."""
    snapshot = db.execute('SELECT * FROM recordings WHERE id=?', (key,)).fetchone()
    sections = db.execute('SELECT number,bytes,sha256 FROM sections WHERE recording_id=? ORDER BY number',
                          (key,)).fetchall()
    timeline = db.execute('SELECT sha256,size FROM timelines WHERE recording_id=?', (key,)).fetchone()
    return hashlib.sha256(encode([snapshot, sections, timeline]).encode()).hexdigest()


def seal(db, key):
    db.execute('INSERT INTO snapshot_checks VALUES (?,?) ON CONFLICT(recording_id) DO UPDATE '
               'SET digest=excluded.digest', (key, _checksum(db, key)))


def check_snapshot(db, key):
    row = db.execute('SELECT digest FROM snapshot_checks WHERE recording_id=?', (key,)).fetchone()
    if row != (_checksum(db, key),):
        raise ValueError('snapshot_checksum')


def _schema(db, expected):
    actual = {r[0] for r in db.execute(
        "SELECT sql FROM sqlite_schema WHERE sql IS NOT NULL AND name NOT GLOB 'sqlite_*'")}
    if actual != set(expected):
        raise ValueError('unrecognized_schema')


def _migrate(db, *, new, write):
    if new:
        db.execute(f'PRAGMA application_id={APPLICATION_ID}')
        for statement in _V1:
            db.execute(statement)
        db.execute('PRAGMA user_version=1')
    if db.execute('PRAGMA application_id').fetchone()[0] != APPLICATION_ID:
        raise ValueError('wrong_database')
    version = db.execute('PRAGMA user_version').fetchone()[0]
    if version not in range(1, SCHEMA + 1):
        raise ValueError('unsupported_schema')
    _schema(db, (_V1, _V1 + _V2, _V1 + _V2 + _V3)[version - 1])
    if version == SCHEMA:
        return
    if not write:
        raise ValueError('migration_required')
    if version == 1:
        for statement in _V2:
            db.execute(statement)
    for statement in _V3:
        db.execute(statement)
    for key, endpoint, private, descriptor in db.execute(
            'SELECT id,endpoint,private_names,descriptor FROM recordings'):
        if endpoint is not None:
            game = json.loads(endpoint)
            validate_game(game, private)
            if version == 1:
                project(db, key, game, json.loads(descriptor))
            else:
                # Preserve the v2 locations, roster and observations in place.
                # Only the newly separated clock and metadata facts are missing.
                _, rows = projection(key, game, json.loads(descriptor))
                db.executemany('INSERT INTO observations VALUES (?,?,?,?,?,?,?,?)',
                               (r for r in rows if r[1] == 'game' and r[3] in _NEW_FACTS))
        seal(db, key)
    db.execute(f'PRAGMA user_version={SCHEMA}')
    _schema(db, _V1 + _V2 + _V3)


def database_paths(path):
    path = Path(path).absolute()
    if path.suffix.lower() not in ('.sqlite3', '.sqlite', '.db'):
        raise ValueError('database_extension_required')
    files = [path, *(Path(str(path) + suffix) for suffix in ('-journal', '-wal', '-shm'))]
    for p in files:
        if p.is_symlink():
            raise ValueError('unsafe_database_path')
        if p.exists():
            info = p.stat()
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise ValueError('unsafe_database_path')
    if not path.exists() and any(p.exists() for p in files[1:]):
        raise ValueError('orphan_database_sidecar')
    if path.exists():
        # Reject unrelated files before opening them for writes or journal recovery.
        with path.open('rb') as f:
            header = f.read(72)
        if header[:16] != b'SQLite format 3\x00' or int.from_bytes(header[68:72], 'big') != APPLICATION_ID:
            raise ValueError('wrong_database')
    return files


@contextmanager
def connect(path, *, write=False):
    """One snapshot or an immediate transaction. Never adopt an arbitrary SQLite file."""
    target = database_paths(path)[0]
    new = write and not target.exists()
    temporary = None
    if new:
        fd, temp = tempfile.mkstemp(dir=target.parent, suffix='.sqlite')
        os.close(fd)
        temporary = Path(temp)
    try:
        uri = (temporary or target).as_uri() + ('?mode=rw' if write else '?mode=ro')
        db = sqlite3.connect(uri, uri=True, isolation_level=None)
        try:
            db.execute('PRAGMA foreign_keys=ON')
            db.execute('PRAGMA trusted_schema=OFF')
            if not write:
                db.execute('PRAGMA query_only=ON')
            db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
            _migrate(db, new=new, write=write)
            yield db
            db.commit()
        finally:
            db.close()  # also rolls back an interrupted migration/import
        if new:
            os.link(temporary, target)  # exclusive publication, never replace a concurrent store
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
