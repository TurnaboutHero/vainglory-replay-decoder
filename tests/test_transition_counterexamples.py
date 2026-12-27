"""Post-registration stress tests with invented numbers, separate from the locked rules."""
import struct
import unittest

from tests.test_resource_transition import UP, changes, seed
from tests.test_selector_debits import S, end, packet, resource
from tests.test_transition_probe import extra, level, section, view
from vg.analysis.resource_transition import History, predict


class DistinguishingCases(unittest.TestCase):
    def test_delayed_level_in_same_tick_changes_the_forecast(self):
        # Level first. A later negative write in that group already sees 150.
        frames = [(0, section(0, 100) + level(1)),
                  (1, section(2, 125, 125, 0, 2) + level(2.5) + resource(2.5, -10)),
                  (2, section(3, 140, 150, 0, 3) + end(4))]
        row = view(frames)[1]
        self.assertTrue(row['exact']['joint'])
        self.assertEqual(row['forecast']['controls']['tick_last'], 138)
        self.assertEqual(row['static'], 115)

    def test_unchanged_final_limit_can_hide_a_pair(self):
        # Net and static agree with each other, but the temporary dip matters.
        frames = [(0, section(0, 30, 50, 50) + extra(1, -50) + extra(1, 50)),
                  (1, section(2, 60, 50, 50) + end(3))]
        r = view(frames)[0]
        self.assertEqual(r['forecast']['predicted']['limit'], 100)
        self.assertEqual(r['forecast']['controls']['net_bonus'], r['static'])
        self.assertTrue(r['exact']['joint'])
        self.assertFalse(r['static_exact'])

    def test_arithmetic_disagreement_cannot_choose_the_winning_row(self):
        out = predict(seed(1, 3), changes((4, 'bonus', 17)), History())
        self.assertEqual(struct.pack('>f', out['predicted']['value']).hex(), '40d55556')
        self.assertEqual(struct.pack('>f', out['controls']['multiply_first']).hex(), '40d55555')
        a = section(0, 1, 3) + extra(1, 17)
        b = section(2, out['controls']['multiply_first'], 3, 17) + end(3)
        self.assertFalse(view([(0, a), (1, b)])[0]['exact']['value'])

    def test_control_failures_when_history_is_insufficient(self):
        cold = predict(seed(30), UP, History())
        self.assertEqual(cold['reason'], 'no_previous_step')
        self.assertTrue(all(x is None for x in cold['controls'].values()))

    def test_other_attribute_is_a_witness_not_a_level_input(self):
        extra_word = packet(1, 0x041c, struct.pack('>IIfBBB7x', S, 0, 10, 39, 0, 1))
        r = view([(0, section(0) + extra_word), (1, section(2, level=2) + end(3))])[0]
        self.assertEqual(r['stratum'], 'steady')
        self.assertTrue(r['exact']['value'])
        self.assertFalse(r['exact']['level'])
        self.assertFalse(r['exact']['joint'])
