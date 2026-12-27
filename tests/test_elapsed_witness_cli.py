"""Local CLI, privacy and synthetic timing controls."""
from contextlib import redirect_stdout, redirect_stderr
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tests.test_elapsed_witness import pair, timer, edit, mark, check, direct_row
from tests.test_packed_sections import block
from vg.decoder_v2.elapsed_witness import main
from vg.decoder_v2.record_inspection import Inspection


class OfflineChecks(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name, 'local_sentinel.0.vgr')

    def invoke(self, *args, error=False):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            status = main([str(self.path), *args])
        for word in ('local_sentinel', 'SampleRoster', 'payload', 'actor_id', 'scope', 'private', 'lookup_key'):
            self.assertNotIn(word, out.getvalue() + err.getvalue())
        if error:
            self.assertEqual(status, 2)
            self.assertFalse(out.getvalue())
            self.assertTrue(err.getvalue())
            return
        self.assertEqual(status, 0)
        self.assertFalse(err.getvalue())
        return json.loads(out.getvalue())

    def test_summary_detail_and_unchanged_inputs(self):
        a, b = pair()
        second = self.path.with_name('local_sentinel.1.vgr')
        self.path.write_bytes(a)
        second.write_bytes(b)
        self.assertEqual(self.invoke(), check(a, b, section=None))
        self.assertEqual(self.invoke('--section', '0'), check(a, b))
        self.assertEqual(self.invoke('--section', '1')['status'], 'withheld')
        self.assertEqual((self.path.read_bytes(), second.read_bytes()), (a, b))

    def test_missing_out_of_range_truncated_and_changed_inputs(self):
        self.invoke(error=True)
        self.path.write_bytes(pair()[0])
        self.invoke('--section', '5', error=True)
        self.invoke('--section', '-1', error=True)
        with patch.object(Inspection, 'recheck', side_effect=[None, ValueError('local_sentinel')]):
            self.invoke(error=True)
        self.path.write_bytes(pair()[0][:-1])
        self.assertIn('framing', self.invoke()['reasons'])

    def test_packed_uses_an_explicit_gate(self):
        self.path.write_bytes(block(name=b'SampleRoster') + mark(4) + block(4, name=b'SampleRoster') + mark(5))
        self.assertIn('unmapped', self.invoke()['reasons'])
        out = self.invoke('--packed')
        self.assertEqual(out['input_sections'], 2)
        self.assertEqual(out['held_sections'], {'startup': 1, 'no_successor': 1})
        self.assertFalse(out['can_score_capture'])

    def test_a_timing_mismatch_never_changes_a_default_inspection(self):
        a, b = pair(direct=35)
        self.path.write_bytes(a)
        self.path.with_name('local_sentinel.1.vgr').write_bytes(b)
        original = Inspection(self.path).summary()
        self.assertEqual(self.invoke()['counts']['interior.10ms.mismatch'], 1)
        self.assertEqual(Inspection(self.path).summary(), original)


class InteriorControls(unittest.TestCase):
    def test_exhaustive_tolerance_counts_use_distinct_timestamps(self):
        for shift in (-.125, -.05, -.012, -.008, 0, .007, .014, .05, .125):
            with self.subTest(shift=shift):
                # These marks are exactly representable. A tie must only count once.
                extra = mark(4) + mark(4.015625) + mark(4.03125)
                d = direct_row(check(*pair(direct=14 + shift, insert=extra)))
                lo, hi = d['interior']['seconds']
                for limit in (10, 50):
                    expected = sum(t + limit / 1000 >= lo and t - limit / 1000 <= hi
                                   for t in (0, 1, 3, 4, 4.015625, 4.03125, 8, 10))
                    self.assertEqual(d['interior'][f'{limit}ms']['candidates'], expected)

    def test_more_event_rows_cannot_move_a_clock(self):
        first = direct_row(check(*pair()))
        second = direct_row(check(*pair(update=mark(3) * 100 + edit(), insert=mark(4) * 100)))
        self.assertEqual(first['interior'], second['interior'])
        self.assertNotEqual(first['source'], second['source'])

    def test_peer_order_and_duplicate_channels(self):
        base = direct_row(check(*pair(peers=(2, 3, 4))))
        a, b = pair(peers=(4, 3, 2), early=timer(0, 1, 55, key=9))
        result = direct_row(check(a, b + timer(10, 1, 17, key=9)))
        self.assertEqual(result['interior'], base['interior'])
