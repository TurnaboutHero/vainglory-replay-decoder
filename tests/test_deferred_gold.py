"""Synthetic checks for the optional display hypothesis, separate from death counts."""

import struct
import unittest

from tests.test_native_gold import anchor, packet, resource, snapshot
from vg.core.native_gold import read_native_gold
from vg.core.native_query import AuditedFrames, RecordTime


def die(t, actor=7):
    return packet(t, 0x0430, struct.pack('>I10x', actor))


def respawn(t, actor=7):
    return packet(t, 0x0432, struct.pack('>I18x', actor))


class DeferredRefreshTests(unittest.TestCase):
    def review(self, tail, *, cutoff=None, extra=None):
        from vg.analysis.deferred_gold import DeferredGoldRefresh

        parts = [(0, anchor() + snapshot(worth=980) + tail)]
        if extra:
            parts.append((1, extra))
        frames = AuditedFrames(tuple(parts), cutoff)
        scenario = DeferredGoldRefresh(frames.query, {7})
        normal = read_native_gold(frames, [7], cutoff, on_net_worth=scenario.record)
        self.assertTrue(normal.valid, normal.reason)
        self.assertEqual(normal, read_native_gold(frames, [7], cutoff))
        return scenario.finish()[7]

    def test_a_cutoff_during_an_interval_cannot_flush_an_unseen_value(self):
        tail = die(.5) + resource(1, 130) + resource(2, 60) + respawn(3)
        self.assertEqual(self.review(tail, cutoff=RecordTime(2)).label, '1.0k')
        self.assertEqual(self.review(tail, cutoff=RecordTime(3)).label, '1.2k')
        self.assertEqual(self.review(tail).label, '1.2k')

    def test_resume_before_rounding_threshold_preserves_the_lower_label(self):
        tail = die(.5) + resource(1, 30) + respawn(2) + resource(3, 60)
        row = self.review(tail)
        self.assertEqual(row.label, '1.0k')
        self.assertEqual(row.intervals, 1)
        self.assertFalse(row.open_at_boundary)

    def test_resume_uses_all_changes_at_that_time_including_the_next_section(self):
        tail = die(.5) + resource(1, 30) + respawn(2)
        extra = anchor(2, 102) + resource(2, 60)
        self.assertEqual(self.review(tail, extra=extra).label, '1.1k')

    def test_final_release_respects_a_previously_reached_bucket(self):
        tail = die(.5) + resource(1, 30) + respawn(2) + die(3) + resource(4, 60)
        row = self.review(tail)
        self.assertEqual(row.label, '1.0k')
        self.assertEqual(row.intervals, 2)
        self.assertTrue(row.open_at_boundary)

    def test_unrelated_actors_and_state_transitions_do_not_pause_a_row(self):
        other = die(.5, actor=65543) + packet(.75, 0x0431, struct.pack('>I2x', 7))
        tail = other + resource(1, 30) + resource(2, 60) + respawn(3, actor=65543)
        row = self.review(tail)
        self.assertEqual((row.label, row.intervals), ('1.0k', 0))

    def test_invalid_or_ambiguous_sequences_are_withheld_even_after_the_last_credit(self):
        for tail in (die(1) + respawn(1), respawn(1), die(1) + die(2),
                     packet(1, 0x0430, bytes(3)), packet(1, 0x0432, struct.pack('>I19x', 7))):
            with self.subTest(length=len(tail)):
                row = self.review(resource(.5, 30) + tail)
                self.assertTrue(row.issue)
                self.assertIsNone(row.label)

    def test_credits_after_a_death_at_the_same_timestamp_are_grouped(self):
        for start in (resource(1, 30) + die(1), die(1) + resource(1, 30)):
            row = self.review(start + resource(2, 60) + respawn(3))
            self.assertEqual(row.label, '1.1k')
