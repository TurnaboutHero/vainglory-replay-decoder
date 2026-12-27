"""Synthetic traces. Screen order, timestamps and on-wire rows are different axes."""
from itertools import product
import json

from tests.test_hud_clock import HudCase, seam, tick
from tests.test_native_stats import attribute, resource
from tests.test_player_state_actor_evidence import create_recording


def sample(index, second, kills=3, **extra):
    return dict(index=index, hud_second=second, playhead_second=second, ready=True,
                team_kills=[kills, 12]) | extra


def report(clock, *frames, context='sequential-1x'):
    from vg.decoder_v2.hud_trace import template, trace_report
    return trace_report(clock.view, template(clock.view) | dict(context=context, samples=list(frames)))


class TraceTests(HudCase):
    def test_single_second_queries_miss_intervening_offset(self):
        c = self.make(self.data + tick(1) + tick(2) + tick(2.25),
                      seam(2.5, 2.625) + tick(3) + tick(4))
        for t in (1, 3):
            self.assertEqual(c.window(t)['status'], 'conditional')
        result = report(c, sample(8, 1), sample(9, 3))
        edge, = result['edges']
        self.assertEqual(edge['reasons'], ['offset_change'])
        self.assertEqual(edge['sections_crossed'], 1)
        self.assertIsNone(edge['ordered'])
        self.assertIsNone(result['ordered'])
        self.assertFalse(result['can_score_capture'])

    def test_equal_offset_is_not_necessarily_a_clock_break(self):
        c = self.make(self.data + tick(1) + tick(2), seam(2, 2) + tick(3) + tick(4))
        edge, = report(c, sample(0, 1), sample(1, 3))['edges']
        self.assertEqual(edge['sections_crossed'], 1)
        self.assertEqual(edge['reasons'], [])
        self.assertTrue(edge['ordered']['counters'])

    def test_two_individually_supported_samples_can_be_reversed(self):
        c = self.make(self.data + tick(1) + tick(2) + tick(3))
        self.assertEqual(c.window(2)['status'], c.window(1)['status'])
        result = report(c, sample(1, 2), sample(2, 1), context='sequential-5x')
        edge, = result['edges']
        self.assertIn('hud_reversal', edge['reasons'])
        self.assertIn('playhead_reversal', edge['reasons'])
        self.assertIn('exploration_only', edge['reasons'])
        self.assertIsNone(edge['ordered'])
        self.assertIsNone(edge['sections_crossed'])

    def test_counter_landmark_exposes_whole_bracket_not_a_selected_match(self):
        c = self.make(self.data + tick(1) + self.k(1.25) + tick(2) + tick(3))
        result = report(c, sample(1, 1), sample(2, 2, 4))
        self.assertTrue(result['ordered']['counters'])
        edge, = result['edges']
        row, = edge['counter_rows']
        self.assertEqual(row['field'], 'kills')
        self.assertEqual(row['team'], 1)
        self.assertEqual(row['record_time'], 1.25)
        self.assertEqual(row['projected_time'], 1.25)
        self.assertEqual(row['delta'], 1)
        self.assertEqual(c.book.position(row['seq']).tick, row['tick'])
        for word in ('actor', 'winner', 'damage', 'payload', 'sha256:', 'target', 'Same'):
            self.assertNotIn(word, json.dumps(result))

    def test_same_second_and_same_stamp_obey_wire_order(self):
        c = self.make(self.data + tick(1) + self.k(1.25) + self.k(1.25, 0, 1)
                      + self.k(1.75, 2, 1) + tick(2))
        frames = [sample(1, 1), sample(2, 1, 4), sample(3, 1, 5)]
        result = report(c, *frames)
        self.assertEqual([s['tick_ends']['counters'] for s in result['samples']], [2, 0, 1])
        self.assertFalse(result['ordered']['counters'])
        self.assertFalse(report(c, sample(1, 1, 5), sample(2, 1))['ordered']['counters'])
        self.assertTrue(report(c, sample(1, 1, 5), sample(2, 1, 5))['ordered']['counters'])
        rows = result['edges'][0]['counter_rows']
        self.assertEqual([w['delta'] for w in rows], [1, -1, 2])
        self.assertEqual(rows[0]['tick'], rows[1]['tick'])
        self.assertLess(rows[0]['tie'], rows[1]['tie'])

    def test_pairwise_is_not_global_support(self):
        # The middle value 4 can be found on both sides, but not between 5 and 6.
        body = self.k(1.1) + self.k(1.2) + self.k(1.3) + self.k(1.4, 1, 1)
        c = self.make(self.data + tick(1) + body + tick(2))
        r = report(c, sample(0, 1, 5), sample(1, 1, 4), sample(2, 1, 6))
        self.assertTrue(all(e['ordered']['counters'] for e in r['edges']))
        self.assertFalse(r['ordered']['counters'])

    def test_all_readings_and_team_total_must_coexist_in_one_tick(self):
        c = self.make(self.data + tick(1) + self.k(1.5)
                      + resource(1.5, 1, 14, entity=self.actor) + tick(2) + tick(3))
        r = report(c, sample(0, 1, readings={'P1': {'minion_kills': 1}}),
                   sample(1, 2, 4, readings={'P1': {'minion_kills': 1}}))
        self.assertEqual([s['tick_ends']['counters'] for s in r['samples']], [0, 1])
        self.assertFalse(r['ordered']['counters'])

    def test_floor_and_nearest_must_be_consistent_across_the_entire_take(self):
        c = self.make(self.data + resource(.8, 1.75, 6, entity=self.actor)
                      + tick(1) + tick(2) + tick(3))
        f = lambda i, v: sample(i, i, readings={'P1': {'gold_balance': v}})
        result = report(c, f(1, 1), f(2, 2))
        a, b = [r['tick_ends'] for r in result['samples']]
        self.assertEqual(a, {'nearest_even': 0, 'floor': 1, 'half_up': 0})
        self.assertEqual(b, {'nearest_even': 1, 'floor': 0, 'half_up': 1})
        self.assertFalse(any(result['ordered'].values()))

    def test_unrelated_cells_do_not_establish_a_shared_observation(self):
        c = self.make(self.data + tick(1) + tick(2) + tick(3))
        left = dict(index=0, hud_second=1, playhead_second=1, ready=True,
                    readings={'P1': {'kills': 0}})
        for values in ({'P2': {'kills': 1}}, {'P1': {'deaths': 1}}):
            right = left | dict(index=1, hud_second=2, playhead_second=2, readings=values)
            result = report(c, left, right)
            self.assertTrue(all(item['tick_ends']['counters'] for item in result['samples']))
            self.assertIn('no_shared_observation', result['edges'][0]['reasons'])
            self.assertIsNone(result['ordered'])

    def test_last_player_in_extended_five_side_layout_and_partly_obscured_rows(self):
        data, ids = create_recording(5, extended=True)
        c = self.make(data + tick(1) + attribute(1.25, entity=ids[-1]) + tick(2) + tick(3))
        before = sample(1, 1, team_kills=[10, 35], readings={'P10': {'kills': 9}})
        after = sample(2, 2, team_kills=[10, 36], readings={'P4': {'deaths': 1}})
        result = report(c, before, after)
        self.assertTrue(result['ordered']['counters'])
        row, = result['edges'][0]['counter_rows']
        self.assertEqual((row['field'], row['team'], row['delta']), ('kills', 2, 1))

    def test_exhaustive_order_against_full_tick_enumeration(self):
        c = self.make(self.data + tick(1) + self.k(1.25) + self.k(1.25, 0, 1)
                      + self.k(1.5) + self.k(1.75) + tick(2))
        lo, hi = (c.window(1)[p]['tick'] for p in ('left', 'last'))
        states = []
        for i in range(lo, hi + 1):
            after = c.view.state.fields.seek(c.book.tick_bounds(i)[1] - 1)
            states.append(sum(after[p]['kills']['value'] for p in c.teams if c.teams[p] == 1))
        for desired in product(range(3, 7), repeat=3):
            possible = any(tuple(states[i] for i in seq) == desired
                           for seq in product(range(len(states)), repeat=3) if list(seq) == sorted(seq))
            r = report(c, *(sample(i, 1, v) for i, v in enumerate(desired)))
            self.assertEqual(r['ordered']['counters'], possible, desired)
            self.assertEqual([s['tick_ends']['counters'] for s in r['samples']],
                             [states.count(x) for x in desired])
