"""Synthetic arithmetic contracts for paired receiver observations."""
import unittest

from vg.analysis.pool_pairing import Write, compare_pair
from vg.core.native_gold import _float32 as q


def prefix():
    return [Write(10, 5, 0, 2.), Write(11, None, None, q(-.14))]


def trial(amount=q(1.93), after=None, observed=None, middle=None):
    writes = prefix() + [Write(12, 5, 0, -amount)] + (after or [])
    return compare_pair((1., 0., 0.), 20., writes, 0, 2, observed, middle=middle)


class PoolPairTests(unittest.TestCase):
    def test_one_fixed_pair_can_fit_both(self):
        row = trial(after=[Write(13, None, None, -.125)], observed=(q(.805000126), 0., 0.))
        self.assertEqual(row['direct_hits'], ['R', 'P'])
        self.assertEqual(row['header_hits'], ['S', 'B'])
        self.assertEqual(row['joint'], ['SR'])
        self.assertEqual(row['remaining'], 2**-23)
        self.assertEqual(row['direction'], 'higher')
        self.assertIn('SR', row['masked_hits'])
        self.assertNotIn('SS', row['masked_hits'])

    def test_changing_both_labels_does_not_change_blind_forecasts(self):
        a = trial(observed=(q(.93), 0., 2**-23))
        b = trial(amount=.25, observed=(q(.93), 0., 0.))
        self.assertEqual(a['masked'], b['masked'])
        self.assertEqual(a['before'], b['before'])
        self.assertEqual(a['remaining'], b['remaining'])
        self.assertNotEqual(a['conditional'], b['conditional'])
        self.assertEqual(b['direct_hits'], [])
        self.assertEqual(b['joint'], [])

    def test_unchanged_hits_can_be_nondiscriminating(self):
        entries = [Write(20, 5, 0, 4.), Write(21, None, None, -2.), Write(22, 5, 0, -3.)]
        row = compare_pair((20., 0., 0.), 20., entries, 0, 2, (19., 0., 0.))
        self.assertEqual(row['band'], 'partial')
        self.assertEqual(row['direction'], 'equal')
        self.assertEqual(row['joint'], ['RR', 'RS', 'SR', 'SS'])
        self.assertEqual(row['masked']['SR'], row['masked']['RR'])

    def test_unknown_end_is_not_a_failed_header(self):
        a = trial()
        self.assertIn('R', a['direct_hits'])
        self.assertNotIn('joint', a)
        self.assertNotIn('masked', a)
        self.assertNotIn('observed', a)

    def test_second_write_is_the_only_intervention(self):
        more = [Write(13, 5, 1, 10.), Write(14, 5, 0, -4.), Write(15, None, None, -.1)]
        a = trial(after=more, observed=(q(.88), 0., q(5.95)))
        self.assertEqual(a['masked']['SS'], a['masked']['SR'])
        self.assertEqual(a['masked']['SR'][2], q(5.95))
        self.assertEqual(a['suffix'], 3)
        self.assertEqual(a['later_direct'], 2)

    def test_restart_uses_middle_only_in_its_own_control(self):
        a = trial(middle=(2, (q(.93), 0., q(1.93))))
        b = trial(middle=(2, (1., 0., .25)))
        self.assertEqual(a['before'], b['before'])
        self.assertEqual(a['remaining'], b['remaining'])
        self.assertNotEqual(a['reset'], b['reset'])
        self.assertEqual(b['reset']['R'], .25)
        self.assertIn('R', a['middle_hits'])
        self.assertEqual(b['middle_hits'], [])

    def test_presence_of_a_second_direct_write_invalidates_a_skipped_pair(self):
        ops = prefix() + [Write(12, 5, 1, 3.), Write(13, 5, 0, -3.)]
        for lo, hi in [(0, 3), (0, 2), (1, 3), (3, 0), (-1, 2)]:
            with self.assertRaises(ValueError):
                compare_pair((1., 0., 0.), 20., ops, lo, hi, None)

    def test_opening_from_nonzero_and_duplicate_order_are_not_evidence(self):
        ops = prefix() + [Write(12, 5, 0, -1.)]
        with self.assertRaises(ValueError):
            compare_pair((1., 0., 1.), 20., ops, 0, 2, None)
        ops[-1] = Write(11, 5, 0, -1.)
        with self.assertRaises(ValueError):
            compare_pair((1., 0., 0.), 20., ops, 0, 2, None)
