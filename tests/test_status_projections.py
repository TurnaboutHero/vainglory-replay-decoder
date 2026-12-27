"""Run preselected numeric alternatives on the same comparison set."""
import json
import math
import unittest

from tests.test_status_windows import closed, compare, edit, mark


class ProjectionTests(unittest.TestCase):
    def test_new_key_never_replaces_the_first_key(self):
        signals = mark(0, timer=6) + mark(2, 53, width=22, timer=8)
        model = compare(signals, mark(4, timer=6))
        first, other = closed(model)
        test = first['timer']
        self.assertEqual(test['rule'], 'renewal')
        self.assertEqual((test['from'], test['elapsed'], test['projected']), (3, 2, 6))
        self.assertEqual(first['opening'], 2)
        self.assertEqual(first['repeat'], 6)
        self.assertTrue(test['close'])
        self.assertFalse(test['initial_close'])
        self.assertFalse(test['hold_close'])
        self.assertEqual(model.rows[3]['status']['signature_prior'], 2)
        self.assertEqual(other['timer_skip'], 'other_key')
        self.assertNotIn('timer', other)
        self.assertIsNone(other['repeat'])
        swapped = closed(compare(signals, mark(4, 53, timer=6)))[0]
        self.assertIsNone(swapped['timer']['close'])
        self.assertIsNone(swapped['repeat'])
        self.assertTrue(swapped['timer']['predict_repeat'])

    def test_same_time_signals_conflicts_and_marker_exclude_refresh(self):
        for rest in (mark(1, 52, width=22) + mark(1, 53, width=38),
                     mark(1, 52, width=22) + edit(2, 0x445, key=52),
                     mark(1, 52, width=22) + edit(2, 0x441, 3, key=52),
                     mark(1, 52, width=22) + mark(2, 52, width=38),
                     mark(1, 52, width=22, timer=math.inf)):
            row = closed(compare(mark(0) + rest))[0]
            self.assertNotIn('timer', row)
            self.assertTrue(row['timer_skip'])

    def test_stack_alternatives_disagree_without_adjustment(self):
        for value, expected in ((5, True), (6, False)):
            model = compare(mark(0, count=4) + edit(1, 0x443, value), mark(4, count=5))
            row = closed(model)[0]['quantity']
            self.assertEqual(row['rule'], 'assign')
            self.assertEqual(row['equal'], expected)
            self.assertFalse(row['unchanged'])
            self.assertEqual(row['observed'], 5)
            self.assertEqual(row['projected'], value)
        row = closed(compare(mark(0) + edit(1, 0x447, 1) + edit(2, 0x447, 1), mark(4, count=2)))[0]
        self.assertEqual(row['quantity']['rule'], 'subtract')
        self.assertTrue(row['quantity']['equal'])
        self.assertFalse(row['quantity']['control_equal'])
        self.assertNotIn('quantity', closed(compare(mark(1, width=22) + edit(2, 0x443, 1)))[0])
        self.assertNotIn('quantity', closed(compare(mark(0) + edit(1, 0x443, 3) + edit(2, 0x447, 1)))[0])

    def test_float_tolerance_sentinels_and_positive_resets(self):
        for v, ok in ((6.046875, True), (6.0625, False)):
            timer = closed(compare(mark(0), mark(4, timer=v)))[0]['timer']
            self.assertEqual(timer['rule'], 'single34')
            self.assertEqual(timer['close'], ok)
        row = closed(compare(mark(0, timer=9) + edit(2, 0x441, 8)))[0]['timer']
        self.assertEqual(row['rule'], 'reset')
        self.assertTrue(row['close'])
        self.assertFalse(row['initial_close'])
        self.assertEqual(row['from'], 3)
        for val in (math.nan, math.inf, -1, 0):
            model = compare(mark(0, timer=val))
            self.assertNotIn('timer', closed(model)[0])
            json.dumps(model.rows, allow_nan=False)
        row = closed(compare(mark(0), mark(4, timer=math.inf)))[0]['timer']
        self.assertIsNone(row['close'])
        self.assertIsNone(row['observed'])

    def test_absent_header_key_and_negative_control_are_both_recorded(self):
        miss = compare(mark(1, width=22, timer=2) + mark(3, 52, width=38, timer=4), mark(4, 89))
        hit = compare(mark(1, width=22, timer=2) + mark(3, 52, width=38, timer=4), mark(4, timer=3))
        for model, expected in ((miss, False), (hit, True)):
            c = model.windows.counts
            self.assertEqual(c['timer.renewal.presence_checks'], 1)
            self.assertEqual(c['timer.renewal.presence_equal'], expected)
            self.assertEqual(c['timer.renewal.initial_presence_equal'], not expected)
            self.assertEqual(c['timer.renewal.checks'], expected)
            self.assertEqual(c['timer.renewal.false_positive'], not expected)
            json.dumps(model.summary(), allow_nan=False)
