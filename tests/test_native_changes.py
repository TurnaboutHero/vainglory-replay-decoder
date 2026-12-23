"""Synthetic changes must be the same writes used by the state readers."""

import unittest

from tests.test_native_gold import resource as gold_update
from tests.test_native_gold import snapshot as gold_baseline
from tests.test_native_stats import anchor, attribute, resource, snapshot
from vg.core.native_gold import read_native_gold
from vg.core.native_query import RecordTime
from vg.core.native_stats import read_native_stats


class NativeChangeTests(unittest.TestCase):
    def test_counter_changes_keep_record_order_without_manufacturing_kills(self):
        first = anchor(0, 0) + attribute(0)  # No baseline yet.
        base = snapshot(1, (4, 0, 0, 0))
        noop = snapshot(1) + attribute(1, 0) + resource(1, -1)
        change = attribute(1, 2, mode=1)
        second = anchor(1, 1)
        frames = [(0, first + base + noop + change),
                  (1, second + attribute(1) + resource(2, 1, index=14))]
        rows = []
        result = read_native_stats(frames, [7], RecordTime(1),
                                   on_change=lambda s, o, p: rows.append((s, o, p)))
        self.assertEqual(result, read_native_stats(frames, [7], RecordTime(1)))
        self.assertTrue(result.valid)
        self.assertEqual([(s, o, p.kills) for s, o, p in rows], [
            (0, len(first), 4), (0, len(first + base + noop), 2), (1, len(second), 3)])
        self.assertEqual(rows[-1][2], result.players[0])

    def test_balance_only_debit_and_float32_rounding_are_visible(self):
        data = (anchor(0, 0) + gold_baseline(0, 8, 2**24) + gold_update(1, -2)
                + gold_update(2, 1) + gold_update(2, 0) + gold_update(3, 4, index=7))
        changes, worth = [], []
        result = read_native_gold([(0, data)], [7],
            on_change=lambda s, o, p: changes.append(p),
            on_net_worth=lambda a, t, w: worth.append(w))
        self.assertTrue(result.valid)
        self.assertEqual(result, read_native_gold([(0, data)], [7]))
        self.assertEqual([(p.gold_balance, p.net_worth) for p in changes],
                         [(8, 2**24), (6, 2**24), (7, 2**24), (7, 2**24 + 4)])
        self.assertEqual(worth, [2**24, 2**24 + 4])
        self.assertEqual(changes[-1], result.players[0])

    def test_bad_frame_suppresses_changes_and_observer_errors_propagate(self):
        data = anchor(0, 0) + snapshot(0)
        for reader in (read_native_stats, read_native_gold):
            def fail(*args):
                raise ValueError('observer failed')

            self.assertFalse(reader([(0, data), (2, anchor(1, 1))], [7], on_change=fail).valid)
            with self.assertRaisesRegex(ValueError, 'observer failed'):
                reader([(0, data)], [7], on_change=fail)
