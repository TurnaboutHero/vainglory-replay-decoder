"""Binary32 witnesses invented for the optional balance comparison."""
import unittest

from vg.analysis.companion_windows import residual_step
from vg.analysis.pool_paths import EXTRA, PathReceiver, project
from vg.core.native_gold import _float32 as q


class PathTests(unittest.TestCase):
    def receiver(self, initial=(1., 0., 0.), trace=False):
        self.out = []
        return PathReceiver(5, 0, 'P1', initial, 20., emit=self.out.append, trace=trace)

    def send(self, r, n, value):
        return r.signed(n, 1, q(value), opposing=True, included=value < 0)

    def test_bounded_change_only_can_go_in_either_direction(self):
        start = (1., 0., 2.)
        for d, delta in ((-.14, 2**-23), (-.07, -2**-23)):
            old = residual_step(start, 20., q(d))
            new = project(start, 20., q(d), 'staged')
            self.assertEqual(new, (old[0], 0., old[2] + delta))
            self.assertEqual(project(start, 20., q(d), 'bounded_debit'), new)
            self.assertEqual(project(start, 20., q(d), 'staged_primary'), old)

    def test_primary_tail_distinguishes_equal_real_expressions(self):
        start = (1., 0., q(.1))
        for name in EXTRA:
            expected = .5 if name in ('half_then_add', 'bounded_debit') else .5 - 2**-24
            self.assertEqual(project(start, 20., q(-.6), name), (expected, 0., 0.))

    def test_first_companion_is_a_separate_contrast(self):
        seed = (2., .25 + 2**-25, 0.)
        early = project(seed, 20., -1.5, 'staged')
        self.assertEqual(early, (.75, 2**-25, 0.))
        self.assertEqual(project(seed, 20., -1.5, 'staged_min4'), (.75, 0., 0.))
        self.assertEqual(project(early, 20., -.5, 'staged')[0], .25 + 2**-25)

    def test_zero_primary_cap_positive_and_mixed(self):
        for name in EXTRA:
            self.assertEqual(project((0., 1., 2.), 5., -2., name), (0., 1., 2.))
            self.assertEqual(project((0., 1., 2.), 5., 20., name), (0., 1., 2.))
            self.assertEqual(project((1., 1., 2.), 5., 20., name), (5., 1., 2.))
            self.assertEqual(project((10., 4., 3.), 10., -12., name), (5., 0., 0.))
            self.assertEqual(project((1., 0., 8.), 10., -4., name), (0., 0., 7.))

    def test_reject_invalid_path_and_operand(self):
        with self.assertRaises(ValueError):
            project((1., 0., 2.), 5., 1., 'other')
        for d in (float('nan'), float('inf'), -float('inf')):
            with self.assertRaises(ValueError):
                project((1., 0., 0.), 2., d, 'staged')

    def test_two_endpoints_can_favor_opposite_paths(self):
        r = self.receiver(trace=True)
        r.direct(6, 1, 5, 0, 2.)
        self.send(r, 7, -.14)
        r.direct(8, 1, 5, 0, -1.9299999475479126)
        self.send(r, 9, -.125)
        base = r.close(10, (.8050001263618469, 0., 0.))
        e, = self.out
        self.assertEqual(e['outcome'], 'alternative_only')
        self.assertEqual(e['direct']['outcome'], 'reference_only')
        self.assertEqual(e['direct']['staged_before'], 1.9300000667572021)
        self.assertEqual(e['first']['seq'], 7)
        self.assertEqual([v['seq'] for v in e['trace']], [6, 7, 8, 9])
        self.assertEqual(e['trace'][2]['predictions']['staged'][2], 2**-23)
        self.assertNotIn('staged', base['predictions'])
        self.assertNotIn('outcome', base['openings'][0])

    def test_reconvergence_is_not_an_endpoint_disagreement(self):
        r = self.receiver((1., 0., 2.))
        self.send(r, 6, -.14)
        r.direct(7, 1, 5, 1, 0.)
        r.close(10, (q(.93), 0., 0.))
        e, = self.out
        self.assertEqual(e['first']['seq'], 6)
        self.assertEqual(e['outcome'], 'both')
        self.assertNotIn('staged', e['different'])
        self.assertIsNone(e['direct'])

    def test_neither_does_not_pick_another_route(self):
        r = self.receiver((1., 0., q(.1)))
        self.send(r, 6, -.6)
        r.close(8, (.9, 0., 0.))
        e, = self.out
        self.assertEqual(e['first_half_difference'], 6)
        self.assertEqual(e['outcome'], 'neither')
        self.assertNotIn('trace', e)

    def test_earlier_set_or_add_closes_debit_probe(self):
        for mode, v, status in ((0, 3., 'nonnegative'), (1, -1., 'set')):
            r = self.receiver()
            r.direct(6, 1, 5, 0, 2.)
            r.direct(7, 1, 5, mode, v)
            r.direct(8, 1, 5, 0, -2.)
            r.close(10, (1., 0., 0.))
            e, = self.out
            self.assertEqual(e['direct']['status'], status)
            self.assertNotIn('outcome', e['direct'])

    def test_previous_withdrawal_survives_a_later_cut(self):
        r = self.receiver()
        r.direct(6, 1, 5, 0, 3.)
        r.direct(7, 2, 5, 0, -3.)
        r.close(8, None, gate='cut')
        e, = self.out
        self.assertEqual(e['direct']['outcome'], 'both')
        self.assertNotIn('outcome', e)
        self.assertNotIn('predictions', e)

    def test_zero_prior_balance_is_observed(self):
        r = self.receiver()
        r.direct(6, 1, 5, 0, .5)
        self.send(r, 7, -2.)
        r.direct(8, 1, 5, 0, -.5)
        r.close(None, None, gate='missing')
        e, = self.out
        self.assertEqual(e['direct']['band'], 'zero')
        self.assertEqual(e['direct']['staged_before'], 0.)
        self.assertEqual(e['direct']['outcome'], 'neither')
        self.assertEqual(e['gate'], 'missing')
