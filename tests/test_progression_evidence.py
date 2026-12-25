"""Synthetic controls for two fixed, independent checkpoint hypotheses."""

import json
import struct
import unittest

from tests.test_native_roster import packet, spawn
from tests.test_native_stats import attribute, resource
from vg.analysis.record_progression import Progression
from vg.analysis.progression_evidence import ProgressionEvidence
from vg.core.vgr_records import iter_records


def hero(t=0, *, actor=7, xp=0, level=1, required=10, slots=(0, 3, 8), ranks=(0, 0, 0),
         width=None, loop=1, gate=0, team=1, definition=243):
    p = bytearray(spawn(actor, definition=definition, time=t, extra=4)[10:])
    p[15] = team
    struct.pack_into('>f', p, 294, level)
    struct.pack_into('>ffI', p, 318, xp, required, gate)
    struct.pack_into('>6I', p, 554, *slots, *ranks)
    struct.pack_into('>I', p, 705, loop)
    return packet(0x03f3, p[:width or (750 if t == 0 else 746)], t)


def grant(t, slot=8, actor=7, op=0x043a):
    return packet(op, struct.pack('>II6s', actor, slot, b'opaque'), t)


def close(t):
    return packet(0xffff, b'', t)


def step(t, x=1.0, actor=7, mode=0):
    return resource(t, x, index=8, entity=actor, mode=mode)


def run(*parts, players=None, gaps=()):
    players = players or {7: 'P1'}
    trace = Progression(players)
    evidence = ProgressionEvidence(players)
    i = 0
    for section, part in enumerate(parts):
        for r in iter_records(part):
            if i in gaps:
                trace.stop_all(i, 'record_gap')
            trace.observe(i, r)
            evidence.observe(i, section, r, trace.trace.get(i, ()), gap=i in gaps)
            i += 1
    return evidence


class TimingTests(unittest.TestCase):
    def test_prediction_rounding_does_not_reset_after_a_check(self):
        # Each single-precision addition ties and rounds down. The alternate
        # carries both half-ULPs until projection at a later observation.
        a = hero(xp=1) + step(1, 2**-24) + step(2, 2**-24)
        b = hero(3, xp=1 + 2**-23) + step(4, 2**-24)
        c = hero(5, xp=1 + 2**-22) + close(6)
        x = run(a, b, c)
        self.assertEqual(x.seek(3)['profile'], 'unobserved')
        self.assertEqual(x.seek(4, before=True)['profile'], 'unobserved')
        self.assertEqual(x.seek(4)['profile'], 'wide_tick')
        self.assertEqual(x.rows[4]['checks'][0]['xp']['matches'], [False, True])
        self.assertEqual(x.rows[6]['checks'][0]['xp']['step'], [1, 1, 10])
        self.assertEqual(x.summary()['counts']['prior_xp_equal'], 1)
        self.assertEqual(x.summary()['counts']['prior_xp_checks'], 1)
        self.assertIsNone(x.summary()['producer_build'])

    def test_equal_time_action_and_late_grant_do_not_change_earlier_receipt(self):
        prefix = (hero() + step(1, 2))
        b = hero(2, xp=3, ranks=(0, 0, 1)) + step(2) + grant(2)
        x = run(prefix, b + close(3))
        self.assertEqual(x.rows[4]['skill']['column'], 2)
        self.assertEqual(x.rows[4]['skill']['selector'], 8)
        self.assertNotIn('checks', x.rows[2])
        self.assertEqual(x.seek(4)['profile'], 'unobserved')
        row = x.rows[5]['checks'][0]
        self.assertEqual((row['source'], row['through']), (2, 4))
        self.assertEqual(row['xp']['matches'], [False, True])
        self.assertEqual(row['ranks']['matches'], [False, True])
        self.assertEqual(x.summary()['xp_profile'], 'wide_tick')
        self.assertEqual(x.summary()['counts'].get('prior_rank_checks', 0), 0)
        y = run(prefix, b)
        self.assertEqual(y.summary()['pending_snapshots'], 1)
        self.assertEqual(y.seek(4), x.seek(4))
        self.assertIsNone(y.rows.get(5))
        self.assertNotIn('opaque', json.dumps(x.rows))

    def test_tick_is_section_local_and_ambiguity_is_preserved(self):
        x = run(hero(), hero(2), step(2) + hero(3, xp=1) + close(4))
        self.assertEqual(x.rows[2]['checks'][0]['through'], 1)
        self.assertEqual(x.summary()['xp_profile'], 'ambiguous')
        self.assertEqual(x.summary()['counts']['xp_checks'], 2)

    def test_do_not_switch_profiles_when_later_observation_favors_the_other(self):
        x = run(hero(), hero(1) + step(1), hero(2, xp=2) + step(2),
                hero(3, xp=2) + close(4))
        self.assertEqual(x.seek(3)['profile'], 'step32')
        self.assertEqual(x.seek(5)['profile'], 'contradiction')
        self.assertEqual(x.summary()['xp_profile'], 'contradiction')
        self.assertEqual(x.summary()['counts']['prior_xp_checks'], 1)
        self.assertEqual(x.summary()['counts'].get('prior_xp_equal', 0), 0)
        self.assertTrue(x.rows[5]['review'])

    def test_same_tick_cannot_train_and_score_a_different_actor(self):
        a = hero() + hero(actor=8)
        b = hero(1) + hero(1, actor=8, xp=1) + step(1) + step(1, actor=8)
        x = run(a, b + close(2), players={7: 'P1', 8: 'P2'})
        self.assertEqual(len(x.rows[6]['checks']), 2)
        self.assertEqual(x.summary()['xp_profile'], 'contradiction')
        self.assertEqual(x.summary()['counts'].get('prior_xp_checks', 0), 0)

    def test_level_and_threshold_compare_all_three_fields_before_or_after(self):
        x = run(hero(xp=9), hero(1, level=2, xp=2, required=17) + step(1, 3)
                + packet(0x0434, struct.pack('>II6x', 7, 1), 1)
                + attribute(1, 17, index=39, mode=1) + close(2))
        v = x.rows[5]['checks'][0]['xp']
        self.assertEqual(v['wide_tick'], [2, 2, 17])
        self.assertEqual(v['matches'], [False, True])
        y = run(hero() + step(1, -1) + step(2, 5, mode=1), hero(3, xp=5) + close(4))
        self.assertEqual(y.summary()['xp_profile'], 'ambiguous')

    def test_counterexample_cannot_confirm_a_rank_or_an_xp_rule(self):
        x = run(hero(), hero(1, xp=2, ranks=(1, 0, 0)) + close(2))
        self.assertEqual(x.summary()['xp_profile'], 'contradiction')
        self.assertEqual(x.summary()['rank_profile'], 'contradiction')
        self.assertEqual(x.rows[2]['checks'][0]['ranks']['matches'], [False, False])
        self.assertTrue(x.rows[2]['review'])

    def test_missing_or_invalid_data_cannot_select_a_profile(self):
        for bad in (hero(1, width=747), hero(1, width=750), hero(1, loop=2),
                    hero(1, gate=1), step(1, float('nan')), attribute(1, index=39, layer=1),
                    packet(0x040b, struct.pack('>I2x', 7), 1)):
            x = run(hero(), bad, hero(2) + close(3))
            self.assertEqual(x.summary()['xp_profile'], 'unsupported')
            self.assertEqual(x.summary()['counts'].get('prior_xp_checks', 0), 0)
        x = run(hero(), hero(1) + close(10), gaps={2})
        self.assertEqual(x.summary()['xp_profile'], 'unsupported')
        self.assertFalse(x.rows[2].get('checks'))
        self.assertIn('record_gap', json.dumps(x.rows))
        self.assertEqual(x.seek(2, before=True)['skills'], {})
        self.assertEqual(x.seek(2, before=True)['profile'], 'unsupported')

    def test_block_prior_does_not_depend_on_skill_stop(self):
        x = run(hero() + grant(1, slot=9), hero(2) + close(3))
        self.assertEqual(x.rows[3]['prior_profile'], 'unobserved')
        self.assertNotIn('ranks', x.rows[3]['checks'][0])

    def test_open_or_absent_actor_has_an_explicit_denominator(self):
        x = run(hero() + hero(actor=8), hero(1) + close(2), players={7: 'P1', 8: 'P2'})
        self.assertEqual(x.summary()['missing_latest_snapshots'], 1)
        self.assertEqual(x.summary()['expected_players'], 2)
        x = run(hero() + hero(actor=8), hero(1), hero(2), players={7: 'P1', 8: 'P2'})
        self.assertEqual(x.summary()['stop'], 'incomplete_previous_section')
        self.assertFalse(x.rows[3].get('checks'))


class RankTests(unittest.TestCase):
    def test_multi_grant_and_nonzero_seed_do_not_identify_ui_slots(self):
        x = run(hero(ranks=(1, 0, 0)) + grant(1, 3) + grant(1, 3) + grant(1, 8),
                hero(2, ranks=(1, 2, 1)) + close(3) + grant(4, 8))
        self.assertEqual(x.rows[5]['checks'][0]['ranks']['step'], [1, 2, 1])
        self.assertEqual(x.rows[5]['checks'][0]['ranks']['matches'], [True, True])
        self.assertEqual(x.seek(3)['skills']['P1']['observed'], [1, 0, 0])
        self.assertEqual(x.seek(3)['skills']['P1']['source'], 0)
        self.assertEqual(x.seek(4)['skills']['P1']['source'], 4)
        self.assertEqual(x.summary()['pending_grants'], 1)
        self.assertEqual(x.summary()['counts']['grants'], 4)
        self.assertFalse(x.summary()['application_verified'])

    def test_grant_coverage_depends_on_the_hypothesis_and_cannot_be_double_counted(self):
        prefix = hero()
        tail = hero(1) + grant(1) + close(2)
        a = run(prefix, tail)
        self.assertEqual(a.summary()['pending_grants'], 1)
        self.assertEqual(a.rows[3]['checks'][0]['ranks']['step_sources'], [])
        self.assertEqual(a.rows[3]['checks'][0]['ranks']['wide_tick_sources'], [2])
        b = run(prefix, tail, hero(3, ranks=(0, 0, 1)) + close(4))
        self.assertEqual(b.summary()['pending_grants'], 0)
        self.assertEqual(b.rows[5]['checks'][0]['ranks']['step_sources'], [2])
        self.assertEqual(b.rows[5]['checks'][0]['ranks']['wide_tick_sources'], [])

    def test_absent_checkpoint_cannot_be_bridged(self):
        x = run(hero(), close(1), hero(2) + close(3))
        self.assertEqual(x.summary()['stop'], 'incomplete_previous_section')
        self.assertEqual(x.summary()['pending_snapshots'], 0)

    def test_same_tag_outside_roster_is_not_a_grant_to_the_player(self):
        x = run(hero() + grant(1, 8, 99), hero(2) + close(3))
        self.assertNotIn(1, x.rows)
        self.assertEqual(x.summary()['counts'].get('grants', 0), 0)

    def test_conflicts_missing_seed_and_unproven_variants_withhold_rank_model(self):
        for invalid in (hero(1, slots=(0, 3, 3)), hero(1, slots=(0, 3, 4)),
                        hero(1, ranks=(0, 8, 0)), grant(1, 2), grant(1, op=0x043b),
                        packet(0x043a, bytes(3), 1), packet(0x043a, struct.pack('>II', 7, 8), 1)):
            x = run(hero(), invalid, hero(2) + close(3))
            self.assertEqual(x.summary()['rank_profile'], 'unsupported')
        self.assertEqual(run(grant(0) + hero()).summary()['rank_profile'], 'unsupported')
        self.assertEqual(run(hero(ranks=(7, 0, 0)) + grant(1, 0)).summary()['rank_profile'], 'unsupported')

    def test_rank_contradiction_is_separate_from_xp(self):
        x = run(hero(), hero(1) + step(1),
                hero(2, xp=1, ranks=(0, 1, 0)) + grant(2, 3) + close(3))
        self.assertEqual(x.summary()['xp_profile'], 'step32')
        self.assertEqual(x.summary()['rank_profile'], 'wide_tick')
        self.assertTrue(x.rows[5]['review'])
        self.assertEqual(x.summary()['joint_profile'], 'contradiction')
        self.assertEqual(x.summary()['counts']['prior_rank_checks'], 1)
        self.assertEqual(x.summary()['counts'].get('prior_rank_equal', 0), 0)
