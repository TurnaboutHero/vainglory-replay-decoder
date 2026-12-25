"""Artificial compact tags and exact-order counterexamples."""
import math
import struct
import unittest

from tests.test_native_roster import packet
from tests.test_combat_evidence import track, unit, player, play, signed, action, ref
from vg.analysis.record_fields import layout, wire_fields


def tag(data, key):
    p = bytearray(data)
    p[10 + (745 if len(p) > 500 else 116)] = key
    return bytes(p)


def units():
    return tag(player(), 0) + tag(unit(), 23) + tag(unit(actor=9), 46)


def shot(t=1, a=0, b=0, c=23):
    return packet(0x40d, struct.pack('>IIfHBBB5x', 3, 4, 1., 2, a, b, c), t)


def vector_shot(t=1, x=2.):
    return packet(0x40e, struct.pack('>II4fHBB2x', 3, 4, x, 0., 1., 20., 2, 0, 0), t)


class CompactChecks(unittest.TestCase):
    def test_opaque_suffix_and_identifier_namespaces(self):
        for op, width, prefix in ((0x40d, 22, 17), (0x40e, 30, 28), (0x40f, 46, 44), (0x410, 22, 17)):
            fields = wire_fields((op, width), combat=True)
            self.assertEqual(fields[0].encoding, 'pair_key')
            if op != 0x410:
                self.assertEqual(fields[1].encoding, 'projectile')
                self.assertEqual(fields[-1].encoding, 'tag')
            self.assertEqual(layout(op, width, combat=True)['unparsed'], [[prefix, width]])
            self.assertFalse(wire_fields((op, width-1), combat=True))
            self.assertEqual(len(wire_fields((op, width), progression=True)), 1)

    def test_pair_checks_have_direction_order_and_an_independent_abstention(self):
        a = track(units() + play() + shot() + shot(c=46) + play() + shot())
        first = a.rows[4]['projectile']
        self.assertEqual(first['spawns'], [0, 0, 1])
        self.assertEqual(first['play_source'], 3)
        self.assertTrue(first['equal'])
        self.assertFalse(a.rows[5]['projectile']['equal'])
        self.assertIsNone(a.rows[7]['projectile']['equal'])
        self.assertEqual(a.counts['shot.pair_checks'], 2)
        self.assertEqual(a.counts['shot.pair_equal'], 1)
        rev = track(units() + play(actor=8, other=7) + shot())
        self.assertEqual(rev.counts['shot.reverse'], 1)
        self.assertEqual(rev.counts['shot.pair_checks'], 0)
        self.assertEqual(track(units() + shot() + play()).counts['shot.pair_checks'], 0)
        self.assertEqual(track(units() + play() + shot(2)).counts['shot.pair_checks'], 0)

    def test_vector_match_exact_and_no_choice_between_plays(self):
        p = play(vector=True)
        a = track(units() + p + vector_shot() + vector_shot(x=2-2**-23) +
                  vector_shot(x=math.inf) + p + vector_shot())
        self.assertTrue(a.rows[4]['projectile']['equal'])
        self.assertFalse(a.rows[5]['projectile']['equal'])
        self.assertIsNone(a.rows[6]['projectile']['equal'])
        self.assertIsNone(a.rows[8]['projectile']['equal'])
        self.assertEqual(a.counts['vector_shot.checks'], 2)
        self.assertEqual(a.counts['vector_shot.rotated_equal'], 0)

    def test_no_tag_reuse_or_cross_interval_fallback(self):
        for prefix in [ref(0x40b, 8), tag(unit(1, actor=10), 23),
                       ref(0x40b, 8) + tag(unit(1, actor=10), 23)]:
            self.assertEqual(track(units() + prefix + shot()).counts['shot.linked'], 0)
        self.assertEqual(track(units() + shot(a=255)).counts['shot.linked'], 0)
        self.assertEqual(track(units(), shot()).counts['shot.linked'], 0)
        self.assertEqual(track(units() + shot(), gaps={3}).counts['shot.linked'], 0)

    def test_challenge_can_reject_an_impact_even_with_two_later_choices(self):
        s = units() + shot(b=46)
        m = signed(actor=8, source=9)
        a = track(s + m + signed(actor=8, source=7))
        self.assertEqual(a.rows[4]['challenge']['from'], 3)
        self.assertFalse(a.rows[4]['challenge']['first_equal'])
        self.assertTrue(a.rows[4]['challenge']['second_equal'])
        self.assertNotIn('challenge', a.rows[5])
        self.assertEqual(a.counts['challenge.checks'], 1)
        for barrier in (shot(), action(actor=8), ref(0x40b), ref(0x432, 8, 22),
                        ref(0x41e, 8, 12), ref(0x40d, size=19), signed(value=math.nan, actor=8)):
            self.assertEqual(track(s + barrier + m).counts['challenge.checks'], 0)
        self.assertIsNone(a.summary()['impact_assignment'])
        self.assertEqual(track(s + m, retain=False).counts, track(s + m).counts)
