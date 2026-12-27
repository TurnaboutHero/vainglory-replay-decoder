"""Real decoder path over synthetic numbered series. No owner material."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tests.test_history_data import fixture, labels
from tests.test_native_inventory import packet
from vg.decoder_v2 import history_ingest as intake
from vg.decoder_v2.history_sources import SourceError, stage_file
from vg.decoder_v2.history_storage import connect


class IntakeTests(unittest.TestCase):
    def setUp(self):
        owner = tempfile.TemporaryDirectory()
        self.addCleanup(owner.cleanup)
        self.root = Path(owner.name)
        self.db = self.root / 'owner.db'

    def reviewed(self, paths, *observations, **opts):
        return intake.ingest(self.db, paths, observations=labels(self.root, *observations),
                             screens=self.root / 'screens', **opts)

    def test_malformed_batch_rolls_back_partial_is_explicit_and_retryable(self):
        a, _ = fixture(self.root)
        b = self.root / 'broken.0.vgr'
        b.write_bytes(b'broken')
        with self.assertRaises(intake.BatchError) as err:
            intake.ingest(self.db, [a, b])
        self.assertEqual(err.exception.failed, [dict(input=2, reason='replay_malformed')])
        self.assertFalse(self.db.exists())
        report = intake.ingest(self.db, [a, b], allow_partial=True)
        self.assertEqual((report['inserted'], report['failed']), (1, err.exception.failed))
        fixture(self.root, 'broken', size=5)
        report = intake.ingest(self.db, [a, b])
        self.assertEqual((report['inserted'], report['reused']), (1, 1))
        with connect(self.db) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM timelines').fetchone(), (2,))

    def test_system_error_never_publishes_a_half_projection(self):
        a, _ = fixture(self.root)
        b, _ = fixture(self.root, 'other', size=5)
        intake.ingest(self.db, [a])
        before = self.db.read_bytes()
        with patch.object(intake, 'project', side_effect=OSError), self.assertRaises(OSError):
            intake.ingest(self.db, [b], allow_partial=True)
        self.assertEqual(before, self.db.read_bytes())

    def test_changed_source_during_decode_aborts_even_partial_import(self):
        a, _ = fixture(self.root)
        decode = intake._decode

        def change(*args):
            result = decode(*args)
            a.write_bytes(a.read_bytes() + packet(189, 0xffff))
            return result

        with patch.object(intake, '_decode', change), self.assertRaisesRegex(SourceError, 'input_changed'):
            intake.ingest(self.db, [a], allow_partial=True)
        self.assertFalse(self.db.exists())

    def test_missing_screen_retry_upgrade_and_conflict_do_not_rewrite_first_seen(self):
        a, obs = fixture(self.root)
        img = self.root / 'screens' / 'local.png'
        body = img.read_bytes()
        img.unlink()
        self.reviewed([a], obs)
        with connect(self.db) as db:
            parsed = db.execute('SELECT parsed_at FROM recordings').fetchone()
            self.assertEqual(db.execute('SELECT reason FROM recordings').fetchone(), ('screen_missing',))
        self.assertEqual(intake.ingest(self.db, [a])['reused'], 1)
        img.write_bytes(body)
        self.assertEqual(self.reviewed([a], obs)['refreshed'], 1)
        self.assertEqual(self.reviewed([a], obs, private_names=True)['refreshed'], 1)
        with self.assertRaisesRegex(ValueError, 'review_conflict'):
            self.reviewed([a], dict(obs, stage='mismatch'))
        with connect(self.db) as db:
            self.assertEqual(parsed, db.execute('SELECT parsed_at FROM recordings').fetchone())
            self.assertEqual(db.execute("SELECT count(*) FROM participants WHERE display_name='별'").fetchone(),
                             (2,))
            endpoint = db.execute('SELECT endpoint FROM recordings').fetchone()[0]
            self.assertEqual(json.loads(endpoint)['stage'], 'final')

    def test_spool_content_dedupes_and_tampering_is_detected_on_retry(self):
        a, _ = fixture(self.root)
        spool = self.root / 'private'
        stage_file(spool, a)
        result = intake.ingest(self.db, [a], spool=spool)
        self.assertEqual((result['inserted'], result['new_sightings']), (1, 2))
        a.unlink()
        self.assertEqual(intake.ingest(self.db, spool=spool)['reused'], 1)
        next(spool.glob('*/part.0.vgr')).write_bytes(b'bad')
        with self.assertRaises(intake.BatchError):
            intake.ingest(self.db, spool=spool)

    def test_manifest_duplicate_scope_and_key_fail_closed(self):
        a, obs = fixture(self.root)
        with self.assertRaisesRegex(ValueError, 'repeated_scope'):
            self.reviewed([a], obs, obs)
        path = labels(self.root, obs)
        path.write_text('{"extra":0,"extra":1,' + json.dumps(json.loads(path.read_text()))[1:])
        with self.assertRaisesRegex(ValueError, 'duplicate_observation_key'):
            intake.ingest(self.db, [a], observations=path, screens=self.root / 'screens')
        self.assertFalse(self.db.exists())
