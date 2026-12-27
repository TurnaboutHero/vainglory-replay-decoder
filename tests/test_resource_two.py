"""Synthetic counterfactuals. None of these fixtures is a captured game."""
import math
import struct
import unittest

from vg.analysis.resource_two import Window, read_seed


def payload(value=60, base=80, bonus=20, *, hp=17, scale=0, extra=0, width=746):
    raw = bytearray(width)
    struct.pack_into('>f', raw, 42, hp)
    struct.pack_into('>5f', raw, 122, value, base, bonus, scale, extra)
    return raw


class HeaderTests(unittest.TestCase):
    def window(self, **fields):
        return Window(10, payload(**fields))

    def test_word_offsets_and_both_sizes(self):
        for width in (746, 750):
            p = payload(width=width)
            self.assertEqual(p[122:134].hex(), '4270000042a0000041a00000')
            self.assertEqual(read_seed(p), (60, 100, True))

    def test_zero_is_observed_and_closed(self):
        self.assertEqual(read_seed(payload(0, hp=0)), (0, 100, False))

    def test_reject_unsupported_inputs(self):
        for args in [dict(value=-1), dict(hp=math.nan), dict(base=0, bonus=0),
                     dict(value=101), dict(scale=1), dict(extra=1), dict(width=747),
                     dict(value=math.inf), dict(hp=-1), dict(base=math.nan),
                     dict(base=3e38, bonus=3e38)]:
            with self.subTest(args=args):
                self.assertIsNone(read_seed(payload(**args)))

    def test_negative_changes_the_second_header(self):
        w = self.window()
        w.write(-8)
        w.write(2)
        row = w.score(20, payload(54))
        self.assertEqual(row['stratum'], 'steady')
        self.assertEqual(row['negative'], 1)
        self.assertTrue(row['exact']['ordered'])
        self.assertFalse(row['exact']['omit_negative'])
        self.assertFalse(row['exact']['unchanged'])
        self.assertEqual(row['start'], 10)
        self.assertEqual(row['stop'], 20)

    def test_clamp_after_each_write_and_collision(self):
        w = self.window()
        w.write(50)
        w.write(-13)
        self.assertTrue(w.score(20, payload(87))['exact']['ordered'])
        self.assertFalse(w.score(20, payload(87))['exact']['late_clamp'])
        w.write(30)
        row = w.score(21, payload(100))
        self.assertTrue(row['exact']['ordered'])
        self.assertTrue(row['exact']['omit_negative'])

    def test_binary32_order_matters(self):
        w = self.window(value=64)
        for _ in range(2):
            w.write(2 ** -18)
        row = w.score(20, payload(64))
        self.assertTrue(row['exact']['ordered'])
        self.assertFalse(row['exact']['round_at_end'])

    def test_no_lookahead_changing_seed_and_counterexample(self):
        w = self.window()
        w.write(-5)
        a, b = (w.score(20, p) for p in (payload(55), payload(60, bonus=25)))
        self.assertEqual(a['predicted'], b['predicted'])
        self.assertEqual(b['stratum'], 'steady')
        self.assertTrue(b['cap_changed'])
        self.assertFalse(b['exact']['ordered'])
        self.assertTrue(b['exact']['omit_negative'])

    def test_level_and_capacity_are_challenges_not_successes(self):
        for op in ('capacity', 'level'):
            w = self.window()
            w.signal(op)
            self.assertEqual(w.score(22, payload(60))['stratum'], 'changed_input')
            w.signal('close')
            self.assertEqual(w.score(22, payload(60))['stratum'], 'changed_input')

    def test_closed_gate_still_sees_the_operand(self):
        for start in (0, 5):
            w = self.window(hp=start)
            if start:
                w.signal('close')
            w.write(-8)
            row = w.score(30, payload(60))
            self.assertEqual(row['stratum'], 'gate')
            self.assertEqual(row['negative'], 1)
            self.assertEqual(row['negative_applied_by_model'], 0)
            self.assertTrue(row['exact']['ordered'])
            self.assertFalse(row['exact']['always_open'])

    def test_reopen_then_debit(self):
        w = self.window(hp=0)
        w.signal('reset')
        w.write(-10)
        row = w.score(30, payload(90))
        self.assertTrue(row['exact']['ordered'])
        self.assertFalse(row['exact']['no_refill'])

    def test_future_cap_cannot_hide_a_miss(self):
        w = self.window()
        self.assertFalse(w.score(30, payload(101))['exact']['ordered'])
        self.assertEqual(w.score(30, payload(value=60, extra=1))['stratum'], 'steady')
        self.assertEqual(w.score(30, payload(math.nan))['stratum'], 'bad_target')

    def test_unknown_and_overflow_are_local_cuts(self):
        w = self.window()
        w.write(1, mode=2)
        self.assertEqual(w.score(20, payload())['stratum'], 'unsupported_write')
        for z in (math.nan, math.inf):
            w = self.window()
            w.write(z)
            self.assertEqual(w.score(20, payload())['stratum'], 'unsupported_write')
        w = self.window(extra=1)
        self.assertEqual(w.score(20, payload())['stratum'], 'unsupported_seed')

    def test_signed_zero_and_set(self):
        w = self.window()
        w.write(-7, mode=1)
        self.assertFalse(w.score(15, payload(-0.0))['exact']['ordered'])
        self.assertTrue(w.score(15, payload(0.0))['exact']['ordered'])
        self.assertEqual(w.score(15, payload(0.0))['negative'], 0)
