"""Synthetic tests of the deliberately restricted f32 recurrence."""
import math
import struct
import unittest

from vg.analysis.combat_pools import observed, resource, impact, equal, entity_step


def words(hp=40, base=80, extra=20, scale=0, alternate=0, pool4=7, mirror=7, pool5=4):
    p = bytearray(746)
    struct.pack_into('>5f', p, 42, hp, base, extra, scale, alternate)
    struct.pack_into('>3f', p, 338, pool4, mirror, pool5)
    return p


class PoolTests(unittest.TestCase):
    def test_three_distinct_pools_and_guarded_domain(self):
        self.assertEqual(observed(words()), ((40, 7, 4), 100))
        self.assertEqual(observed(words(base=110, extra=-10)), ((40, 7, 4), 100))
        for change in (dict(hp=-1), dict(hp=101), dict(pool5=math.nan), dict(base=math.inf),
                       dict(pool4=-1, mirror=-1), dict(mirror=5), dict(extra=-80),
                       dict(base=3e38, extra=3e38), dict(scale=1), dict(alternate=1)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                observed(words(**change))

    def test_ordered_negative_split_and_control(self):
        x, cap = observed(words())
        self.assertEqual(impact(x, cap, -5), (40, 2, 4))
        self.assertEqual(impact(x, cap, -11), (38, 0, 2))
        self.assertEqual(impact(x, cap, -21), (30, 0, 0))
        self.assertEqual(impact(x, cap, -11, split=False), (29, 7, 4))
        self.assertEqual(impact((1, 0, 10), cap, -19), (0, 0, 9))
        self.assertEqual(impact((0, 2, 3), cap, -19), (0, 2, 3))
        self.assertEqual(impact(x, cap, 800), (100, 7, 4))
        self.assertEqual(impact((0, 2, 3), cap, 800), (0, 2, 3))

    def test_direct_resource_and_impact_have_different_zero_and_cap_behavior(self):
        x, cap = observed(words())
        self.assertEqual(resource(x, cap, 0, 0, -10000), (0, 7, 4))
        self.assertEqual(resource(x, cap, 0, 1, 2), (2, 7, 4))
        self.assertEqual(resource(x, cap, 5, 0, -9), (40, 7, 0))
        self.assertEqual(resource(x, cap, 4, 0, 120), (40, 127, 4))
        self.assertEqual(resource((0, 7, 4), cap, 0, 0, 12), (0, 7, 4))
        self.assertEqual(resource((0, 7, 4), cap, 0, 1, 120), (100, 7, 4))
        for idx in (1, 2, -1, 9):
            with self.assertRaises(ValueError):
                resource(x, cap, idx, 0, 5)

    def test_exact_rounding_every_step_no_overflow_clamping_or_epsilon(self):
        x = (1., 0., 0.)
        for _ in range(4):
            x = impact(x, 20, 2**-24)
        self.assertTrue(equal(x, (1., 0., 0.)))
        self.assertFalse(equal(x, (1. + 2**-23, 0., 0.)))
        self.assertFalse(equal(x, (1., -0., 0.)))
        self.assertEqual(entity_step(1., -2**-25), 1.)
        self.assertEqual(entity_step(1., -7.), 0.)
        for val in (0., 1., math.inf, -math.inf, math.nan):
            with self.assertRaises(ValueError):
                entity_step(4., val)
        with self.assertRaises(ValueError):
            impact((3e38, 0., 0.), 3.2e38, 3e38)
        with self.assertRaises(ValueError):
            impact(x, 20, math.nan)
        with self.assertRaises(ValueError):
            resource(x, 20, 4, 0, -math.inf)

    def test_independent_integral_half_step_grid(self):
        # Compute the split in doubled integer units, independently of
        # operation ordering and rounding in the floating-point model.
        for hp in range(1, 7):
            for p4 in range(5):
                for p5 in range(5):
                    for loss in range(1, 19):
                        residual = max(0, loss - p4)
                        paid = min(2 * hp, 2 * p5, residual)
                        expected = (max(0, 2 * hp - 2 * residual + paid), 2 * max(0, p4-loss), 2*p5-paid)
                        self.assertEqual(tuple(2*i for i in impact((hp, p4, p5), 10, -loss)), expected)
