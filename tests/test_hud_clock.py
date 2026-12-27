"""Synthetic wire boundaries. No screen data or real replay identifiers."""

import json
from pathlib import Path
import tempfile
import unittest

from tests.test_native_inventory import anchor, packet
from tests.test_native_stats import attribute, resource
from tests.test_player_state_actor_evidence import create_recording
from tests.test_player_state_service import state_snapshot
from vg.decoder_v2.record_inspection import Inspection


def tick(time):
    return packet(time, 0xffff)


def seam(time, game):
    return anchor(time, game, b'*GameMode_HF_Ranked*')


class HudCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.start = self.root / 'private.0.vgr'
        self.data, self.ids = create_recording(3)
        self.actor = self.ids[0]

    def make(self, *parts):
        from vg.decoder_v2.hud_clock import HudClock
        for index, data in enumerate(parts):
            (self.root / f'private.{index}.vgr').write_bytes(data)
        return HudClock(Inspection(self.start))

    def k(self, time, value=1, mode=0):
        return attribute(time, value, mode=mode, entity=self.actor)


class ClockTests(HudCase):
    def test_actual_prefix_brackets_not_nearest_or_playhead(self):
        clock = self.make(self.data + tick(.75) + tick(1.125) + self.k(1.25) + tick(2))
        w = clock.window(1, context='post-seek', playhead_second=27)
        self.assertFalse(w['can_score_capture'])
        self.assertEqual(w['playhead_second'], 27)
        self.assertEqual(w['status'], 'conditional')
        self.assertEqual([w[k]['record_time'] for k in ('left', 'last', 'following')], [.75, 1.25, 2])
        self.assertEqual(w['left']['anchor'], [0, 0])
        self.assertEqual(w['in_bin_ticks'], 2)
        self.assertEqual(w['fields']['P1']['kills']['status'], 'changed')
        self.assertEqual(w['fields']['P1']['assists']['stable_value'], 0)
        self.assertIsNone(w['team_kills'][0])
        self.assertEqual(w['team_kills'][1], 12)
        self.assertNotIn('Same', json.dumps(w))
        self.assertNotIn('private.', json.dumps(w))

    def test_same_time_round_trip_is_not_endpoint_stability(self):
        body = tick(1) + self.k(1.5) + self.k(1.5, 0, 1) + self.k(2)
        w = self.make(self.data + body).window(1)
        k = w['fields']['P1']['kills']
        self.assertEqual((k['start'], k['end'], k['changes']), (0, 0, 2))
        self.assertTrue(k['same_time_correction'])
        self.assertTrue(k['endpoint_blind'])
        self.assertEqual(k['status'], 'changed')
        self.assertIsNone(k['stable_value'])
        self.assertEqual(w['last']['tie'], 1)
        self.assertEqual(w['following']['tie'], 0)

    def test_exact_left_ties_preserve_before_and_after(self):
        w = self.make(self.data + self.k(1) + self.k(1, 0, 1) + tick(2)).window(1)
        k = w['fields']['P1']['kills']
        self.assertEqual(k['left_changes'], 2)
        self.assertEqual(k['changes'], 0)
        self.assertEqual(k['start'], 0)
        self.assertEqual(k['before_left'], 0)
        self.assertEqual(k['status'], 'left_edge')
        self.assertIsNone(k['stable_value'])
        self.assertTrue(k['same_time_correction'])
        self.assertEqual(w['left']['tie'], 1)

    def test_includes_sub_millisecond_tail_excludes_exact_upper(self):
        w = self.make(self.data + tick(1) + self.k(1.9998) + self.k(2)).window(1)
        self.assertGreater(w['last']['projected_time'], 1.999)
        self.assertEqual(w['fields']['P1']['kills']['end'], 1)

    def test_interior_fold_despite_both_endpoint_prefixes(self):
        clock = self.make(self.data + tick(1) + tick(1.75), seam(2, 1.25) + tick(3) + tick(4))
        self.assertEqual(clock.view.book.reversals, 1)
        for s in (1, 1.999):
            self.assertIsInstance(clock.view.book.as_of(s, projected=True), int)
        self.assertIn('projection_reversal', clock.window(1)['reasons'])
        self.assertNotIn('fields', clock.window(1))
        self.assertEqual(clock.window(2)['status'], 'conditional')

    def test_rising_offset_crossing_and_unrelated_bins(self):
        clock = self.make(self.data + tick(1) + tick(1.5), seam(1.5, 1.75) + tick(2) + tick(3))
        self.assertIn('offset_change', clock.window(1)['reasons'])
        self.assertEqual(clock.window(2)['status'], 'conditional')
        self.assertEqual(clock.window(2)['left']['anchor'], [1.5, 1.75])

    def test_equal_stamp_equal_offset_across_sections_is_ordered(self):
        clock = self.make(self.data + self.k(1.25), seam(1.25, 1.25) + self.k(1.25, 0, 1) + tick(2))
        w = clock.window(1)
        self.assertEqual(w['status'], 'conditional')
        self.assertEqual(w['in_bin_ticks'], 2)
        self.assertTrue(w['fields']['P1']['kills']['same_time_correction'])
        self.assertEqual(w['last']['section'], 1)

    def test_gap_and_post_gap_state_require_a_new_basis(self):
        tail = tick(7.25) + self.k(7.5) + tick(8) + self.k(8.25, 2, 1) + tick(9) + tick(10)
        c = self.make(self.data + tick(1) + tail)
        self.assertIn('record_gap', c.window(1)['reasons'])
        self.assertIn('record_gap', c.window(7)['reasons'])
        self.assertEqual(c.window(8)['fields']['P1']['kills']['status'], 'unavailable')
        self.assertEqual(c.window(9)['fields']['P1']['kills']['stable_value'], 2)
        self.assertEqual(c.window(9)['fields']['P1']['deaths']['status'], 'unavailable')

    def test_exact_gap_limit_no_tick_and_end_of_coverage(self):
        c = self.make(self.data + tick(1) + tick(6) + tick(7.5))
        self.assertEqual(c.window(1)['status'], 'conditional')
        self.assertEqual(c.window(2)['reasons'], ['no_tick'])
        self.assertIn('outside_coverage', c.window(7)['reasons'])
        self.assertIn('outside_coverage', c.window(99)['reasons'])

    def test_checkpoint_not_unchanged_delta_after_gap(self):
        snap = state_snapshot(7.25, self.actor, counters=(0, 1, 0, 0), gold=(0, 0))
        c = self.make(self.data + tick(1) + snap + tick(8) + self.k(8.25, 0) + tick(9))
        k = c.window(8)['fields']['P1']['kills']
        self.assertEqual(k['stable_value'], 0)
        self.assertEqual(k['source_op'], 'checkpoint')
        self.assertEqual(k['writes'], 0)

    def test_unchanged_write_and_unrounded_balance(self):
        delta = resource(1.1, 2.75, index=6, entity=self.actor)
        c = self.make(self.data + tick(1) + delta + self.k(1.5, 0, 1) + tick(2) + tick(3))
        k = c.window(1)['fields']['P1']['kills']
        self.assertEqual((k['writes'], k['changes'], k['status']), (1, 0, 'stable'))
        self.assertEqual(c.window(2)['fields']['P1']['gold_balance']['stable_value'], 2.75)

    def test_unobserved_left_edge_never_certifies_a_value(self):
        w = self.make(self.data + tick(.5) + tick(1)).window(0)
        self.assertEqual(w['fields']['P1']['kills']['status'], 'left_edge')
        self.assertIsNone(w['fields']['P1']['kills']['before_left'])
        self.assertEqual(w['fields']['P1']['kills']['left_changes'], 0)
        self.assertTrue(w['fields']['P1']['kills']['left_baseline'])

    def test_disagreement_with_a_checkpoint_never_reseeds_the_probe(self):
        snap = state_snapshot(2.25, self.actor, counters=(0, 1, 0, 0), gold=(0, 0))
        c = self.make(self.data + self.k(.5) + tick(1) + tick(2) + snap + tick(3) + tick(4))
        self.assertEqual(c.window(1)['fields']['P1']['kills']['stable_value'], 1)
        for s in (2, 3):
            self.assertEqual(c.window(s)['fields']['P1']['kills']['reason'], 'checkpoint_conflict')
            self.assertEqual(c.window(s)['fields']['P1']['deaths']['stable_value'], 1)
            self.assertEqual(c.window(s)['fields']['P2']['kills']['stable_value'], 1)
        self.assertEqual(c.view.state.fields.seek(len(c.book) - 1)['P1']['kills']['value'], 1)

    def test_reject_invalid_roster_disordered_or_unsupported_clock(self):
        small = seam(0, 0) + tick(1) + tick(2)
        self.assertIn('unresolved_roster', self.make(small).window(1)['reasons'])
        self.assertIn('unmapped', self.make(self.data + tick(2) + tick(1)).window(1)['reasons'])
        self.assertIn('framing', self.make(self.data + tick(2) + b'x').window(1)['reasons'])
        self.assertIn('unmapped', self.make(self.data, seam(1, 8) + tick(9)).window(1)['reasons'])

    def test_missing_section_and_mixed_modes(self):
        (self.root / 'private.2.vgr').write_bytes(seam(2, 2))
        self.assertIn('missing_sections', self.make(self.data).window(1)['reasons'])
        self.assertIn('unmapped', self.make(self.data, anchor(1, 1)).window(1)['reasons'])

    def test_strict_input_types_and_context(self):
        c = self.make(self.data + tick(1) + tick(2))
        for value in (1.0, -1, True, '1', None, 2**40):
            with self.assertRaises(ValueError):
                c.window(value)
        with self.assertRaises(ValueError):
            c.window(1, context='trusted')
        with self.assertRaises(ValueError):
            c.window(1, playhead_second=False)
