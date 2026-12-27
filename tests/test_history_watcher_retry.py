"""Recovery at the watcher/history boundary using synthetic replay sections."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from tests.test_growth_export import recording
from tests.test_history_data import labels
from tests.test_match_timeline import end
from tests.test_native_inventory import anchor, packet
from vg.core.stat_evidence import frame_scope
from vg.decoder_v2.history_catalog import index, search, summary, verify
from vg.decoder_v2.history_ingest import ingest
from vg.decoder_v2.history_storage import connect


class WatcherHistoryRetry(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.db = self.root / 'private.sqlite'
        self.first = recording()[0][:-len(end(189))]
        self.next = anchor(188, 188, b'*GameMode_HF_Ranked*') + packet(188, 0xffff, b'a')
        self.tail = anchor(189, 189, b'*GameMode_HF_Ranked*') + end(189)

    def write(self, name, *parts):
        for i, part in enumerate(parts):
            (self.root / f'{name}.{i}.vgr').write_bytes(part)
        return self.root / f'{name}.0.vgr'

    def test_watcher_restart_repairs_only_the_recorded_view(self):
        inbox, archive = self.root / 'inbox', self.root / 'backup'
        inbox.mkdir()
        start = inbox / 'private.0.vgr'
        start.write_bytes(self.first)

        def cli(module, *args, code=0):
            run = subprocess.run([sys.executable, '-B', '-m', module, *map(str, args)],
                                 capture_output=True, timeout=30)
            self.assertEqual(run.returncode, code, run.stderr)
            return json.loads(run.stdout or run.stderr)

        def history(action, *args, code=0):
            return cli('vg.decoder_v2.history_db', action, '--db', self.db, *args, code=code)

        def collect():
            row, = cli('vg.core.vgr_watcher', archive, '--temp', inbox, '--once')
            return history('ingest', row['path'])

        self.assertEqual(collect()['inserted'], 1)
        self.assertEqual(history('summary')['reasons'], {'missing_end': 1})
        self.assertEqual(history('search', 'P1')['hits'], [])
        (inbox / 'private.1.vgr').write_bytes(self.tail)
        self.assertEqual(collect()['inserted'], 1)
        target = self.root / 'report.json'
        target.write_bytes(b'keep this')
        error = history('export', '--format', 'json', '-o', target, code=2)
        self.assertEqual(error['error'], 'new_output_required')
        self.assertEqual(target.read_bytes(), b'keep this')
        again = collect()
        self.assertEqual((again['inserted'], again['reused'], again['new_sightings']), (0, 1, 0))
        self.assertEqual(history('verify')['counts']['included'], 1)
        output = self.root / 'next.json'
        history('export', '--format', 'json', '-o', output)
        data = json.loads(output.read_bytes())
        self.assertEqual(data['counts']['total'], 2)
        self.assertEqual(data['inputs'][0]['reason'], 'missing_end')
        game, = data['games']
        self.assertEqual((game['id'], game['stage']), ('M002', 'recorded'))
        self.assertTrue(all(game[k] is None for k in ('winner', 'server_result', 'duration_seconds')))
        self.assertTrue(all(p['display_name'] is None for p in game['players']))
        self.assertEqual([r['id'] for r in history('search', 'P1')['hits']], ['M002'])
        self.assertEqual(start.read_bytes(), self.first)
        self.assertEqual(len(list(archive.rglob('snapshot.json'))), 2)

    def test_prefix_chain_is_order_independent_and_never_contributes_fields(self):
        long = self.write('long', self.first, self.next, self.tail)
        middle = self.write('middle', self.first, self.next)
        short = self.write('short', self.first)
        ingest(self.db, [long])
        with connect(self.db) as db:
            expected = index(db)['games']
            coverage = summary(db)['coverage']
        ingest(self.db, [middle, short])
        with connect(self.db) as db:
            self.assertEqual(summary(db)['reasons'], {'missing_end': 2})
            self.assertEqual(index(db)['games'], expected)
            self.assertEqual(summary(db)['coverage'], coverage)
            self.assertEqual(verify(db)['counts']['included'], 1)

    def test_changed_interior_bytes_do_not_resolve_an_overlap(self):
        a = self.write('early', self.first, self.next[:-1] + b'b')
        b = self.write('later', self.first, self.next, self.tail)
        ingest(self.db, [a, b])
        with connect(self.db) as db:
            self.assertEqual(summary(db)['reasons'], {'missing_end': 1, 'unresolved_overlap': 1})
            self.assertFalse(index(db)['games'] or search(db, 'P1'))

    def test_reused_location_still_needs_review(self):
        ingest(self.db, [self.write('slot', self.first)])
        ingest(self.db, [self.write('slot', self.first, self.tail)])
        with connect(self.db) as db:
            self.assertEqual(summary(db)['reasons'], {'missing_end': 1, 'unresolved_overlap': 1})
            self.assertFalse(index(db)['games'])

    def test_corrupt_prefix_cannot_unlock_a_search_result(self):
        ingest(self.db, [self.write('first', self.first), self.write('next', self.first, self.tail)])
        with connect(self.db, write=True) as db:
            db.execute('UPDATE sections SET bytes=bytes+1 WHERE recording_id=1')
        with connect(self.db) as db, self.assertRaisesRegex(ValueError, 'snapshot_checksum'):
            search(db, 'P1')

    def test_annotated_missing_end_remains_a_review_conflict(self):
        a = self.write('early', self.first)
        b = self.write('later', self.first, self.tail)
        images = self.root / 'screens'
        images.mkdir()
        (images / 'example.png').write_bytes(b'synthetic')
        obs = dict(replay_scope=frame_scope([(0, self.first)]), stage='final',
                   screen_sha256=hashlib.sha256(b'synthetic').hexdigest())
        ingest(self.db, [a], observations=labels(self.root, obs), screens=images)
        ingest(self.db, [b])
        with connect(self.db) as db:
            self.assertEqual(summary(db)['reasons'], {'missing_end': 1, 'unresolved_overlap': 1})
            self.assertFalse(index(db)['games'])

    def test_two_candidate_tails_cannot_use_one_unfinished_prefix_to_disambiguate(self):
        a = self.write('early', self.first)
        b = self.write('later', self.first, self.tail)
        c = self.write('other', self.first, self.next, self.tail)
        ingest(self.db, [a, b, c])
        with connect(self.db) as db:
            self.assertEqual(summary(db)['reasons'], {'missing_end': 1, 'unresolved_overlap': 2})
            self.assertFalse(index(db)['games'])
