"""Only invented slots, operands and projected pool words."""
import math
import struct
import unittest

from vg.analysis.impact_accounting import Accumulator, Withheld, read_slots


def analytics(values, *, teams=None, slot_order=None):
    """A sparse array in an order deliberately unrelated to the roster."""
    body = bytearray(1614)
    body[:80] = b'\xff' * 80
    for i, key in enumerate(slot_order or values):
        struct.pack_into('>I', body, 4 * i, key)
        body[64 + i] = teams[key] if teams else 1
        for at, v in zip((96, 160, 224, 288), values[key], strict=True):
            struct.pack_into('>f', body, at + 4 * i, v)
    body[-2:] = b'?!'
    return body


class RecordedSlots(unittest.TestCase):
    def test_slot_order_is_not_identity(self):
        teams = {0x10001: 1, 1: 2}
        values = {1: (2, 0, 2, 0), 0x10001: (9, 2, 3, 4)}
        got = read_slots(analytics(values, teams=teams), teams)
        self.assertEqual(got, {1: (0, values[1]), 0x10001: (1, values[0x10001])})

    def test_do_not_repair_slot_identity_or_assign_by_value(self):
        teams = {1: 1, 2: 1}
        body = analytics(dict.fromkeys(teams, (8, 0, 8, 0)))
        for at, value in ((7, 1), (7, 3), (64, 2), (67, 1), (104, 1)):
            bad = body.copy()
            bad[at] = value
            with self.subTest(at=at, value=value), self.assertRaises(Withheld):
                read_slots(bad, teams)
        for malformed in (body[:-2], body + b'!', analytics({1: (0,) * 4})):
            with self.assertRaises(Withheld):
                read_slots(malformed, teams)

    def test_invalid_observations_are_not_clamped(self):
        for value in (-1, math.nan, math.inf):
            with self.subTest(value=value), self.assertRaises(Withheld):
                read_slots(analytics({1: (42, value, 0, 0)}), {1: 1})


class OrderedOperands(unittest.TestCase):
    def test_subtotals_do_not_reconstruct_total_instead_of_accumulating_it(self):
        log = Accumulator()
        # Each +1 is lost in the total, but retained by the second bucket.
        log.add(2, 0, 2**24)
        log.add(5, 1, 1)
        move = log.add(6, 1, 1)
        self.assertEqual(move['before'], [2**24, 2**24, 1, 0])
        self.assertEqual(move['after'], [2**24, 2**24, 2, 0])
        result = log.compare((2**24, 2**24, 2, 0))
        self.assertTrue(result['exact'])
        self.assertEqual(result['by_channel'], [1, 2, 0])
        self.assertEqual((result['first'], result['last']), (2, 6))
        self.assertIsNone(result['contrast'])

    def test_channel_mismatch_and_negative_zero_are_visible(self):
        log = Accumulator()
        log.add(1, 0, 3.25)
        result = log.compare((3.25, 0, 3.25, -0.))
        self.assertFalse(result['exact'])
        self.assertEqual(result['equal'], [True, False, False, False])
        self.assertEqual(result['expected'], [3.25, 3.25, 0, 0])

    def test_unsupported_type_or_arithmetic_never_disappears(self):
        for c, v in ((3, 1), (-1, 1), (2, 0), (1, math.inf), (2, math.nan)):
            with self.subTest(c=c, v=v), self.assertRaises(Withheld):
                Accumulator().add(0, c, v)
        log = Accumulator()
        log.add(0, 0, 3e38)
        with self.assertRaises(Withheld):
            log.add(1, 0, 3e38)

    def test_projection_substitution_only_on_nonlethal_exposed_rows(self):
        log = Accumulator(contrast=True)
        p = log.add(2, 1, 6, ([10, 4, 0], [8, 0, 0]))
        log.add(3, 1, 10, ([8, 2, 0], [0, 0, 0]))
        log.add(4, 0, 3, ([0, 1, 0], [0, 1, 0]))
        log.add(5, 2, 3, ([8, 0, .5], [5.5, 0, 0]))
        log.add(6, 2, 2)
        self.assertEqual(p['substitute'], 2)
        result = log.compare((24, 3, 16, 5))
        self.assertTrue(result['exact'])
        b = result['contrast']
        self.assertEqual(b['changed_inputs'], 1)
        self.assertEqual(b['unmodeled_inputs'], 1)
        self.assertEqual(b['expected'], [20, 3, 12, 5])
        self.assertFalse(b['exact'])
        self.assertEqual(b['first_changed'], 2)

    def test_contrast_can_win_or_be_indistinguishable(self):
        log = Accumulator(contrast=True)
        log.add(0, 2, 3, ([8, 0, 5], [6.5, 0, 3.5]))
        out = log.compare((1.5, 0, 0, 1.5))
        self.assertFalse(out['exact'])
        self.assertTrue(out['contrast']['exact'])
        self.assertTrue(out['contrast']['different'])
        log = Accumulator(contrast=True)
        log.add(0, 2, 3)
        self.assertFalse(log.compare((3, 0, 0, 3))['contrast']['different'])

    def test_exact_order_and_sequence_zero_are_kept(self):
        log = Accumulator()
        log.add(0, 0, 4)
        with self.assertRaises(Withheld):
            log.add(0, 0, 2)
        log.add(3, 0, 2)
        with self.assertRaises(Withheld):
            log.add(2, 0, 2)
        self.assertEqual(log.compare((6, 6, 0, 0))['first'], 0)
