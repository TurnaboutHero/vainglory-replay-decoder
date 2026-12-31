"""Synthetic watcher checks. A roster is not an identifier for a match."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from tests.test_native_roster import anchor, packet, roster, spawn
from vg.core.stat_evidence import frame_scope


def frame(i, actor=1500, tag=b'A'):
    return (roster(entity=actor, time=i) + anchor(time=i, game=100+i)
            + spawn(entity=actor, time=i) + packet(0xffff, tag, time=i))


class WatcherMiddleTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.inbox = Path(work.name) / 'inbox'
        self.inbox.mkdir()
        self.target = Path(work.name) / 'saved'
        self.files = [self.inbox / f'a.{i}.vgr' for i in range(5)]
        self.original = [frame(i) for i in range(5)]
        self.reference = frame_scope(list(enumerate(self.original)))

    def scan(self, *scopes, code=0):
        args = [sys.executable, '-B', '-m', 'vg.core.vgr_watcher', str(self.target),
                '--temp', str(self.inbox), '--once']
        for scope in scopes:
            args.extend(['--expected-source-scope', scope])
        run = subprocess.run(args, capture_output=True, timeout=30)
        self.assertEqual(run.returncode, code, run.stdout)
        if code != 2:
            row, = json.loads(run.stdout)
            return row

    def put(self, indices):
        for i in indices:
            self.files[i].write_bytes(self.original[i])

    def test_middle_only_conflict_on_first_observation_and_append(self):
        self.put(range(5))
        self.files[2].write_bytes(frame(2, actor=1501))
        for _ in range(2):
            row = self.scan(code=1)
            self.assertEqual((row['status'], row['error_code'], row['retry_section'], row['path']),
                             ('pending', 'replay_overlap', 2, ''))
        self.assertFalse(list(self.target.rglob('snapshot.json')))
        for p in self.files[2:]:
            p.unlink()
        self.assertEqual(self.scan()['status'], 'success')
        self.put(range(2, 5))
        self.files[3].write_bytes(frame(3, actor=1501))
        self.assertEqual(self.scan(code=1)['retry_section'], 3)
        self.put([3])
        self.assertEqual(self.scan()['status'], 'success')
        self.assertEqual(self.scan()['status'], 'unchanged')

    def test_equal_rosters_need_independent_bytes_for_confirmation(self):
        self.put(range(5))
        self.files[2].write_bytes(frame(2, tag=b'B'))
        for _ in range(2):
            row = self.scan(self.reference, code=1)
            self.assertEqual((row['status'], row['error_code'], row['path']),
                             ('pending', 'replay_source_mismatch', ''))
            self.assertNotIn('retry_section', row)
        self.assertFalse(list(self.target.rglob('snapshot.json')))
        raw = self.scan()
        self.assertEqual(raw['source_check'], 'review_required')
        self.assertIn('independent', raw['source_notice'])
        self.assertEqual(self.scan()['source_check'], 'review_required')
        self.assertEqual(self.scan(self.reference, code=1)['path'], '')
        self.put([2])
        repaired = self.scan(self.reference)
        self.assertEqual((repaired['status'], repaired['source_check']), ('success', 'ordered_bytes_match'))
        self.assertEqual((Path(raw['path']) / self.files[2].name).read_bytes(), frame(2, tag=b'B'))
        self.assertEqual(self.scan(self.reference)['status'], 'unchanged')
        self.assertEqual(self.scan()['source_check'], 'review_required')

    def test_scope_gate_cannot_override_conflicting_rosters_or_unreadable_tail(self):
        self.put(range(5))
        self.scan('bad-placeholder', code=2)
        self.assertFalse(self.target.exists())
        for i, content, expected in [(2, frame(2, actor=1501), 'replay_overlap'),
                                     (4, frame(4)[:-1], 'replay_incomplete')]:
            self.put(range(5))
            self.files[i].write_bytes(content)
            pin = frame_scope([(j, p.read_bytes()) for j, p in enumerate(self.files)])
            self.assertEqual(self.scan(pin, code=1)['error_code'], expected)
        self.assertFalse(list(self.target.rglob('snapshot.json')))

    def test_exact_shorter_reference_does_not_replace_longer_checkpoint(self):
        self.put(range(5))
        self.scan()
        receipt, = (self.target / '.watcher').glob('*.json')
        before = receipt.read_bytes()
        for p in self.files[3:]:
            p.unlink()
        shorter = frame_scope(list(enumerate(self.original[:3])))
        row = self.scan(shorter, code=1)
        self.assertEqual((row['error_code'], row['retry_section']), ('replay_shorter', 3))
        self.assertEqual(before, receipt.read_bytes())
        self.assertEqual(len(list(self.target.rglob('snapshot.json'))), 1)
