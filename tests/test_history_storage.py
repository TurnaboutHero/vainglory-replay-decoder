"""Schema isolation, migration and bounds, with synthetic endpoints only."""

import os
from pathlib import Path
import sqlite3
import tempfile
import unittest

from tests.test_history_data import fixture, labels
from vg.decoder_v2.history_data import collect_history
from vg.decoder_v2 import history_storage as store


class StorageTests(unittest.TestCase):
    def setUp(self):
        owner = tempfile.TemporaryDirectory()
        self.addCleanup(owner.cleanup)
        self.root = Path(owner.name)
        self.path = self.root / 'owner #1?.sqlite3' if os.name != 'nt' else self.root / 'owner #1.sqlite3'

    def v1(self, endpoint):
        with sqlite3.connect(self.path) as db:
            db.execute(f'PRAGMA application_id={store.APPLICATION_ID}')
            db.execute('PRAGMA user_version=1')
            for statement in store._V1:
                db.execute(statement)
            db.execute("INSERT INTO recordings VALUES (1,'scope','parsed',NULL,'v1',NULL,1,NULL,'{}',?)",
                       (store.encode(endpoint),))
        db.close()

    def test_v1_backfill_including_unknown_fields_and_unicode(self):
        replay, obs = fixture(self.root, label='Ａ  별')
        self.v1(collect_history([replay], labels(self.root, obs), self.root / 'screens',
                                private_names=True)[0]['games'][0])
        with self.assertRaisesRegex(ValueError, 'migration_required'), store.connect(self.path):
            pass
        with store.connect(self.path, write=True) as db:
            self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0], store.SCHEMA)
        with store.connect(self.path) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM participants WHERE normalized='a 별'").fetchone(), (2,))
            rows = {(s, i, k): (v, source, grade) for s, i, k, v, source, grade in db.execute(
                'SELECT subject,ordinal,field,value_json,source,grade FROM observations')}
            self.assertEqual(rows['game', 0, 'match_date'], (None, 'unavailable', 'missing'))
            self.assertEqual(rows['player', 1, 'assists'], ('0', 'resource_11', 'screen_checked'))
            self.assertEqual(rows['team', 1, 'kills'][1:], ('sum_of_checked_players', 'derived'))
            with self.assertRaises(sqlite3.OperationalError):
                db.execute('DELETE FROM participants')

    def test_v2_upgrade_preserves_local_slots_sightings_and_old_facts(self):
        from vg.decoder_v2.history_ingest import ingest
        replay, _ = fixture(self.root)
        ingest(self.path, [replay], private_names=True)
        tables = ('recordings', 'sections', 'timelines', 'participants', 'sightings', 'observations')

        def values(db):
            return [sorted(db.execute(f'SELECT * FROM {table}')) for table in tables]

        db = sqlite3.connect(self.path)
        expected = values(db)
        db.execute('DROP TABLE snapshot_checks')
        db.executemany("DELETE FROM observations WHERE subject='game' AND field=?",
                       [(k,) for k in store._NEW_FACTS])
        db.execute('PRAGMA user_version=2')
        db.commit()
        db.close()
        with self.assertRaisesRegex(ValueError, 'migration_required'), store.connect(self.path):
            pass
        with store.connect(self.path, write=True) as db:
            self.assertEqual(values(db), expected)
            store.check_snapshot(db, 1)
        with store.connect(self.path) as db:
            self.assertEqual(db.execute('PRAGMA user_version').fetchone(), (store.SCHEMA,))

    def test_failed_migration_rolls_back_ddl_and_version(self):
        self.v1({})
        with self.assertRaises((KeyError, ValueError)), store.connect(self.path, write=True):
            pass
        db = sqlite3.connect(self.path)
        self.addCleanup(db.close)
        self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0], 1)
        self.assertFalse(db.execute("SELECT 1 FROM sqlite_schema WHERE name='participants'").fetchall())

    def test_foreign_file_unexpected_schema_and_future_versions(self):
        self.path.write_bytes(b'owner data')
        with self.assertRaisesRegex(ValueError, 'wrong_database'), store.connect(self.path, write=True):
            pass
        self.assertEqual(self.path.read_bytes(), b'owner data')
        self.path.unlink()
        with store.connect(self.path, write=True) as db:
            db.execute('PRAGMA user_version=99')
        with self.assertRaisesRegex(ValueError, 'unsupported_schema'), store.connect(self.path, write=True):
            pass
        db = sqlite3.connect(self.path)
        db.execute(f'PRAGMA user_version={store.SCHEMA}')
        db.execute('CREATE TRIGGER sqliteXtrick AFTER INSERT ON sections BEGIN DELETE FROM sections; END')
        db.close()
        with self.assertRaisesRegex(ValueError, 'unrecognized_schema'), store.connect(self.path):
            pass

    def test_failed_creation_never_publishes_or_replaces(self):
        with self.assertRaises(RuntimeError), store.connect(self.path, write=True):
            raise RuntimeError()
        self.assertFalse(self.path.exists())
        with self.assertRaises(FileExistsError), store.connect(self.path, write=True):
            self.path.write_bytes(b'concurrent')
        self.assertEqual(self.path.read_bytes(), b'concurrent')

    def test_reject_links_and_orphan_sidecars(self):
        sidecar = Path(str(self.path) + '-journal')
        sidecar.write_bytes(b'other')
        with self.assertRaisesRegex(ValueError, 'orphan_database_sidecar'), store.connect(self.path, write=True):
            pass
        os.link(sidecar, self.path)
        with self.assertRaisesRegex(ValueError, 'unsafe_database_path'), store.connect(self.path, write=True):
            pass
        self.assertEqual(self.path.read_bytes(), b'other')

    def test_pack_is_bounded_and_verified(self):
        data = {'value': 'x' * 4096}
        sha, size, blob = store.pack(data)
        self.assertEqual(store.unpack(sha, size, blob), data)
        for args in [(sha, size - 1, blob), ('0' * 64, size, blob), (sha, size, blob + blob),
                     (sha, size, blob[:-1]), (sha, store.MAX_DOCUMENT + 1, blob)]:
            with self.assertRaises(ValueError):
                store.unpack(*args)
