"""Only invented wire examples. P aliases denote recording-local slots."""
import json
import struct
import unittest

from tests.test_event_witnesses import Feed, action, payload, play, resource, signed, spawn, unit
from vg.analysis.encounter_windows import EncounterWindows, LIMIT


def setup():
    return Feed(observer=EncounterWindows)


def entity(who=33, tag=33):
    p = bytearray(126)
    struct.pack_into('>III', p, 0, 1, 0, who)
    struct.pack_into('>f', p, 36, 120)
    p[116] = tag
    p[121] = 2
    return 0x03f2, bytes(p)


def hit(f, player, value, t=6):
    return f.add(t, *signed(4, player, value))


def end(f, *, source=2, k=2, t=6, counter_time=None):
    f.add(t, *action(4, source))
    t = t if counter_time is None else counter_time
    f.add(t, *unit(4, 42))
    f.add(t, *unit(k, 41))
    f.add(t, *unit(3, 11))
    n = f.add(t + .2)
    return next(v['result'] for i, v in f.observer.rows.items() if 'result' in v)


def opening(f, n):
    return f.observer.rows[n]['opening']


class EncounterTests(unittest.TestCase):
    def test_before_zero_after_zero_and_controls_use_physical_order(self):
        f = setup()
        first = hit(f, 1, -30)
        at = hit(f, 2, -121)
        last = hit(f, 3, -2)
        n = f.add(6, *action(4, 1))
        case = opening(f, n)
        old = json.dumps(case, sort_keys=True)
        self.assertEqual((case['candidate'], case['boundary']), ('P2', at))
        self.assertEqual(case['action_test'], 'false')
        self.assertTrue(case['multiple'])
        self.assertEqual([x['seq'] for x in case['inputs']], [first, at, last])
        self.assertEqual(case['inputs'][-1]['after'], [0, 0, 0])
        self.assertEqual(case['inputs'][1]['operand'], -121)
        self.assertEqual(case['inputs'][1]['pool_delta'], [-120, 0, 0])
        self.assertNotIn('counters', case)
        p = hit(f, 3, -4)
        d = f.add(6, *unit(4, 42))
        k = f.add(6, *unit(2, 41))
        a = f.add(6, *unit(3, 11))
        self.assertEqual(f.observer.summary()['pending'], n)
        i = f.add(6.2)
        r = f.observer.rows[i]['result']
        self.assertEqual(r['k_test'], 'true')
        self.assertEqual(r['controls']['first'], 'false')
        self.assertEqual(r['controls']['last'], 'false')
        self.assertEqual(r['controls']['rotate'], 'false')
        self.assertEqual([v['seq'] for v in r['counters']], [d, k, a])
        self.assertEqual(r['after_inputs'], [p])
        self.assertEqual(r['stop'], 'limit')
        self.assertEqual(old, json.dumps(opening(f, n), sort_keys=True))
        self.assertIsNone(f.observer.summary()['kill_credit'])
        self.assertEqual(r['screen_test'], 'unknown')

    def test_a_later_action_word_or_k_does_not_choose_the_prediction(self):
        for source, recipient in [(1, 1), (2, 1), (1, 2)]:
            f = setup()
            hit(f, 2, -160)
            hit(f, 1, -120)
            result = end(f, source=source, k=recipient)
            self.assertEqual(opening(f, result['opening'])['candidate'], 'P2')
            self.assertEqual(result['k_test'], 'true' if recipient == 2 else 'false')

    def test_affiliation_and_nonhero_and_reserved_do_not_default_to_the_next_sender(self):
        for who, reason in [(4, 'self'), (5, 'ally'), (33, 'unit'), (0, 'zero'),
                            (0xffffffff, 'sentinel'), (44, 'unbound')]:
            f = setup()
            f.add(1, *entity())
            row = hit(f, who, -200)
            hit(f, 1, -1)
            hit(f, 2, -1)
            result = end(f)
            case = opening(f, result['opening'])
            self.assertEqual(case['inputs'][0]['relation'], reason)
            self.assertEqual(case['boundary'], row)
            self.assertTrue(case['multiple'])
            self.assertIn('cross_' + reason, case['reasons'])
            self.assertIsNone(case['candidate'])
            self.assertEqual(result['k_test'], 'withheld')

    def test_incompatible_step_capacity_or_reset_blocks_origin(self):
        f = setup()
        f.add(4, *resource(4, 1, 100))
        hit(f, 1, -150)
        hit(f, 2, -1)
        case = opening(f, end(f)['opening'])
        self.assertIn('no_model', case['reasons'])
        self.assertEqual(case['inputs'][0]['model_stop']['reason'], 'capacity_input')
        f = setup()
        hit(f, 1, -151)
        f.add(6, *resource(4, 0, 100, 1))
        hit(f, 2, -120)
        case = opening(f, end(f)['opening'])
        self.assertIn('multiple_zero', case['reasons'])
        self.assertIn('hp_restore', case['reasons'])
        self.assertIsNone(case['boundary'])
        f = setup()
        hit(f, 1, -2)
        hit(f, 2, -1)
        self.assertIn('no_zero', opening(f, end(f)['opening'])['reasons'])

    def test_compare_no_split_on_same_stored_inputs(self):
        f = setup()
        f.add(3, *resource(4, 4, 20))
        hit(f, 1, -150)
        hit(f, 2, -21)
        r = end(f)
        o = opening(f, r['opening'])
        self.assertEqual((o['no_split'], o['candidate']), ('P1', 'P2'))
        self.assertEqual(r['controls']['no_split'], 'false')
        self.assertEqual(o['inputs'][0]['pool_delta'], [-130, -20, 0])

    def test_positive_nonfinite_previous_life_and_post_action_inputs(self):
        f = setup()
        hit(f, 1, 20)
        hit(f, 1, -180)
        hit(f, 2, float('nan'))
        hit(f, 2, -1)
        row = end(f)
        o = opening(f, row['opening'])
        self.assertIn('nonfinite', o['reasons'])
        self.assertEqual(row['k_test'], 'withheld')
        json.dumps(f.observer.rows, allow_nan=False)
        f = setup()
        hit(f, 1, -151)
        hit(f, 2, -3)
        f.add(6, 0x040b, payload('I', 1, size=6))
        case = opening(f, end(f)['opening'])
        self.assertIn('lost_sender', case['reasons'])
        self.assertIsNone(case['candidate'])

    def test_partial_clock_next_tick_and_overlap(self):
        for t, state in [(6, 'true'), (6.09, 'true'), (6.101, 'unknown')]:
            f = setup()
            hit(f, 1, -149)
            hit(f, 2, -1)
            self.assertEqual(end(f, counter_time=t)['k_test'], state)
        for kind in ('gap', 'section', 'overlap', 'width', 'order', 'reused'):
            f = setup()
            hit(f, 2, -159)
            hit(f, 1, -7)
            start = f.add(6, *action(4, 2))
            self.assertEqual(f.observer.summary()['pending'], start)
            if kind == 'gap':
                j = f.add(15, gap=True)
            elif kind == 'section':
                f.section += 1
                j = f.add(6)
            elif kind == 'overlap':
                j = f.add(6, *action(5, 3))
            elif kind == 'width':
                j = f.add(6, 0x041e, b'')
            elif kind == 'reused':
                j = f.add(6, 0x03f3, spawn(2))
            else:
                j = f.add(6, *unit(3, 11))
            self.assertEqual(f.observer.rows[j]['result']['k_test'], 'withheld')
            self.assertNotIn('result', f.observer.rows[start])

    def test_do_not_seek_later_right_answers_or_ignore_duplicate_assists(self):
        f = setup()
        hit(f, 2, -151)
        f.add(6, *action(4, 2))
        j = f.add(6, *unit(5, 42))
        f.add(6, *unit(4, 42))
        f.add(6, *unit(2, 41))
        self.assertEqual(f.observer.rows[j]['result']['k_test'], 'withheld')
        f = setup()
        hit(f, 2, -151)
        f.add(6, *action(4, 2))
        for spec in [(4, 42), (2, 41), (3, 11)]:
            f.add(6, *unit(*spec))
        j = f.add(6, *unit(3, 11))
        r = f.observer.rows[j]['result']
        self.assertEqual(r['k_test'], 'true')
        self.assertEqual(r['assist_status'], 'withheld')

    def test_selection_input_is_not_a_success_and_unknown_does_not_equal_zero(self):
        f = setup()
        prior = f.add(5, *play(2, 4, choice=2))
        hit(f, 2, -151)
        case = opening(f, end(f)['opening'])
        self.assertEqual(case['inputs'][0]['selector']['seq'], prior)
        self.assertIsNone(case['inputs'][0]['selector']['cast'])
        self.assertIsNone(case['inputs'][0]['selector']['ready'])
        f = setup()
        hit(f, 2, -151, t=5.99)
        r = end(f)
        self.assertEqual(r['k_test'], 'unknown')
        self.assertIsNone(opening(f, r['opening'])['candidate'])

    def test_incomplete_or_excessive_stamp_stays_bounded(self):
        f = setup()
        for _ in range(LIMIT + 2):
            hit(f, 2, -1)
        i = f.add(6, *action(4, 2))
        self.assertIn('overflow', opening(f, i)['reasons'])
        self.assertEqual(len(opening(f, i)['inputs']), LIMIT)
        self.assertIsNone(opening(f, i)['candidate'])
        self.assertEqual(f.observer.summary()['pending'], i)

    def test_repeated_sender_not_multiple_and_next_action_does_not_mutate_prefix(self):
        f = setup()
        for _ in range(3):
            hit(f, 1, -60)
        first = f.add(6, *action(4, 1))
        f.add(6, *unit(4, 42))
        f.add(6, *unit(1, 41))
        second = f.add(6, *action(5, 2))
        self.assertFalse(opening(f, first)['multiple'])
        self.assertEqual(f.observer.rows[second]['result']['stop'], 'overlap')
        self.assertEqual(f.observer.rows[second]['result']['k_test'], 'true')
        self.assertEqual(f.observer.rows[second]['result']['assist_status'], 'withheld')
        self.assertEqual(opening(f, second)['inputs'], [])
        self.assertEqual(f.observer.summary()['pending'], second)

    def test_record_horizon_cannot_skip_a_second_later_tick(self):
        f = setup()
        hit(f, 2, -151)
        f.add(6, *action(4, 2))
        f.add(6.01, *unit(4, 42))
        j = f.add(6.02, *unit(2, 41))
        r = f.observer.rows[j]['result']
        self.assertEqual([(v['player'], v['kind']) for v in r['counters']], [('P4', 'D')])
        self.assertEqual((r['k_test'], r['pair_status']), ('unknown', 'unknown'))

    def test_single_stamp_first_binding_or_bad_width_is_held(self):
        f = setup()
        f.add(6, *entity())
        hit(f, 33, -300)
        row = end(f)
        self.assertIn('cross_same_stamp', opening(f, row['opening'])['reasons'])
        f = setup()
        hit(f, 2, -300)
        f.add(6, 0x041e, b'')
        row = end(f)
        self.assertIn('width', opening(f, row['opening'])['reasons'])
        self.assertEqual(row['k_test'], 'withheld')

    def test_selector_context_checks_binding_and_retains_opcode_order(self):
        f = setup()
        f.add(6, *play(2, 4))
        hit(f, 2, -151)
        a = opening(f, end(f)['opening'])['inputs'][0]['selector']
        self.assertEqual(a['form'], '0415')
        self.assertTrue(a['same_receiver'])
        self.assertTrue(a['same_time'])
        f = setup()
        f.add(5, *play(2, 889))
        hit(f, 2, -151)
        b = opening(f, end(f)['opening'])['inputs'][0]['selector']
        self.assertIsNone(b['same_receiver'])
        self.assertFalse(b['same_time'])
        f = setup()
        f.add(4, 0x0416, payload('IfffB', 2, 2.0, 2.0, 2.0, 2, size=22))
        hit(f, 2, -151)
        c = opening(f, end(f)['opening'])['inputs'][0]['selector']
        self.assertIsNone(c['same_receiver'])
        self.assertEqual(c['form'], '0416')
        self.assertIsNone(c['cast'])
