"""An exact comparison over one interval is not a repair of the continuous model."""

import struct
from types import SimpleNamespace
import unittest

from vg.analysis.record_progression import IntervalChecks, Progression


def snapshot(xp, width=746, *, level=3, gate=0):
    p = bytearray(width)
    struct.pack_into('>I', p, 8, 17)
    struct.pack_into('>f', p, 294, level)
    struct.pack_into('>ffI', p, 318, xp, 125, gate)
    struct.pack_into('>I', p, 705, 1)
    return SimpleNamespace(opcode=0x03f3, payload=p)


class IntervalCheckTests(unittest.TestCase):
    def test_earlier_gap_in_model_can_be_separated_from_local_disagreement(self):
        main = Progression({17: 'P1'})
        windows = IntervalChecks(main.players)
        for seq, r in enumerate([snapshot(10, 750), snapshot(13), snapshot(13), snapshot(10)]):
            main.observe(seq, r)
            windows.observe(seq, r)
        self.assertEqual(windows.rows[1]['predicted'][1], 10)
        self.assertEqual(windows.rows[1]['equal'], [True, False, True])
        self.assertEqual(windows.rows[2]['source'], 1)
        self.assertEqual(windows.rows[2]['predicted'][1], 13)
        self.assertTrue(all(windows.rows[2]['equal']))
        self.assertFalse(all(main.trace[2][0][3]))
        self.assertFalse(all(windows.rows[3]['equal']))
        self.assertTrue(all(main.trace[3][0][3]))
        self.assertEqual(windows.summary()['comparisons_per_field'], 3)

    def test_unchanged_seed_does_not_mask_bad_layout_or_reset_a_stop(self):
        for failure in (snapshot(13, 750), snapshot(float('nan')), snapshot(10, gate=1),
                        snapshot(1, level=13), snapshot(10, 745)):
            w = IntervalChecks({17: 'P1'})
            for i, r in enumerate((snapshot(10, 750), failure, snapshot(10))):
                w.observe(i, r)
            self.assertFalse(w.rows)

    def test_compares_raw_float_bits_without_epsilon(self):
        w = IntervalChecks({17: 'P1'})
        w.observe(0, snapshot(1, 750))
        w.observe(1, snapshot(1 + 2**-23))
        self.assertEqual(w.rows[1]['equal'], [True, False, True])
        self.assertEqual(w.rows[1]['source'], 0)
