"""Regression tests through the offline watcher entry point, including process restarts."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from vg.core.vgr_watcher import VGRWatcher


class WatcherRetryTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.inbox = Path(work.name) / 'inbox'
        self.inbox.mkdir()
        self.backup = Path(work.name) / 'backup'

    def scan(self, code=0):
        run = subprocess.run(
            [sys.executable, '-B', '-m', 'vg.core.vgr_watcher', str(self.backup),
             '--temp', str(self.inbox), '--once'],
            capture_output=True, text=True, timeout=30)
        rows = json.loads(run.stdout)
        self.assertEqual(run.returncode, code, rows)
        report = {Path(row['replay']).name: row for row in rows}
        self.assertEqual(len(report), len(rows))
        return report

    def test_orphans_are_visible_once_per_family_and_recover_independently(self):
        for name in ('a.part.10.vgr', 'a.part.2.vgr', 'b.1.vgr', '._index.1.vgr', 'memo.vgr'):
            (self.inbox / name).write_bytes(b'section')
        nested = self.inbox / 'nested.5.vgr'
        nested.mkdir()
        (nested / 'nested.1.vgr').write_bytes(b'nested')
        rows = self.scan(1)
        self.assertEqual(list(rows), ['a.part.2.vgr', 'b.1.vgr'])
        for row in rows.values():
            self.assertEqual((row['status'], row['error_code'], row['retry_section'], row['path']),
                             ('pending', 'replay_missing_start', 0, ''))
            self.assertTrue(Path(row['replay']).is_file())
        self.assertFalse(self.backup.exists())
        (self.inbox / 'b.0.vgr').write_bytes(b'zero')
        mixed = self.scan(1)
        self.assertEqual(mixed['b.0.vgr']['status'], 'success')
        (self.inbox / 'a.part.0.vgr').write_bytes(b'zero')
        gap = self.scan(1)['a.part.0.vgr']
        self.assertEqual((gap['status'], gap['error_code'], gap['retry_section']), ('error', 'replay_gap', 1))
        for index in set(range(1, 10)) - {2}:
            (self.inbox / f'a.part.{index}.vgr').write_bytes(b'fill')
        retry = self.scan()
        self.assertEqual(retry['a.part.0.vgr']['status'], 'success')
        self.assertEqual(retry['b.0.vgr']['status'], 'unchanged')
        self.assertEqual(retry['b.0.vgr']['path'], mixed['b.0.vgr']['path'])
        self.assertTrue(all(r['status'] == 'unchanged' for r in self.scan().values()))
        self.assertEqual(len(list(self.backup.rglob('snapshot.json'))), 2)

    def test_shorter_retry_never_replaces_a_verified_longer_receipt(self):
        for i in range(3):
            (self.inbox / f'a.{i}.vgr').write_bytes(bytes([i]))
        saved = self.scan()['a.0.vgr']
        receipt, = (self.backup / '.watcher').glob('*.json')
        original = receipt.read_bytes()
        last = self.inbox / 'a.2.vgr'
        last.unlink()
        for _ in range(2):
            row = self.scan(1)['a.0.vgr']
            self.assertEqual((row['status'], row['error_code'], row['retry_section'], row['path']),
                             ('pending', 'replay_shorter', 2, ''))
            self.assertEqual(receipt.read_bytes(), original)
        last.write_bytes(b'\x02')
        resumed = self.scan()['a.0.vgr']
        self.assertEqual((resumed['status'], resumed['path']), ('unchanged', saved['path']))
        self.assertEqual(len(list(self.backup.rglob('snapshot.json'))), 1)
        self.assertEqual((Path(saved['path']) / last.name).read_bytes(), b'\x02')

    def test_padded_section_retry_keeps_the_verified_receipt(self):
        first = self.inbox / 'sample.0.vgr'
        first.write_bytes(b'first')
        tail = self.inbox / 'sample.001.vgr'
        tail.write_bytes(b'last')
        saved = Path(self.scan()[first.name]['path'])
        receipt, = (self.backup / '.watcher').glob('*.json')
        checkpoint = receipt.read_bytes()
        tail.unlink()
        short = self.scan(1)[first.name]
        self.assertEqual((short['error_code'], short['retry_section'], short['status'], short['path']),
                         ('replay_shorter', 1, 'pending', ''))
        self.assertEqual(receipt.read_bytes(), checkpoint)
        self.assertEqual((saved / tail.name).read_bytes(), b'last')
        tail.write_bytes(b'last')
        duplicate = self.inbox / 'sample.1.vgr'
        duplicate.write_bytes(b'other')
        conflict = self.scan(1)[first.name]
        self.assertEqual((conflict['status'], conflict['error_code']), ('error', 'replay_ambiguous'))
        self.assertEqual(receipt.read_bytes(), checkpoint)
        self.assertEqual(duplicate.read_bytes(), b'other')
        duplicate.unlink()
        again = self.scan()[first.name]
        self.assertEqual((again['status'], Path(again['path'])), ('unchanged', saved))
        self.assertEqual(len(list(self.backup.rglob('snapshot.json'))), 1)

    def test_shorter_new_bytes_or_new_manifest_are_still_preserved(self):
        first = self.inbox / 'a.0.vgr'
        last = self.inbox / 'a.1.vgr'
        first.write_bytes(b'old')
        last.write_bytes(b'last')
        initial = Path(self.scan()['a.0.vgr']['path'])
        last.unlink()
        first.write_bytes(b'new')
        changed = Path(self.scan()['a.0.vgr']['path'])
        self.assertEqual((initial / first.name).read_bytes(), b'old')
        self.assertEqual((changed / first.name).read_bytes(), b'new')
        last.write_bytes(b'last')
        self.scan()
        last.unlink()
        manifest = self.inbox / 'replayManifest-a.txt'
        manifest.write_bytes(b'additional')
        current = Path(self.scan()['a.0.vgr']['path'])
        self.assertEqual((current / manifest.name).read_bytes(), b'additional')
        self.assertEqual(len(list(self.backup.rglob('snapshot.json'))), 4)

    def test_corrupt_prior_copy_cannot_suppress_an_intact_incoming_file(self):
        first = self.inbox / 'a.0.vgr'
        last = self.inbox / 'a.1.vgr'
        first.write_bytes(b'old')
        last.write_bytes(b'last')
        initial = Path(self.scan()['a.0.vgr']['path'])
        last.unlink()
        (initial / last.name).write_bytes(b'bad!')
        retry = self.scan()['a.0.vgr']
        self.assertEqual(retry['status'], 'success')
        self.assertEqual((Path(retry['path']) / first.name).read_bytes(), b'old')
        self.assertEqual((initial / last.name).read_bytes(), b'bad!')

    def test_gap_hint_uses_current_numbering_during_a_live_copy(self):
        for i in (0, 2, 3):
            (self.inbox / f'a.{i}.vgr').write_bytes(b'section')
        watcher = VGRWatcher(str(self.backup), str(self.inbox))
        backup = watcher._backup

        def changed_while_waiting(start):
            (self.inbox / 'a.1.vgr').write_bytes(b'arrived')
            (self.inbox / 'a.2.vgr').unlink()
            return backup(start)

        with patch.object(watcher, '_backup', side_effect=changed_while_waiting):
            self.assertFalse(watcher.scan_once())
        row, = watcher.last_scan_report
        self.assertEqual((row['error_code'], row['retry_section']), ('replay_gap', 2))

    def test_unverified_receipt_does_not_suppress_a_shorter_input(self):
        (self.inbox / 'a.0.vgr').write_bytes(b'first')
        last = self.inbox / 'a.1.vgr'
        last.write_bytes(b'last')
        old = Path(self.scan()['a.0.vgr']['path'])
        (old / 'snapshot.json').write_bytes(b'{}')
        last.unlink()
        row = self.scan()['a.0.vgr']
        self.assertEqual(row['status'], 'success')
        self.assertEqual((Path(row['path']) / 'a.0.vgr').read_bytes(), b'first')
        self.assertEqual((old / 'snapshot.json').read_bytes(), b'{}')

    def test_in_place_replacement_preserves_receipt_until_only_one_export_remains(self):
        files = [self.inbox / f'a.{i}.vgr' for i in range(4)]
        original = [b'old-start', b'old-one', b'old-two', b'old-three']
        for path, data in zip(files, original):
            path.write_bytes(data)
        saved = Path(self.scan()['a.0.vgr']['path'])
        receipt, = (self.backup / '.watcher').glob('*.json')
        checkpoint = receipt.read_bytes()

        def pending(index):
            row = self.scan(1)['a.0.vgr']  # New process for every observation.
            self.assertEqual((row['status'], row['error_code'], row['retry_section'], row['path']),
                             ('pending', 'replay_overlap', index, ''))
            self.assertEqual(receipt.read_bytes(), checkpoint)
            self.assertEqual(list(self.backup.rglob('snapshot.json')), [saved / 'snapshot.json'])

        staged = self.inbox / 'pending.part'
        staged.write_bytes(b'next-start-longer')
        staged.replace(files[0])
        pending(1)
        files[1].write_bytes(b'next-one')
        (self.inbox / 'replayManifest-a.txt').write_bytes(b'new manifest')
        pending(2)
        pending(2)
        for path in files[2:]:
            path.rename(path.with_suffix('.parked'))
        clean = self.scan()['a.0.vgr']
        self.assertEqual(clean['status'], 'success')
        self.assertEqual(self.scan()['a.0.vgr']['status'], 'unchanged')
        self.assertEqual([(saved / p.name).read_bytes() for p in files], original)
        latest = Path(clean['path'])
        self.assertEqual([(latest / p.name).read_bytes() for p in files[:2]], [b'next-start-longer', b'next-one'])
        self.assertEqual(len(list(self.backup.rglob('snapshot.json'))), 2)

    def test_start_replaced_last_and_ordinary_byte_growth_are_distinct(self):
        start, last = self.inbox / 'a.0.vgr', self.inbox / 'a.1.vgr'
        start.write_bytes(b'first')
        last.write_bytes(b'part')
        self.scan()
        with last.open('ab') as stream:
            stream.write(b'-continued')
        self.assertEqual(self.scan()['a.0.vgr']['status'], 'success')
        last.write_bytes(b'longer replacement')
        (self.inbox / 'b.0.vgr').write_bytes(b'unrelated')
        rows = self.scan(1)
        self.assertEqual(rows['b.0.vgr']['status'], 'success')
        row = rows['a.0.vgr']
        self.assertEqual((row['status'], row['error_code'], row['retry_section'], row['path']),
                         ('pending', 'replay_overlap', 0, ''))
        start.write_bytes(b'new')
        self.assertEqual(self.scan()['a.0.vgr']['status'], 'success')

    def test_damaged_prior_receipt_cannot_block_changed_and_retained_sections(self):
        start = self.inbox / 'a.0.vgr'
        start.write_bytes(b'original')
        (self.inbox / 'a.1.vgr').write_bytes(b'retained')
        saved = Path(self.scan()['a.0.vgr']['path'])
        (saved / 'snapshot.json').write_bytes(b'{}')
        start.write_bytes(b'replacement')
        row = self.scan()['a.0.vgr']
        self.assertEqual(row['status'], 'success')
        self.assertEqual((Path(row['path']) / start.name).read_bytes(), b'replacement')
        self.assertEqual((saved / 'snapshot.json').read_bytes(), b'{}')

    def test_new_tail_before_any_overwrite_checks_the_join_not_display_names(self):
        from tests.test_native_roster import anchor, roster, spawn

        def frame(actor, name, n):
            return anchor(time=n) + roster(entity=actor, name=name, time=n) + spawn(entity=actor, time=n)

        start = self.inbox / 'a.0.vgr'
        start.write_bytes(frame(1500, b'Old', 0))
        self.scan()
        (self.inbox / 'a.1.vgr').write_bytes(frame(1500, b'Changed', 1))
        self.assertEqual(self.scan()['a.0.vgr']['status'], 'success')
        receipt, = (self.backup / '.watcher').glob('*.json')
        checkpoint = receipt.read_bytes()
        (self.inbox / 'a.2.vgr').write_bytes(frame(1501, b'Changed', 2))
        for _ in range(2):
            row = self.scan(1)['a.0.vgr']
            self.assertEqual((row['status'], row['error_code'], row['retry_section'], row['path']),
                             ('pending', 'replay_overlap', 2, ''))
            self.assertEqual(receipt.read_bytes(), checkpoint)
        start.write_bytes(frame(1501, b'Changed', 0))
        (self.inbox / 'a.1.vgr').write_bytes(frame(1501, b'Changed', 1))
        self.assertEqual(self.scan()['a.0.vgr']['status'], 'success')
        self.assertEqual(self.scan()['a.0.vgr']['status'], 'unchanged')
        self.assertEqual(len(list(self.backup.rglob('snapshot.json'))), 3)

    def test_paused_write_with_cut_record_never_replaces_the_checkpoint(self):
        from tests.test_native_roster import anchor, packet

        first = self.inbox / 'a.0.vgr'
        first.write_bytes(anchor())
        self.scan()
        receipt, = (self.backup / '.watcher').glob('*.json')
        checkpoint = receipt.read_bytes()
        last = self.inbox / 'a.1.vgr'
        complete = anchor(time=1) + packet(0xffff, b'payload', time=1)
        last.write_bytes(complete[:-1])
        for _ in range(2):
            row = self.scan(1)['a.0.vgr']
            self.assertEqual((row['status'], row['error_code'], row['retry_section'], row['path']),
                             ('pending', 'replay_incomplete', 1, ''))
            self.assertEqual(receipt.read_bytes(), checkpoint)
            self.assertEqual(last.read_bytes(), complete[:-1])
        with last.open('ab') as stream:
            stream.write(complete[-1:])
        resumed = self.scan()['a.0.vgr']
        self.assertEqual(resumed['status'], 'success')
        self.assertEqual((Path(resumed['path']) / last.name).read_bytes(), complete)
        self.assertEqual(len(list(self.backup.rglob('snapshot.json'))), 2)

    def test_starting_mid_overwrite_does_not_pin_a_mixed_first_checkpoint(self):
        from tests.test_native_roster import anchor, roster, spawn

        def frame(entity, index):
            return (anchor(time=index) + roster(entity=entity, time=index)
                    + spawn(entity=entity, time=index))

        start, tail = self.inbox / 'a.0.vgr', self.inbox / 'a.1.vgr'
        start.write_bytes(frame(1500, 0))
        tail.write_bytes(frame(1501, 1))
        row = self.scan(1)['a.0.vgr']
        self.assertEqual((row['status'], row['error_code'], row['retry_section'], row['path']),
                         ('pending', 'replay_overlap', 1, ''))
        self.assertFalse(list(self.backup.rglob('*.json')))
        tail.rename(self.inbox / 'old-tail.held')
        self.assertEqual(self.scan()['a.0.vgr']['status'], 'success')
        self.assertEqual(self.scan()['a.0.vgr']['status'], 'unchanged')
