import json
import unittest

from tests.test_encounter_windows import entity
from tests.test_event_witnesses import Feed, payload, shot, signed, action
from vg.analysis.launch_evidence import LaunchChecks


def start():
    f = Feed(observer=LaunchChecks)
    for key in (11, 12, 13, 14):
        f.add(1, *entity(key, key))
    return f


def open_pair(f, time=2, who=11, target=4, scalar=80):
    return f.add(time, *shot(who, who, target, scalar, kind=79))


def receive(f, time=2.2, who=11, target=4, value=-40, code=5):
    n = f.add(time, *signed(target, who, value, code))
    return f.observer.rows[n]['launch_check']


class LaunchTests(unittest.TestCase):
    def test_receiver_forecast_frozen_before_new_input(self):
        f = start()
        a = open_pair(f)
        first = receive(f)
        self.assertEqual(first['receiver_test'], 'true')
        self.assertEqual(first['scale_test'], 'unknown')
        i = open_pair(f, 3, who=12, scalar=200)
        row = f.observer.rows[i]['launch']
        self.assertEqual(row['prior_launch'], a)
        self.assertEqual(row['expected'], 100)
        self.assertTrue(row['other_source'])
        self.assertTrue(row['changed_operand'])
        self.assertEqual(row['receiver_player'], 'P4')
        saved = json.dumps(row)
        result = receive(f, 3.2, who=12, value=-100)
        self.assertEqual(result['scale_test'], 'true')
        self.assertTrue(result['exact'])
        self.assertEqual(result['carry_test'], 'false')
        self.assertEqual(result['raw_test'], 'false')
        self.assertEqual(result['swap_test'], 'false')
        self.assertEqual(result['wrong_scale_test'], 'unknown')
        self.assertEqual(saved, json.dumps(f.observer.rows[i]['launch']))
        self.assertIsNone(f.observer.summary()['applied_damage'])

    def test_wrong_peer_or_sign_is_not_replaced_with_later_agreement(self):
        for target, value in [(5, -40), (4, 40), (4, 0), (4, -12)]:
            f = start()
            open_pair(f)
            receive(f)
            open_pair(f, 3)
            result = receive(f, 3.1, target=target, value=value)
            self.assertEqual(result['scale_test'], 'false')
            self.assertEqual(result['receiver_test'], 'true' if target == 4 else 'false')
            j = f.add(3.2, *signed(4, 11, -40))
            self.assertNotIn(j, f.observer.rows)

    def test_direction_control_and_competing_sender(self):
        f = start()
        open_pair(f)
        f.add(2.1, *signed(4, 12, -17))
        result = receive(f)
        self.assertEqual(result['first_incoming'], 'false')
        self.assertEqual(result['receiver_test'], 'true')
        other = open_pair(f, 3, who=12, target=5, scalar=30)
        receive(f, 3.2, who=12, target=5, value=-10)
        i = open_pair(f, 4)
        self.assertEqual(f.observer.rows[i]['launch']['control_launch'], other)
        self.assertEqual(receive(f, 4.5)['wrong_scale_test'], 'false')

    def test_same_stamp_has_order_but_is_not_scored_or_learned(self):
        f = start()
        open_pair(f)
        tie = receive(f, 2)
        self.assertEqual(tie['stop'], 'simultaneous')
        self.assertEqual(tie['receiver_test'], 'withheld')
        i = open_pair(f, 3)
        self.assertIsNone(f.observer.rows[i]['launch']['expected'])
        receive(f, 3.2)
        i = open_pair(f, 3.2)
        self.assertIsNone(f.observer.rows[i]['launch']['expected'])

    def test_right_edge_left_edge_and_never_claim_environment_damage(self):
        f = start()
        open_pair(f)
        r = receive(f, 4)
        self.assertEqual(r['receiver_test'], 'true')
        i = open_pair(f, 9)
        self.assertEqual(f.observer.rows[i]['launch']['expected'], 40)
        late = f.add(11.1, *signed(4, 11, -40))
        self.assertIn('timeout', [s['reason'] for s in f.observer.rows[late]['launch_stops']])
        self.assertNotIn('launch_check', f.observer.rows[late])
        j = open_pair(f, 12)
        self.assertIsNone(f.observer.rows[j]['launch']['prior_launch'])
        self.assertEqual(f.observer.summary()['pending'], 1)

    def test_block_overlap_gap_reused_tags_respawn_unknown_and_malformed(self):
        for kind in ('overlap', 'gap', 'lifetime', 'duplicate_tag', 'width', 'section'):
            f = start()
            open_pair(f)
            if kind == 'overlap':
                j = open_pair(f, 2.1)
            elif kind == 'gap':
                j = f.add(2.1, gap=True)
            elif kind == 'lifetime':
                j = f.add(2.1, *action(4, 2))
            elif kind == 'duplicate_tag':
                j = f.add(2.1, *entity(15, 11))
            elif kind == 'width':
                j = f.add(2.1, 0x041e, b'')
            else:
                f.section += 1
                j = f.add(2.1)
            self.assertEqual(f.observer.rows[j]['launch_stops'][0]['reason'], kind)
            k = f.add(2.2, *signed(4, 11, -40))
            self.assertNotIn(k, f.observer.rows)

    def test_unbound_unknown_scalar_and_hero_launch_are_separate(self):
        f = start()
        for spec in [shot(2, 2, 4, 20, kind=79), shot(11, 11, 4, 10, kind=93),
                     shot(11, 11, 4, float('nan'), kind=79),
                     shot(11, 11, 11, 30, kind=79), shot(11, 11, 20, 10, kind=79)]:
            i = f.add(2, *spec)
            self.assertNotIn('launch', f.observer.rows.get(i, {}))
        f = start()
        open_pair(f)
        r = receive(f, target=40)
        self.assertEqual(r['receiver_test'], 'withheld')
        f = start()
        open_pair(f)
        r = receive(f, value=float('nan'))
        self.assertEqual(r['stop'], 'nonfinite')
        json.dumps(f.observer.rows, allow_nan=False)

    def test_scalar_control_does_not_cross_a_destroy_or_leave_an_eof_guess(self):
        f = start()
        open_pair(f)
        receive(f)
        f.add(3, 0x040b, payload('I', 4, size=6))
        j = open_pair(f, 4, target=5)
        row = f.observer.rows[j]['launch']
        self.assertIsNone(row['control_launch'])
        self.assertIsNone(row['expected'])
        self.assertNotIn('launch_check', f.observer.rows[j])

    def test_other_live_proposal_is_a_frozen_control_and_binary32_is_separate(self):
        f = start()
        open_pair(f, scalar=3)
        receive(f, value=-1)
        a = open_pair(f, 3, who=12, target=5)
        b = open_pair(f, 3, who=13, target=4, scalar=10)
        self.assertEqual(f.observer.rows[b]['launch']['concurrent_launch'], a)
        result = receive(f, 3.5, who=13, target=4, value=-10/3)
        self.assertTrue(result['exact32'])
        self.assertFalse(result['exact'])
        self.assertEqual(result['concurrent_test'], 'false')
        self.assertEqual(result['scale_test'], 'true')
