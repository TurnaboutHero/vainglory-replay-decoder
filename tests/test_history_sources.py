"""Sealed local imports, integrity failures and interrupted publication."""

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from vg.core.stat_evidence import frame_scope
from vg.decoder_v2 import history_sources as sources


class SourceTests(unittest.TestCase):
    def setUp(self):
        owner = tempfile.TemporaryDirectory()
        self.addCleanup(owner.cleanup)
        self.root = Path(owner.name)
        self.queue = self.root / 'pending'
        self.start = self.root / 'owner[1].0.vgr'
        self.start.write_bytes(b'one')
        self.frames = [(0, b'one'), (1, b'two')]

    def stage(self):
        return sources.stage_sections(self.queue, iter(self.frames), expected_scope=frame_scope(self.frames))

    def test_copy_remains_after_original_moves_and_retries_are_idempotent(self):
        (self.root / 'owner[1].1.vgr').write_bytes(b'two')
        self.assertTrue(sources.stage_file(self.queue, self.start))
        self.assertFalse(self.stage())
        self.assertEqual(self.start.read_bytes(), b'one')
        self.start.rename(self.root / 'away.vgr')
        (self.queue / '.pending-interrupted').mkdir()
        [(path, sealed)] = sources.starts([], self.queue)
        self.assertTrue(sealed)
        self.assertEqual(sources.snapshot(path, sealed=True).scope, frame_scope(self.frames))
        self.assertNotIn(b'owner', (path.parent / '.history-seal.json').read_bytes())

    def test_bad_completion_claim_rejected_before_any_publication(self):
        for parts in [[], self.frames[:1], list(reversed(self.frames)), [(0, b'')],
                      [(0, b'one'), (0, b'two')], [(False, b'one'), (1, b'two')]]:
            with self.assertRaises(sources.SourceError):
                sources.stage_sections(self.queue, parts, expected_scope=frame_scope(self.frames))
        self.assertFalse(self.queue.exists())
        with self.assertRaises(OSError), patch.object(sources, '_write', side_effect=OSError):
            self.stage()
        self.assertFalse(list(self.queue.iterdir()))
        self.assertTrue(self.stage())

    def test_checksum_including_complete_tail_and_untrusted_seal(self):
        self.stage()
        [(path, _)] = sources.starts([], self.queue)
        last = path.with_name('part.1.vgr')
        for value in [None, b'other']:
            if value is None:
                last.unlink()
            else:
                last.write_bytes(value)
            with self.assertRaises(sources.SourceError):
                self.stage()
        last.write_bytes(b'two')
        (path.parent / '.history-seal.json').write_text('{"path":"../../other"}')
        with self.assertRaisesRegex(sources.SourceError, 'invalid_seal'):
            sources.snapshot(path)

    def test_orphan_empty_gap_duplicate_and_size(self):
        tail = self.root / 'owner[1].2.vgr'
        tail.write_bytes(b'x')
        with self.assertRaisesRegex(sources.SourceError, 'replay_gap'):
            sources.snapshot(self.start)
        tail.rename(self.root / 'owner[1].00.vgr')
        with self.assertRaisesRegex(sources.SourceError, 'replay_ambiguous'):
            sources.snapshot(self.start)
        (self.root / 'owner[1].00.vgr').unlink()
        with patch.object(sources, 'MAX_BYTES', 2), self.assertRaisesRegex(sources.SourceError, 'too_large'):
            sources.snapshot(self.start)
        self.start.write_bytes(b'')
        with self.assertRaisesRegex(sources.SourceError, 'replay_empty'):
            sources.snapshot(self.start)
        self.start.rename(tail)
        self.assertEqual(sources.starts([self.root]), [(tail, False)])
        with self.assertRaisesRegex(sources.SourceError, 'missing_start'):
            sources.snapshot(tail)

    @unittest.skipUnless(hasattr(os, 'mkfifo'), 'no named pipes')
    def test_nonnumeric_fifo_and_symlink_are_rejected_before_open(self):
        other = self.root / 'owner[1].other.vgr'
        os.mkfifo(other)
        with self.assertRaisesRegex(sources.SourceError, 'unsafe_section'):
            sources.snapshot(self.start)
        self.queue.symlink_to(self.root, target_is_directory=True)
        with self.assertRaisesRegex(sources.SourceError, 'invalid_spool'):
            self.stage()
