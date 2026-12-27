"""Synthetic counterfactuals. These numbers describe words, not game effects."""
import unittest

from vg.analysis.companion_windows import Receiver, residual_step


class ReceiverTests(unittest.TestCase):
    def start(self, words=(20., 0., 0.)):
        return Receiver(2, 0, 'P2', words, 30.)

    def test_subtract_rounded_residual_keeps_small_word(self):
        ulp = 2**-22
        self.assertEqual(residual_step((20., ulp, 0.), 20., -16.), (4., ulp, 0.))
        self.assertEqual(residual_step((20., 2., 3.), 20., -16.), (9., 0., 0.))
        self.assertEqual(residual_step((20., 7., 3.), 20., -2.), (20., 5., 3.))

    def test_does_not_transform_five_in_the_same_way(self):
        self.assertEqual(residual_step((20., 0., 2**-23), 20., -16.), (4., 0., 0.))

    def test_signed_response_and_empty_primary(self):
        self.assertEqual(residual_step((0., 5., 10.), 20., 3.), (0., 5., 10.))
        self.assertEqual(residual_step((0., 5., 10.), 20., -3.), (0., 5., 10.))
        self.assertEqual(residual_step((15., 5., 10.), 20., 7.), (20., 5., 10.))
        with self.assertRaises(ValueError):
            residual_step((10., 5., 0.), 20., float('nan'))

    def test_stratum_stays_with_original_contrast_even_when_rival_wins(self):
        a = 2**-22
        for end, winner, loser in [(a, 'residual4', 'legacy'), (0., 'legacy', 'residual4')]:
            r = self.start((20., 2. + a, 0.))
            self.assertTrue(r.signed(3, 1., -2., opposing=True, included=True))
            self.assertFalse(r.signed(4, 1., -16., opposing=True, included=True))
            result = r.close(10, (4., end, 0.))
            self.assertEqual(result['group'], 'exposed')
            self.assertEqual(result['separated'], 1)
            self.assertIsNotNone(result['divergence'])
            self.assertEqual(result['divergence']['seq'], 4)
            self.assertIn(winner, result['exact'])
            self.assertNotIn(loser, result['exact'])

    def test_no_posthoc_rescue_of_both_miss(self):
        r = self.start()
        r.signed(3, 1., -3., opposing=True, included=True)
        out = r.close(9, (16., 0., 0.))
        self.assertEqual(out['group'], 'control')
        self.assertNotIn('legacy', out['exact'])
        self.assertNotIn('residual4', out['exact'])
        self.assertEqual(out['predictions']['residual4'], (17., 0., 0.))

    def test_positive_controls_use_the_same_writers(self):
        r = self.start((20., 3., 0.))
        r.signed(3, 1., -2., opposing=True, included=True)
        r.signed(4, 1., 4., opposing=True, included=False)
        r.signed(5, 1., 1., opposing=False, included=False)
        r.direct(6, 1., 0, 0, 3.)
        out = r.close(7, (28., 1., 0.))
        models = out['predictions']
        self.assertEqual(models['omit_positive'][0], 23.)
        self.assertEqual(models['omit_opposing_positive'][0], 24.)
        self.assertEqual(models['omit_direct_zero'][0], 25.)
        self.assertEqual(models['retain4'][1], 3.)
        self.assertEqual(models['debit_both'][0], 26.)
        self.assertEqual(models['plain'], (26., 3., 0.))
        self.assertEqual(out['separated'], 1)

    def test_withdrawal_checks_actual_order_and_group_head(self):
        for amount, ordered, head in [(6., True, False), (8., False, True), (5., False, False)]:
            r = self.start()
            r.direct(3, 1., 4, 0, 8.)
            r.signed(5, 2., -2., opposing=True, included=True)
            r.direct(6, 2., 4, 0, -amount)
            entry, = r.close(8, (20., max(0., 6.-amount), 0.))['openings']
            self.assertEqual((entry['ordered'], entry['group_head']), (6., 8.))
            self.assertEqual((entry['ordered_equal'], entry['head_equal']), (ordered, head))
            self.assertEqual((entry['grant'], entry['next'], entry['band']), (3, 6, 'partial'))

    def test_five_and_immediate_correction_are_separate(self):
        r = self.start()
        r.direct(3, 1., 5, 0, 5.)
        r.signed(4, 1., -4., opposing=False, included=False)
        r.direct(5, 1., 5, 0, -3.)
        out = r.close(8, (18., 0., 0.))
        self.assertEqual(out['group'], 'other')
        self.assertNotIn('retain5', out['exact'])
        self.assertEqual(out['openings'][0]['group_head'], 0.)
        self.assertEqual(out['openings'][0]['observed'], 3.)

    def test_first_direct_only_and_no_splicing_later_pairs(self):
        r = self.start((10., 1., 0.))
        r.direct(3, 1., 4, 0, -1.)
        r.direct(4, 1., 4, 0, 5.)
        r.direct(5, 2., 4, 0, -5.)
        r.direct(6, 2., 5, 0, 3.)
        r.direct(7, 3., 5, 0, 1.)
        r.direct(8, 4., 5, 0, -4.)
        entry, = r.close(9, (10., 0., 0.))['openings']
        self.assertEqual((entry['lane'], entry['status']), (5, 'nonnegative'))
        self.assertNotIn('observed', entry)

    def test_set_is_a_boundary_and_untouched_is_uninformative(self):
        r = self.start()
        r.direct(3, 1., 4, 0, 7.)
        r.direct(4, 2., 4, 1, 4.)
        r.direct(5, 3., 5, 0, 7.)
        r.direct(6, 4., 5, 0, -7.)
        a, b = r.close(9, (20., 4., 0.))['openings']
        self.assertEqual(a['status'], 'set')
        self.assertEqual(b['band'], 'untouched')
        self.assertTrue(b['ordered_equal'] and b['head_equal'])

    def test_no_observation_is_not_zero(self):
        for gate in ('cut', 'missing'):
            r = self.start()
            r.direct(3, 1., 4, 0, 8.)
            blocked = r.close(4, None, gate=gate)
            self.assertEqual(blocked['gate'], gate)
            self.assertNotIn('exact', blocked)
            self.assertEqual(blocked['openings'][0]['status'], gate)
            self.assertNotIn('observed', blocked['openings'][0])

    def test_earlier_closed_withdrawal_survives_later_cut(self):
        r = self.start()
        r.direct(3, 1., 4, 0, 7.)
        r.direct(4, 1., 4, 0, -7.)
        entry, = r.close(6, None, gate='cut')['openings']
        self.assertEqual(entry['status'], 'withdrawal')
        self.assertTrue(entry['ordered_equal'])
