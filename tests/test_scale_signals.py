"""Prefix rules for status words. No input or target labels in the markers."""
import unittest

from vg.analysis.scale_signals import Markers, Transfers


class PrefixTests(unittest.TestCase):
    def setUp(self):
        self.t = Markers()

    def mark(self, n=1, stamp=1., owner=3, timer=1., key=60, reason=None):
        self.t.advance(stamp)
        self.t.mark(n, owner, key, timer, reason)

    def test_strictly_earlier_expiry_and_unseen(self):
        self.mark()
        same = self.t.read(3)
        self.assertEqual(same['state'], 'unseen')
        self.assertEqual(same['same_stamp'], 1)
        self.t.advance(1.5)
        mid = self.t.read(3)
        self.assertEqual((mid['marker'], mid['remaining'], mid['state']), (1, .5, 'inside'))
        self.assertEqual(self.t.read(4)['state'], 'unseen')
        self.t.advance(2.)
        self.assertEqual(self.t.read(3)['state'], 'elapsed')
        self.assertEqual(mid['state'], 'inside')

    def test_multiple_updates_in_one_stamp_have_no_unambiguous_latest(self):
        self.mark()
        self.mark(2, key=61)
        self.t.advance(1.1)
        self.assertEqual(self.t.read(3)['reason'], 'tied_markers')

    def test_single_newer_word_overrides_end_without_inferring_active_effect(self):
        self.mark(timer=8)
        self.mark(4, 1.5, timer=.2, key=61)
        self.assertEqual(self.t.read(3)['marker'], 1)
        self.t.advance(2.)
        self.assertEqual((self.t.read(3)['marker'], self.t.read(3)['state']), (4, 'elapsed'))

    def test_edit_conflict_and_bad_timer_are_not_neutral(self):
        for value in (None, 0, -1, float('inf'), float('nan')):
            self.t = Markers()
            self.mark(timer=value)
            self.t.advance(2.)
            self.assertEqual(self.t.read(3)['reason'], 'unsupported_timer')
        self.t = Markers()
        self.mark()
        self.t.advance(1.25)
        snapshot = self.t.read(3)
        self.t.edit(60)
        self.assertEqual(self.t.read(3), snapshot)
        self.t.advance(1.5)
        self.assertEqual(self.t.read(3)['state'], 'held')
        self.assertEqual(snapshot['state'], 'inside')

    def test_repeated_key_blocks_old_and_new_owner_even_on_other_kinds(self):
        self.mark()
        self.mark(5, 1.4, owner=4, reason='reused_key')
        self.t.advance(1.8)
        for owner in (3, 4):
            self.assertEqual(self.t.read(owner)['reason'], 'reused_key')
        self.t = Markers()
        self.mark()
        self.t.advance(1.3)
        self.t.conflict(60)
        self.t.advance(1.4)
        self.assertEqual(self.t.read(3)['state'], 'held')


class TransferTests(unittest.TestCase):
    def setUp(self):
        self.t = Transfers()
        self.key = (1, 2)
        self.add(1, 30, 1., .5)
        self.add(2, 31, 2., .6, factor=1.2)

    def add(self, seq, target, stamp, raw, factor=1.):
        self.t.add(self.key, seq, target, stamp, raw, factor)

    def get(self, stamp=3., peer=40, key=None):
        return self.t.propose(key or self.key, peer, stamp, 100., 1.2)

    def test_agreement_is_on_normalised_rate_control_uses_raw(self):
        self.assertEqual(self.get()['inputs'], [2, 1])
        self.assertAlmostEqual(self.get()['expected'], 60.)
        self.assertAlmostEqual(self.get()['control'], 60.)
        self.assertEqual(self.get(6.)['inputs'], [2, 1])
        self.assertIsNone(self.get(6.01)['expected'])
        self.assertIsNone(self.get(2.)['expected'])
        self.assertIsNone(self.get(peer=31)['expected'])
        self.assertIsNone(self.get(key=(1, 8))['expected'])

    def test_disagreement_no_fallback_and_latest_per_receiver(self):
        self.add(3, 32, 2.2, .1)
        self.assertEqual(self.get()['reason'], 'disagreement')
        self.add(4, 32, 2.4, .5)
        self.assertEqual(self.get()['inputs'], [4, 2])
        self.assertEqual(self.get()['control'], 50.)
        self.add(5, 33, 2.4, .5)
        self.assertEqual(self.get()['reason'], 'tied_samples')

    def test_later_invalid_cannot_reuse_stale_agreement(self):
        self.add(3, 31, 2.4, .6, factor=None)
        self.assertIsNone(self.get()['expected'])
        self.assertEqual(self.get()['reason'], 'held_sample')
