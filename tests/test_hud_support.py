"""Independent prefix and tick tests with hand-built alias-only observations."""

from copy import deepcopy
from itertools import product

from tests.test_hud_clock import HudCase, tick
from tests.test_native_stats import resource


class JointTests(HudCase):
    def compare(self, data, readings, second=1):
        from vg.decoder_v2.hud_support import compare_hud
        clock = self.make(self.data + data)
        before = deepcopy(readings)
        probe = compare_hud(clock, second, readings, context='post-seek')
        self.assertEqual(before, readings)
        self.assertFalse(probe['can_score_capture'])
        self.assertNotIn('best_time', probe)
        return probe['comparison']

    def test_individual_values_do_not_imply_one_simultaneous_state(self):
        rows = self.k(1.25) + self.k(1.5, 0, 1) + resource(1.75, 7, 14, entity=self.actor)
        q = self.compare(tick(1) + rows + tick(2), {'P1': {'kills': 1, 'minion_kills': 7}})
        self.assertEqual(q['cells']['P1'], {'kills': 'timing_sensitive', 'minion_kills': 'timing_sensitive'})
        self.assertEqual(q['rules']['nearest_even']['projected']['prefixes'], 0)
        self.assertEqual(q['rules']['nearest_even']['recording']['tick_ends'], 0)

    def test_one_intra_tick_prefix_is_not_a_tick_end(self):
        rows = tick(1) + self.k(1.25) + self.k(1.25, 0, 1) + tick(2)
        q = self.compare(rows, {'P1': {'kills': 1}})
        self.assertEqual(q['rules']['nearest_even']['projected'], {'prefixes': 1, 'tick_ends': 0})
        self.assertEqual(q['cells']['P1']['kills'], 'timing_sensitive')

    def test_joint_prefix_excludes_lower_tie_and_anywhere_does_not_retime(self):
        rows = self.k(1) + self.k(1, 0, 1) + tick(1.5) + tick(2) + self.k(2.5)
        q = self.compare(rows, {'P1': {'kills': 1}})
        self.assertEqual(q['rules']['nearest_even']['projected'], {'prefixes': 0, 'tick_ends': 0})
        self.assertEqual(q['rules']['nearest_even']['recording'], {'prefixes': 2, 'tick_ends': 1})
        self.assertEqual(q['cells']['P1']['kills'], 'left_edge')

    def test_balance_is_not_cumulative_and_rules_are_separate(self):
        rows = (resource(.5, 1.5, 6, entity=self.actor)
                + resource(.75, 12, 7, entity=self.actor) + tick(1) + tick(2))
        q = self.compare(rows, {'P1': {'gold_balance': 1}})
        self.assertEqual(q['cells']['P1']['gold_balance'], 'no_support')
        self.assertEqual(q['rules']['nearest_even']['projected']['tick_ends'], 0)
        self.assertEqual(q['rules']['half_up']['projected']['tick_ends'], 0)
        self.assertEqual(q['rules']['floor']['projected']['tick_ends'], 1)
        q = self.compare(resource(.5, 2.5, 6, entity=self.actor) + tick(1) + tick(2),
                         {'P1': {'gold_balance': 2}})
        self.assertEqual(q['cells']['P1']['gold_balance'], 'invariant')
        self.assertEqual(q['rules']['half_up']['projected']['tick_ends'], 0)
        self.assertEqual(q['rules']['nearest_even']['projected']['tick_ends'], 1)

    def test_uncovered_trajectory_and_incomplete_scope(self):
        q = self.compare(tick(1) + tick(2) + tick(8), {'P1': {'assists': 0}})
        self.assertEqual(q['cells']['P1']['assists'], 'invariant')
        self.assertIsNone(q['rules']['nearest_even']['recording'])
        self.assertIn('record_gap', q['recording_blockers'])
        q = self.compare(tick(1) + tick(8), {'P1': {'kills': 0}})
        self.assertIsNone(q['rules']['nearest_even']['projected'])
        self.assertIsNone(q['cells'])

    def test_bad_field_never_becomes_zero(self):
        bad = resource(.5, float('nan'), 6, entity=self.actor)
        q = self.compare(bad + tick(1) + tick(2), {'P1': {'kills': 0, 'gold_balance': 0}})
        self.assertEqual(q['cells']['P1'], {'kills': 'invariant', 'gold_balance': 'unavailable'})
        for rule in q['rules'].values():
            self.assertIsNone(rule['recording'])
            self.assertIsNone(rule['projected'])

    def test_semantic_and_opaque_inputs_never_accepted(self):
        from vg.decoder_v2.hud_support import compare_hud
        c = self.make(self.data + tick(1) + tick(2))
        for invalid in [None, [], {}, {'P7': {'kills': 1}}, {'P1': {}}, {'P1': {'net_worth': 0}},
                        {'P1': {'winner': 1}}, {'nickname': {'assists': 1}}, {'P1': [0]},
                        *({'P1': {'kills': v}} for v in (False, -1, 1.0, None, '1', 2**32))]:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                compare_hud(c, 1, invalid)

    def test_intersection_agrees_with_linear_inspection_for_all_combinations(self):
        from vg.decoder_v2.hud_support import compare_hud
        body = self.k(1) + self.k(1.25, 0, 1) + self.k(1.25) + resource(1.25, 1, 14, entity=self.actor)
        c = self.make(self.data + body + tick(1.75) + self.k(2) + tick(3))
        for first, second, third in product(range(3), range(2), range(2)):
            labels = {'P1': {'kills': first, 'minion_kills': second}, 'P2': {'kills': third}}
            w = compare_hud(c, 1, labels)
            for tag, lo, hi in [('recording', 0, len(c.book)),
                                ('projected', w['left']['seq'], w['last']['seq'] + 1)]:
                eligible = []
                for seq in range(lo, hi):
                    state = c.view.state.fields.seek(seq)
                    if all(state.get(p, {}).get(f, {}).get('value') == v
                           for p, row in labels.items() for f, v in row.items()):
                        eligible.append(seq)
                ticks = sum(c.book.tick_bounds(c.book.position(n).tick)[1] == n + 1 for n in eligible)
                observed = w['comparison']['rules']['nearest_even'][tag]
                self.assertEqual((len(eligible), ticks), (observed['prefixes'], observed['tick_ends']))
