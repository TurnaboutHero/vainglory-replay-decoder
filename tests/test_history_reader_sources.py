"""Numeric history tests from the post-decode boundary. No raw replay is opened."""

from contextlib import closing, redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tests.test_history_rule_version import stored_record
from vg.core import native_gold, native_stats
from vg.decoder_v2 import history_catalog, history_db, history_ingest as ingest, history_storage as store
from vg.decoder_v2.player_state import _reader_bindings, _StateHistory


class HistoryReaderSources(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.legacy = Path(tmp.name) / 'legacy.db'
        self.fresh = Path(tmp.name) / 'fresh.db'
        stored_record(self.legacy)
        with store.connect(self.legacy) as db:
            self.doc = store.unpack(*db.execute('SELECT sha256,size,compressed FROM timelines').fetchone())
        self.info = SimpleNamespace(scope='s', sections=((0, 1, '0' * 64),))
        self.readers = _reader_bindings()

    def insert(self, db, readers):
        # Supply the approved numeric timeline and reader pair at the projection boundary.
        # Use real projection, validation, storage, deduplication and transaction code.
        def project(*args):
            return ingest._decoded_snapshot(self.doc, None, None, self.doc['players'], False, readers)

        with patch.object(ingest, '_decode', side_effect=project):
            return ingest._snapshot_id(db, None, self.info, None, set(), False)

    def rules(self, path):
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(history_db.main(['rules', '--db', str(path)]), 0)
        return json.loads(out.getvalue())['recordings'][0]

    def test_legacy_and_new_store_reuse_never_invents_or_replaces_a_digest(self):
        with store.connect(self.fresh, write=True) as db:
            self.assertEqual(self.insert(db, self.readers), (1, 'inserted'))
        expected = ingest.installed_rules()['reader_ast_sha256']
        self.assertIsNotNone(expected)
        self.assertNotEqual(expected['gold'], expected['kda_cs'])
        with patch.object(ingest, '_reader_sources', side_effect=AssertionError('read-time stamping')):
            for path, state, hashes in [(self.legacy, 'unknown', None), (self.fresh, 'recorded', expected)]:
                before = path.read_bytes()
                with store.connect(path) as db:
                    self.assertEqual(db.execute('PRAGMA user_version').fetchone(), (3,))
                    self.assertEqual(db.execute('SELECT decoder FROM recordings').fetchone(),
                                     ('decoder_v2.match_timeline.v1',))
                    with patch.object(ingest, '_decode', side_effect=AssertionError('unexpected decode')):
                        self.assertEqual(ingest._snapshot_id(db, None, self.info, None, set(), False), (1, 'reused'))
                    self.assertTrue(history_catalog.verify(db, source_scope='s')['verified'])
                    self.assertNotIn('reader_ast_sha256', history_catalog.export(db, 'json'))
                self.assertEqual(self.rules(path), dict(id='M001', status='included', provenance=state,
                                                        reader_ast_sha256=hashes))
                self.assertEqual(path.read_bytes(), before)

    def test_rules_inspects_one_source_only(self):
        out = io.StringIO()
        with patch.object(history_db, 'connect', side_effect=AssertionError('unexpected DB')), redirect_stdout(out):
            self.assertEqual(history_db.main(['rules', '--installed']), 0)
        self.assertEqual(json.loads(out.getvalue()), ingest.installed_rules())
        with self.assertRaises(SystemExit) as stopped, redirect_stderr(io.StringIO()):
            history_db.main(['rules', '--installed', '--db', str(self.fresh)])
        self.assertEqual(stopped.exception.code, 2)
        self.assertFalse(self.fresh.exists())

    def test_reading_earlier_schema_never_upgrades_it(self):
        for version, ddl in ((1, store._V1), (2, store._V1 + store._V2)):
            path = self.legacy.with_name(f'old-{version}.db')
            with closing(sqlite3.connect(path, isolation_level=None)) as db:
                db.execute(f'PRAGMA application_id={store.APPLICATION_ID}')
                for sql in ddl:
                    db.execute(sql)
                db.execute(f'PRAGMA user_version={version}')
            before = path.read_bytes()
            out, err = io.StringIO(), io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                self.assertEqual(history_db.main(['rules', '--db', str(path)]), 2)
            self.assertEqual(out.getvalue(), '')
            self.assertEqual(json.loads(err.getvalue()), {'error': 'migration_required'})
            self.assertEqual(before, path.read_bytes())

    def test_later_insertion_does_not_relabel_an_existing_recording(self):
        self.info = SimpleNamespace(scope='new', sections=((0, 1, '1' * 64),))
        with store.connect(self.legacy, write=True) as db:
            old = db.execute('SELECT * FROM recordings WHERE id=1').fetchone()
            self.assertEqual(self.insert(db, self.readers), (2, 'inserted'))
        with store.connect(self.legacy) as db:
            self.assertEqual(db.execute('SELECT * FROM recordings WHERE id=1').fetchone(), old)
            first, second = ingest.stored_rules(db)['recordings']
        self.assertEqual((first['id'], first['provenance'], first['reader_ast_sha256']), ('M001', 'unknown', None))
        self.assertEqual((second['id'], second['provenance']), ('M002', 'recorded'))
        self.assertEqual(second['reader_ast_sha256'], ingest.installed_rules()['reader_ast_sha256'])

    def test_partial_stays_partial(self):
        self.doc['support_status'] = 'partial'
        with store.connect(self.fresh, write=True) as db:
            self.insert(db, self.readers)
        row = self.rules(self.fresh)
        self.assertEqual((row['status'], row['provenance']), ('partial', 'recorded'))

    def test_withheld_has_no_descriptor_and_does_not_inspect_readers(self):
        self.doc['end_request']['status'] = 'missing'
        with store.connect(self.fresh, write=True) as db, patch.object(ingest, '_reader_sources') as capture:
            self.insert(db, self.readers)
            capture.assert_not_called()
            self.assertEqual(db.execute('SELECT reason,descriptor FROM recordings').fetchone(), ('missing_end', None))
        self.assertEqual(self.rules(self.fresh)['provenance'], 'withheld')

    def test_later_overlap_hides_stored_fingerprints_without_erasing_them(self):
        with store.connect(self.fresh, write=True) as db:
            self.insert(db, self.readers)
            self.info = SimpleNamespace(scope='other', sections=self.info.sections)
            self.insert(db, self.readers)
        with store.connect(self.fresh) as db:
            rows = ingest.stored_rules(db)['recordings']
            self.assertEqual([(r['status'], r['provenance'], r['reader_ast_sha256']) for r in rows],
                             [('excluded', 'withheld', None)] * 2)
            for raw, in db.execute('SELECT descriptor FROM recordings'):
                self.assertIn(ingest._SOURCES, json.loads(raw))

    def test_recovery_reuse_checks_the_row_without_restamping_it(self):
        # Exercise the DB leg only. No original, input file, spool copy or HTML is constructed.
        self.info = SimpleNamespace(scope='sha256:' + '0' * 64, sections=self.info.sections)
        base = self.fresh.parent
        source, spool, report = base / 'input' / 'unused', base / 'queue', base / 'unused.html'
        staged = spool / ('0' * 64) / 'unused'
        for path, readers, expected in ((base / 'untagged.db', (), 'unknown'),
                                        (self.fresh, self.readers, 'recorded')):
            with store.connect(path, write=True) as db:
                self.insert(db, readers)
                before = db.execute('SELECT * FROM recordings').fetchone()
            with (patch.object(history_db, 'starts', return_value=[(source, False)]),
                  patch.object(history_db, 'stage_recording', return_value=(self.info.scope, False)),
                  patch.object(ingest, 'starts', return_value=[(staged, True)]),
                  patch.object(ingest, 'snapshot', return_value=self.info),
                  patch.object(history_db, '_publish', return_value={}),
                  patch.object(ingest, '_decode', side_effect=AssertionError('unexpected decode')),
                  patch.object(ingest, '_reader_sources', side_effect=AssertionError('unexpected fingerprint'))):
                for seen in (1, 0):
                    out = io.StringIO()
                    with redirect_stdout(out):
                        result = history_db.main(['recover', str(source), '--reviewed-export', '--db', str(path),
                                                  '--spool', str(spool), '-o', str(report)])
                    self.assertEqual(result, 0)
                    data = json.loads(out.getvalue())
                    self.assertTrue(data['db_verified'])
                    self.assertEqual([data[k] for k in ('inserted', 'refreshed', 'reused', 'new_sightings')],
                                     [0, 0, 1, seen])
                    self.assertNotIn('reader_ast_sha256', out.getvalue())
                    self.assertEqual(self.rules(path)['provenance'], expected)
                    with store.connect(path) as db:
                        self.assertEqual(db.execute('SELECT * FROM recordings').fetchone(), before)

    def test_pack_failure_cannot_issue_a_fingerprint_or_publish_a_new_store(self):
        with (patch.object(ingest, 'pack', side_effect=ValueError('pack failed')),
              patch.object(ingest, '_reader_sources') as capture,
              self.assertRaisesRegex(ValueError, 'pack failed'),
              store.connect(self.fresh, write=True) as db):
            self.insert(db, self.readers)
        capture.assert_not_called()
        self.assertFalse(self.fresh.exists())

    def test_rollback_keeps_previous_rows_unchanged(self):
        before = self.legacy.read_bytes()
        self.info = SimpleNamespace(scope='new', sections=((0, 1, '1' * 64),))
        with self.assertRaisesRegex(ValueError, 'abort'), store.connect(self.legacy, write=True) as db:
            self.assertEqual(self.insert(db, self.readers), (2, 'inserted'))
            raise ValueError('abort')
        self.assertEqual(self.legacy.read_bytes(), before)
        self.assertEqual(self.rules(self.legacy)['provenance'], 'unknown')

    def test_missing_changed_or_unverifiable_code_stays_unknown(self):
        self.assertIsNone(ingest._reader_sources(_StateHistory().native_readers))
        self.assertIsNone(ingest._reader_sources(self.readers[::-1]))
        self.assertIsNone(ingest._reader_sources(((self.readers[0][0], object()), self.readers[1])))
        with patch.object(native_gold, '__loader__', None):
            self.assertIsNone(ingest._reader_sources(self.readers))
        with patch.object(native_stats, '_integer', None):
            missing_at_start = _reader_bindings()
        with patch.dict(native_stats._integer.__kwdefaults__, signed=True):
            altered_at_start = _reader_bindings()
        self.assertIsNone(ingest._reader_sources(missing_at_start))
        self.assertIsNone(ingest._reader_sources(altered_at_start))
        loader = native_gold.__loader__
        source = loader.get_source(native_gold.__name__)
        baseline = ingest._reader_sources(self.readers)
        with patch.object(loader, 'get_source', return_value=source + '\n# unrelated comment\n'):
            self.assertEqual(ingest._reader_sources(self.readers), baseline)
        annotation = source.replace('-> float:', '-> bytes:')
        self.assertNotEqual(source, annotation)
        with patch.object(loader, 'get_source', return_value=annotation):
            self.assertIn(ingest._reader_sources(self.readers), (None, baseline))
        with patch.dict(native_stats._integer.__kwdefaults__, signed=0):
            self.assertIsNone(ingest._reader_sources(self.readers))
        replacement = source.replace('query = select_native_query(frames, cutoff)', 'query = None')
        self.assertNotEqual(source, replacement)
        with patch.object(loader, 'get_source', return_value=replacement):
            self.assertIsNone(ingest._reader_sources(self.readers))
        with patch.dict(native_stats._integer.__kwdefaults__, signed=True):
            self.assertIsNone(ingest._reader_sources(self.readers))
        with patch.object(loader, 'get_source', side_effect=OSError('unavailable')):
            with store.connect(self.fresh, write=True) as db:
                self.insert(db, self.readers)
        self.assertEqual(self.rules(self.fresh)['provenance'], 'unknown')

    def test_unrecognized_metadata_is_not_a_rule_pair(self):
        with store.connect(self.fresh, write=True) as db:
            self.insert(db, ())
            descriptor = json.loads(db.execute('SELECT descriptor FROM recordings').fetchone()[0])
            for bad in ({'gold': '0' * 64}, {'gold': '1' * 64, 'kda_cs': 'x' * 64},
                        {'gold': '0' * 64, 'kda_cs': '1' * 64, 'other': 0}):
                descriptor[ingest._SOURCES] = bad
                db.execute('UPDATE recordings SET descriptor=?', (store.encode(descriptor),))
                store.seal(db, 1)
                row, = ingest.stored_rules(db)['recordings']
                self.assertEqual((row['provenance'], row['reader_ast_sha256']), ('unknown', None))

    def test_checksum_checked_before_disclosing_any_source_hash(self):
        with self.assertRaisesRegex(ValueError, 'snapshot_checksum'), store.connect(self.fresh, write=True) as db:
            self.insert(db, self.readers)
            db.execute("UPDATE recordings SET descriptor='{}'")
            ingest.stored_rules(db)
        self.assertFalse(self.fresh.exists())
