"""Synthetic death/source and independent ordered score observations."""
import unittest

from tests.test_combat_evidence import action, signed, unit
from tests.test_native_roster import packet
from tests.test_native_stats import attribute
from tests.test_score_evidence import death, expire, kill, r, run, seats


def prefix(source=20, stamp=1):
    return (seats()+unit(actor=20)+action(stamp, source=source)+death(stamp)
            +r(6, 8, 3, stamp))


class RouteTests(unittest.TestCase):
    def test_fixed_marker_both_directions_and_no_credit(self):
        for src, other, gain, loss in [(20, 8, 1, 0), (9, 9, 0, 1), (9, 10, 0, 0)]:
            data = prefix(src)
            pre = run(data)
            self.assertEqual(pre.rows[10]['marker']['player'], 'P2')
            z = run(data+kill(other))
            self.assertEqual(pre.rows[10], z.rows[10])
            self.assertTrue(pre.summary()['pending']['route'])
            a = z.rows[11]['route']
            self.assertEqual((a['action'], a['death'], a['marker']), (7, 8, 10))
            self.assertEqual(a['movement'], 'help' if gain else 'hurt' if loss else 'neither')
            self.assertEqual(z.counts['K.help'], gain)
            self.assertEqual(z.counts['K.hurt'], loss)
            self.assertEqual(z.counts['D.subject_equal'], 1)
            self.assertIsNone(z.summary()['kill_credit'])
            self.assertEqual(z.summary(), run(data+kill(other), retain=False).summary())

    def test_multiple_negative_sources_and_life_bounds(self):
        start = seats() + unit(actor=20)
        event = action(source=20)+death()+r(6, 8)+kill()
        for body, expected in [
            (signed(.5), 'P2'), (signed(.5)+signed(.5, source=9), None),
            (signed(.5)+signed(.6, source=9), 'P3'),
            (signed(.5)+packet(0x40b, b'\x00\x00\x00\x08\0\0', .8), None)]:
            z = run(start+body+event)
            e = next(v['action'] for v in z.rows.values() if 'action' in v)
            self.assertEqual(e['previous'], expected)
        z = run(start+signed(.5)+event)
        self.assertEqual(z.counts['K.earlier_equal'], 1)
        self.assertEqual(z.counts['K.nonhero.paired'], 1)
        self.assertEqual(z.counts['K.nonhero.raw'], 0)

    def test_unmatched_and_invalid_are_measured_without_searching(self):
        start = seats()+unit(actor=20)+action(source=20)
        for more in (r(6, 8)+kill(), attribute(1, index=42, entity=9)+r(10, 9)+r(6, 8)+kill(),
                     attribute(1, index=42)+r(6, 8)+kill(),
                     death()+r(6, 8, flag=0)+r(6, 8)+kill(),
                     death()+r(6, 11)+r(6, 8)+kill(),
                     death()+r(6, 8)+expire(1.02)+kill(t=1.05)):
            self.assertFalse(run(start+more).counts['K.paired'])
        z = run(prefix()+kill(9)+kill(8))
        self.assertEqual(z.counts['K.paired'], 1)
        self.assertFalse(z.counts['K.marker_equal'])
        self.assertEqual(z.counts['K.target'], 2)
        self.assertFalse(run(prefix()+kill(), gaps=(11,)).counts['K.paired'])
        self.assertFalse(run(prefix(), kill()).counts['K.paired'])
        self.assertFalse(run(prefix()+expire()).counts['K.paired'])
        self.assertEqual(run(prefix()+expire()).counts['marker.stop.limit'], 1)

    def test_distinct_stamps_physical_order_and_no_retarget(self):
        z = run(prefix()+kill(t=1.03))
        self.assertEqual(z.counts['K.later_route'], 1)
        self.assertEqual(z.counts['K.immediate'], 1)
        late = run(prefix()+kill(t=1.101))
        self.assertFalse(late.counts['K.paired'])
        z = run(prefix()+expire(1)+r(6, 9)+kill(9))
        self.assertEqual(z.counts['K.paired'], 1)
        self.assertEqual(z.counts['K.immediate'], 0)
        self.assertFalse(z.rows[13]['route']['marker_equal'])

    def test_action_stream_closes_competing_still_open_routes(self):
        z = run(prefix()+action(actor=11)+kill())
        self.assertFalse(z.counts['K.paired'])
        self.assertEqual(z.counts['marker.stop.overlap'], 1)
        self.assertFalse(run(prefix()+action()+kill()).counts['K.paired'])
        self.assertFalse(run(prefix()+packet(0x40b, b'\x00\x00\x00\x14\0\0', 1)+kill()).counts['K.paired'])
        self.assertFalse(run(prefix(123)+kill()).counts['K.paired'])
        self.assertFalse(run(seats()+unit(1, actor=20)+action(source=20)+death()+r(6, 8)+kill()).counts['K.paired'])

    def test_no_reuse_of_a_dead_prior_or_a_bad_marker(self):
        body = seats() + unit(actor=20) + signed(.5) + action(.6, actor=8, source=11)
        z = run(body + action(1, source=20)+death()+r(6, 9)+kill(9))
        self.assertIsNone(z.rows[9]['action']['previous'])
        for bad in (r(6, 8, flag=2), r(6, 8, value=float('nan')), r(6, 20)):
            z = run(seats()+action()+death()+bad+r(6, 8)+kill())
            self.assertFalse(z.counts['K.paired'])

    def test_prior_order_and_same_stamp_conflicts_only_affect_that_control(self):
        body = seats()+unit(actor=20)
        end = action(source=20)+death()+r(6, 8)+kill()
        for a, b in [(8, 9), (9, 8)]:
            z = run(body+signed(.5, source=a)+signed(.5, source=b)+end)
            self.assertEqual(z.counts['action.earlier_tie'], 1)
            self.assertEqual(z.counts['K.marker_equal'], 1)
            self.assertEqual(z.counts['K.earlier_checks'], 0)

    def test_an_earlier_gold_recipient_is_only_a_control(self):
        z = run(seats()+r(6, 9, 11, .4)+action()+death()+r(6, 8, 25)+kill())
        self.assertEqual(z.counts['K.stale_checks'], 1)
        self.assertFalse(z.counts['K.stale_equal'])
        self.assertEqual(z.counts['K.marked_on_stale'], 1)

    def test_nonhero_receiver_first_cs_unit_and_gold_control(self):
        start = seats()+unit(actor=20)+action(actor=20, source=8)
        for who in (8, 9):
            z = run(start + r(6, 8, flag=0) + r(14, who) + r(15, who))
            self.assertEqual(z.rows[9]['route']['raw_equal'], who == 8)
            self.assertEqual(z.counts['CS.source_checks'], 1)
            self.assertEqual(z.counts['CS.immediate_gold'], who == 8)
            self.assertEqual(z.counts['CS.match'], 1)
        z = run(start + expire() + r(14, 8, t=1.2))
        self.assertFalse(z.counts['CS.source_checks'])
        self.assertEqual(z.counts['unit.stop.limit'], 1)
        self.assertEqual(z.counts['CS.target'], 1)
