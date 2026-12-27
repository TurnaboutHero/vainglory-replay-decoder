"""Artificial capacity schedules. No external observations or game assets."""
import math
import struct
import unittest

from vg.analysis.resource_transition import Change, Header, History, predict, read_change


def seed(value=40, base=100, bonus=0, level=1, hp=50, scale=0):
    raw = bytearray(746)
    struct.pack_into('>f', raw, 42, hp)
    struct.pack_into('>5f', raw, 122, value, base, bonus, scale, 0)
    struct.pack_into('>f', raw, 294, level)
    return Header.read(raw)


def changes(*rows):
    return [Change(i, *row) for i, row in enumerate(rows)]


UP = changes((1, 'level', 1))


class TransitionTests(unittest.TestCase):
    def test_prior_only_cold_start_then_prediction(self):
        h = History()
        first, second = seed(), seed(50, 125, level=2)
        cold = predict(first, UP, h)
        self.assertEqual(cold['reason'], 'no_previous_step')
        self.assertIsNone(cold['predicted']['value'])
        self.assertIsNone(cold['predicted']['base'])
        self.assertEqual(cold['predicted']['level'], 2)
        self.assertEqual(cold['predicted']['bonus'], 0)
        h.update(first, UP, second)
        result = predict(second, UP, h)
        self.assertEqual(result['predicted'], dict(level=3, base=150, bonus=0, limit=150, value=60))
        self.assertIsNone(result['controls']['two_steps'])
        self.assertIsNone(cold['predicted']['value'])

    def test_conflict_locks_later_steps_only(self):
        h = History()
        a, b, c = seed(), seed(50, 125, level=2), seed(60, 151, level=3)
        h.update(a, UP, b)
        before = predict(b, UP, h)
        h.update(b, UP, c)
        self.assertEqual(before['predicted']['base'], 150)
        after = predict(c, UP, h)
        self.assertEqual(after['reason'], 'step_conflict')
        self.assertIsNone(after['predicted']['base'])
        self.assertIsNotNone(after['controls']['last_step'])
        self.assertIsNotNone(predict(c, changes((1, 'bonus', 20)), h)['predicted']['value'])

    def test_no_level_cannot_teach_an_increment(self):
        for events in ([], changes((1, 'level', 1), (2, 'level', 1)),
                       changes((1, 'level', 2)), changes((1, 'unsupported'))):
            h = History()
            h.update(seed(), events, seed(50, 125, level=2))
            self.assertIsNone(predict(seed(), UP, h)['predicted']['base'])

    def test_unusable_header_invalidates_old_slope(self):
        h = History()
        second = seed(50, 125, level=2)
        h.update(seed(), UP, second)
        h.update(second, [], seed(scale=1))
        self.assertEqual(predict(second, UP, h)['reason'], 'no_previous_step')
        self.assertIsNone(seed(value=101))
        self.assertIsNone(seed(level=math.nan))
        self.assertIsNone(seed(level=2.5))
        self.assertIsNone(Header.read(bytes(300)))

    def test_change_before_and_after_write_are_distinct(self):
        a = changes((7, 'write', -20), (7, 'bonus', 100))
        b = changes((7, 'bonus', 100), (7, 'write', -20))
        self.assertEqual(predict(seed(), a, History())['predicted']['value'], 40)
        self.assertEqual(predict(seed(), b, History())['predicted']['value'], 60)
        self.assertEqual(predict(seed(), a, History())['controls']['tick_first'], 60)
        self.assertEqual(predict(seed(), b, History())['controls']['tick_last'], 40)
        a[1] = Change(1, 8, 'bonus', 100)
        self.assertEqual(predict(seed(), a, History())['controls']['tick_first'], 40)

    def test_shrink_before_growth_is_not_net(self):
        rows = changes((1, 'bonus', -50), (1, 'bonus', 100))
        report = predict(seed(60, 100, 50), rows, History())
        self.assertEqual(report['predicted']['value'], 120)
        self.assertEqual(report['controls']['net_bonus'], 80)
        self.assertEqual(report['controls']['symmetric'], 80)
        self.assertEqual(report['controls']['hold'], 60)
        self.assertEqual(report['controls']['reverse_bonus'], 100)
        self.assertEqual(predict(seed(140, 100, 50), rows[:1], History())['predicted']['value'], 100)

    def test_net_and_reverse_respect_tick_and_gate(self):
        for events in [changes((1, 'bonus', -50), (2, 'bonus', 100)),
                       changes((1, 'bonus', -50), (1, 'close'), (1, 'bonus', 100))]:
            r = predict(seed(60, 100, 50), events, History())
            self.assertEqual(r['controls']['net_bonus'], 120)
            self.assertEqual(r['controls']['reverse_bonus'], 120)

    def test_gates_and_new_limit_at_reset(self):
        result = predict(seed(), changes((1, 'close'), (2, 'bonus', 100),
                                         (3, 'write', -20), (4, 'reset'),
                                         (4, 'write', -20)), History())
        self.assertEqual(result['predicted']['value'], 180)
        cold = predict(seed(hp=0), changes((1, 'bonus', 100), (2, 'write', -20)), History())
        self.assertEqual(cold['predicted']['value'], 80)
        self.assertEqual(cold['controls']['closed_hold'], 40)

    def test_same_total_different_base_and_bonus(self):
        h = History()
        a, b = seed(40, 100, 25), seed(60, 125, 25, level=2)
        h.update(a, UP, b)
        out = predict(b, changes((1, 'bonus', -25), (1, 'level', 1)), h)
        self.assertEqual(out['predicted'], dict(value=72, base=150, bonus=0, level=3, limit=150))

    def test_unsupported_forms_cannot_supply_a_prediction(self):
        for event in [Change(1, 1, 'level', 2), Change(1, 1, 'write', math.inf),
                      Change(1, 1, 'bonus', -100), Change(1, 1, 'other')]:
            self.assertIsNone(predict(seed(), [event], History())['predicted']['value'])
        self.assertIsNone(predict(seed(level=12), UP, History())['predicted']['value'])
        self.assertIsNone(predict(seed(), UP + [Change(2, 2, 'level', 1)], History())['predicted']['value'])

    def test_word_layout_and_variant_guards(self):
        def stat(index=2, layer=1, mode=0):
            return struct.pack('>IIfBBB7x', 7, 0, -50., index, layer, mode)
        self.assertEqual(read_change(2, 3, 0x041c, stat()), Change(2, 3, 'bonus', -50))
        self.assertIsNone(read_change(2, 3, 0x041c, stat(39, 0, 1)))
        for body in (stat(layer=0), stat(mode=1), stat(index=40)):
            self.assertEqual(read_change(2, 3, 0x041c, body).kind, 'unsupported')
        bad = struct.pack('>IIB5x', 7, 1, 2)
        self.assertEqual(read_change(2, 3, 0x0434, bad).kind, 'unsupported')
        self.assertEqual(read_change(2, 3, 0x041d, struct.pack('>IfBB4x', 7, 50, 2, 1)).kind, 'unsupported')

    def test_reordered_input_not_sorted(self):
        rows = changes((2, 'write', -10), (3, 'bonus', 50))
        with self.assertRaises(ValueError):
            predict(seed(), rows[::-1], History())

    def test_forecast_not_lost_on_overflow_in_one_control(self):
        high = seed(1e25, 2e25)
        rows = changes((1, 'bonus', 1e25))
        r = predict(high, rows, History())
        self.assertIsNotNone(r['predicted']['value'])
        self.assertIsNone(r['controls']['multiply_first'])

    def test_supported_step_and_unrelated_bonus(self):
        h = History()
        b, c = seed(50, 125, level=2), seed(50, 150, 10, level=3)
        h.update(seed(), UP, b)
        h.update(b, changes((1, 'level', 1), (2, 'bonus', 10)), c)
        result = predict(c, UP, h)
        self.assertEqual(result['steps'], 2)
        self.assertEqual(result['controls']['two_steps'], result['predicted']['value'])
        self.assertEqual(result['predicted']['limit'], 185)

    def test_unexplained_change_ends_step_history(self):
        for target in (seed(50, 130, level=2), seed(50, 125, 10, level=2),
                       seed(50, 125, level=3)):
            h = History()
            b = seed(50, 125, level=2)
            h.update(seed(), UP, b)
            h.update(b, [], target)
            self.assertEqual(predict(target, UP, h)['reason'], 'no_previous_step')
