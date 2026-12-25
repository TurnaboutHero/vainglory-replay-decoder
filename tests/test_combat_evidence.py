"""Prefix-only tests. All operands and identities are synthetic."""
import math
import struct
import unittest

from tests.test_native_roster import packet, spawn
from tests.test_native_stats import attribute, resource
from tests.test_progression_evidence import hero, grant, close
from vg.analysis.combat_evidence import CombatEvidence
from vg.core.vgr_records import iter_records


def unit(t=0, hp=8., actor=8, control=21., team=2, definition=91, extra=0):
    p = bytearray(spawn(actor, definition, opcode=0x3f2, extra=extra)[10:])
    struct.pack_into('>ff', p, 36, hp, control)
    p[121] = team
    return packet(0x3f2, p, t)


def player(t=0, hp=10., r4=0., r5=0., base=30., **kw):
    p = bytearray(hero(t, **kw)[10:])
    struct.pack_into('>ff', p, 42, hp, base)
    struct.pack_into('>3f', p, 338, r4, r4, r5)
    return packet(0x3f3, p, t)


def signed(t=1, value=-12., actor=7, source=8):
    return packet(0x41e, struct.pack('>IIf10x', actor, source, value), t)


def action(t=1, actor=7, source=8):
    return packet(0x430, struct.pack('>II6x', actor, source), t)


def ref(op, actor=7, size=6, t=1):
    return packet(op, struct.pack('>I', actor) + bytes(size-4), t)


def play(t=1, index=8, vector=False, actor=7, other=8):
    if vector:
        return packet(0x416, struct.pack('>IfffB5x', actor, 2., 0., 1., index), t)
    return packet(0x415, struct.pack('>IIB5x', actor, other, index), t)


def track(*parts, gaps=(), retain=True, unavailable=None, players=None):
    model = CombatEvidence({7: 'P1'} if players is None else players, identities={'P1': (243, 1)},
                           retain=retain, unavailable=unavailable)
    i = 0
    for section, data in enumerate(parts):
        for r in iter_records(data):
            model.observe(i, section, r, gap=i in gaps)
            i += 1
    return model


class CombatPredictions(unittest.TestCase):
    def test_last_hit_control_is_distinct_from_the_locked_zero_source(self):
        stream = player() + unit() + unit(actor=9) + signed() + signed(source=9)
        short = track(stream)
        e = track(stream + action() + action(source=9))
        self.assertEqual(e.rows[3], short.rows[3])
        self.assertEqual(e.rows[3]['crossing']['source_spawn'], 1)
        self.assertEqual(e.rows[5]['source_check']['crossing'], 3)
        self.assertTrue(e.rows[5]['source_check']['equal'])
        self.assertFalse(e.rows[5]['source_check']['last_equal'])
        self.assertNotIn('source_check', e.rows[6])
        self.assertEqual(e.counts['hero.forecasts'], 1)
        self.assertEqual(e.counts['hero.death_rows'], 2)
        self.assertEqual(e.counts['hero.source_checks'], 1)
        self.assertEqual(short.summary()['unpaired']['hero'], 1)
        self.assertEqual(e.summary()['unpaired']['hero'], 0)
        self.assertIsNone(e.summary()['kill_credit'])
        self.assertEqual(e.seek(3, before=True)['P1']['value'][0], 10.)
        self.assertEqual(e.seek(3)['P1']['value'][0], 0.)
        self.assertEqual(e.seek(4)['P1']['at'], 4)
        self.assertFalse(e.rows[4]['step']['changed'])

    def test_wrong_source_delayed_comparison_and_unmatched_are_visible(self):
        seq = player() + unit() + unit(actor=9) + signed()
        e = track(seq + signed(source=9) + action(2, source=9))
        check = e.rows[5]['source_check']
        self.assertFalse(check['equal'])
        self.assertTrue(check['last_equal'])
        self.assertFalse(check['same_time'])
        self.assertTrue(e.rows[5]['review'])
        self.assertEqual(e.counts['hero.source_equal'], 0)
        for s in [player() + signed() + unit(1), player() + unit() + signed(source=0),
                  player() + unit() + signed(source=0xffffffff), seq + ref(0x40b, 8),
                  seq + unit(1), seq + ref(0x432, size=22), seq + ref(0x40b),
                  seq + resource(1, 20, index=0, mode=1)]:
            with self.subTest(size=len(s)):
                self.assertEqual(track(s + action()).counts['hero.source_checks'], 0)
        self.assertEqual(track(seq, player(2) + action(2)).counts['hero.source_checks'], 0)

    def test_protection_control_direct_writes_revive_and_independent_observation(self):
        a = (player(r4=4, r5=8) + unit() + signed(value=-10) +
             resource(1, 1, index=5) + resource(1, 0, index=4, mode=1))
        e = track(a, player(2, hp=7., r5=6.))
        c = e.rows[5]['check']
        self.assertTrue(c['equal'])
        self.assertFalse(c['unchanged_equal'])
        self.assertFalse(c['plain_equal'])
        self.assertEqual(c['from'], 0)
        self.assertEqual(e.counts['hero.protected_checks'], 1)
        self.assertEqual(e.seek(5, before=True), {})
        self.assertEqual(e.seek(5)['P1']['at'], 5)
        wrong = track(a, player(2, hp=6., r5=6.), player(3, hp=6., r5=6.))
        self.assertTrue(wrong.rows[5]['review'])
        self.assertFalse(wrong.rows[5]['check']['equal'])
        self.assertTrue(wrong.rows[6]['check']['equal'])
        self.assertEqual(wrong.counts['hero.checks'], 2)
        z = track(player() + action() + signed() + action() + ref(0x432, size=22), player(2, hp=30))
        self.assertEqual(z.seek(1)['P1']['value'][0], 10.)
        self.assertTrue(z.rows[5]['check']['equal'])
        self.assertEqual(z.counts['hero.respawn_checks'], 1)

    def test_negative_only_other_entity_and_adjacent_control(self):
        seq = player() + unit(extra=4) + signed(actor=8, source=7, value=-3)
        e = track(seq, unit(2, 5))
        self.assertTrue(e.rows[3]['check']['equal'])
        self.assertFalse(e.rows[3]['check']['control_equal'])
        self.assertEqual(e.counts['entity.checks'], 1)
        self.assertEqual(track(unit(), unit(1)).counts['entity.checks'], 0)
        for other in (unit(2, 5, team=1), unit(2, 5, definition=93), unit(2, 5, extra=4)):
            self.assertNotIn('check', track(seq, other).rows[3])
        for invalid in (signed(actor=8, value=5), signed(actor=8, value=0),
                        resource(1, 5, index=4, entity=8), action(actor=8),
                        ref(0x40b, 8), ref(0x431, 8), ref(0x432, 8, 22)):
            self.assertEqual(track(seq + invalid, unit(2)).counts['entity.checks'], 0)
        q = track(seq + signed(actor=8, source=7) + action(actor=8, source=7))
        self.assertTrue(q.rows[4]['source_check']['equal'])
        self.assertEqual(q.counts['entity.source_checks'], 1)

    def test_barriers_and_invalid_layouts_are_not_repaired_from_the_future(self):
        for change in [attribute(1, 2, index=0), resource(1, 1, index=1), ref(0x434, size=14),
                       signed(1, math.inf), ref(0x41e, size=21), ref(0x41c, size=11),
                       ref(0x40b), packet(0x41e, b'', 1), player(1), unit(1, actor=7)]:
            e = track(player() + change, player(2))
            self.assertEqual(e.counts['hero.checks'], 0)
            self.assertFalse(e.seek(1))
        for bad in (player(gate=1), player(loop=0), player(team=2), player(hp=-1),
                    player(hp=math.nan), player(definition=7), player(width=746)):
            self.assertFalse(track(bad).seek(0))
        self.assertFalse(track(player(), players={}).seek(0))
        self.assertFalse(track(player(), unavailable='invalid_record_order').rows)
        e = track(player() + unit() + signed() + action(), player(2), gaps={3})
        self.assertEqual(e.counts['hero.source_checks'], 0)
        self.assertEqual(e.counts['hero.checks'], 0)
        self.assertFalse(e.seek(3))
        self.assertEqual(e.seek(4)['P1']['source'], 4)
        self.assertEqual(track(player(), close(1), player(2)).counts['hero.checks'], 0)
        self.assertEqual(track(player(), signed(1) + player(2)).counts['hero.checks'], 0)

    def test_selector_rank_is_prefix_evidence_and_never_confirms_cast(self):
        seq = (player() + unit() + play() + grant(1) + play(vector=True) +
               play(index=2) + grant(1, op=0x43b) + play() + play(actor=8))
        e = track(seq)
        self.assertEqual(e.rows[2]['play']['status'], 'zero')
        self.assertEqual(e.rows[2]['play']['second_spawn'], 1)
        self.assertEqual(e.rows[4]['play']['status'], 'positive')
        self.assertEqual(e.rows[4]['play']['rank'], 1)
        self.assertIsNone(e.rows[4]['play']['second_spawn'])
        self.assertEqual(e.rows[5]['play']['status'], 'outside')
        self.assertEqual(e.rows[7]['play']['status'], 'unavailable')
        self.assertEqual(e.rows[8]['play']['status'], 'nonhero')
        self.assertIsNone(e.summary()['cast_success'])
        self.assertEqual(e.counts['vector.rotated_positive'], 0)
        self.assertEqual(e.counts['target.rows'], 4)
        for barrier in (ref(0x41a, size=14), ref(0x41b, size=14), grant(1, slot=9)):
            self.assertEqual(track(player() + barrier + play()).rows[2]['play']['status'], 'unavailable')
        self.assertEqual(track(play() + player()).rows[0]['play']['status'], 'unresolved')

    def test_aggregate_only_counts_equal_and_no_history_retained(self):
        seq = (player() + unit() + signed() + action() + grant(1) + play(1),
               player(2, hp=0) + ref(0x432, size=22, t=2), player(3, hp=30))
        full, lean = track(*seq), track(*seq, retain=False)
        self.assertEqual(full.summary(), lean.summary())
        self.assertEqual(lean.rows, {})
        self.assertEqual(lean.seek(0), {})

    def test_directed_intervals_exclude_other_writers_and_shifted_source_control(self):
        e = track(player() + signed(value=25), player(2, hp=30) + signed(2, value=-5),
                  player(3, hp=25) + resource(3, 2, index=4) + signed(3, value=2),
                  player(4, hp=27, r4=2))
        self.assertEqual(e.counts['hero.positive_only_checks'], 1)
        self.assertEqual(e.counts['hero.positive_only_equal'], 1)
        self.assertEqual(e.counts['hero.positive_only_up'], 1)
        self.assertEqual(e.counts['hero.positive_only_cap'], 1)
        self.assertEqual(e.counts['hero.negative_only_down'], 1)
        stream = player() + unit() + unit(actor=9) + signed() + signed(actor=8, source=9)
        z = track(stream + action(actor=8, source=9))
        self.assertEqual(z.counts['entity.shifted_checks'], 1)
        self.assertEqual(z.counts['entity.shifted_equal'], 0)
        self.assertEqual(z.counts['entity.source_equal'], 1)

    def test_cross_section_barrier_for_too_short_operand_and_no_pending_at_eof(self):
        e = track(player() + unit() + signed() + packet(0x41e, b'', 1) + action(),
                  player(2, hp=0))
        self.assertFalse(e.seek(3))
        self.assertFalse(e.seek(4))
        self.assertEqual(e.counts['hero.source_checks'], 0)
        self.assertEqual(e.counts['hero.checks'], 0)
        self.assertEqual(e.summary()['unpaired']['hero'], 1)
