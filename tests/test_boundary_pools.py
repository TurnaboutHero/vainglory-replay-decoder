"""Projection and expiry tests use invented values and recording-local sequences."""
import unittest

from vg.analysis.boundary_pools import ActionWatch, classify, compare_step, project


class TestPoolBoundaries(unittest.TestCase):
    def test_floor_overflow_and_previously_empty_are_separate(self):
        self.assertEqual(classify([4], [0], 4.), 'linear')
        self.assertEqual(classify([4], [0], 6.), 'floor')
        self.assertEqual(classify([0], [0], 6.), 'already_zero')
        self.assertEqual(classify([10], [8], 3.), 'remaining')
        self.assertEqual(classify([7], [2], 5.0001), 'linear')
        self.assertIsNone(project(7, (10,), None, float('inf')))
        self.assertIsNone(project(7, (10,), None, 0))

    def test_different_lanes_and_a_changed_forecast_are_visible(self):
        self.assertEqual(classify([50, 12, 2], [50, 4, 2], 8), 'aux4')
        self.assertEqual(classify([50, 0, 4], [46, 0, 0], 8), 'aux5')
        self.assertEqual(classify([5, 1, 1], [0, 0, 0], 8), 'aux45_zero')
        p = project(12, (50, 12, 3), 100, 16)
        self.assertEqual(p['full'], [48, 0, 1])
        self.assertEqual(p['plain'], [34, 12, 3])
        x = compare_step(p, dict(previous=12, before=[50, 12, 3], predicted=[48, 0, 1]), -16)
        self.assertEqual(x['bucket'], 'aux45')
        self.assertTrue(x['isolated'])
        self.assertEqual((x['scalar'], x['plain'], x['full']), (False, False, True))
        z = compare_step(p, dict(previous=16, before=[50, 0, 0], predicted=[34, 0, 0]), -16)
        self.assertFalse(z['isolated'])
        self.assertEqual((z['scalar'], z['plain'], z['full']), (True, True, False))
        self.assertIsNone(compare_step(p, None, -16))
        self.assertIsNone(compare_step(p, {}, 1))

    def test_stops_and_two_alerts_with_a_shared_endpoint(self):
        w = ActionWatch()
        w.add(1, 7, 0, .5)
        w.add(1, 7, 3, 1.)
        self.assertEqual(w.resolve(2, 2., 'action'), [])
        checks = w.resolve(1, 2., 'action')
        self.assertEqual([v['opening'] for v in checks], [0, 3])
        self.assertEqual([v['test'] for v in checks], ['true', 'true'])
        self.assertEqual(w.resolve(1, 2., 'action'), [])
        w.add(1, 8, 7, 3.)
        self.assertEqual(w.resolve(1, 3., 'action')[0]['test'], 'withheld')
        w.add(1, 9, 8, 4.)
        self.assertEqual(w.resolve(1, 4.2, 'end')[0]['test'], 'withheld')

    def test_expiry_is_inclusive_and_section_edges_censor(self):
        w = ActionWatch()
        w.add(3, 7, 8, 0.)
        self.assertEqual(w.expire(2.2), [])
        self.assertEqual(w.resolve(3, 2.2, 'action')[0]['test'], 'true')
        w.add(3, 7, 9, 3.)
        self.assertEqual(w.expire(5.21)[0]['test'], 'false')
        w.add(4, 8, 10, 6.)
        self.assertEqual(w.close(6.1)[0]['test'], 'withheld')
        self.assertEqual(w.close(10), [])
