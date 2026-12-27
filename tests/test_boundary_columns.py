"""Synthetic words and times only. No ability, item or actor dictionary."""
import math
import struct
import unittest

from tests.test_event_witnesses import payload, spawn
from vg.analysis.column_evidence import Channel, adjust, decode_columns


def head(pair=(20., 40.), index=1., threshold=100., extra=(0., 0., 0.)):
    buf = bytearray(spawn(1))
    struct.pack_into('>6f', buf, 190, pair[0], *extra[:2], pair[1], extra[2], 0.)
    struct.pack_into('>f', buf, 294, index)
    struct.pack_into('>f', buf, 322, threshold)
    return bytes(buf)


def column(k, layer, value, mode=0, owner=1):
    return payload('IIfBBB', owner, 0, value, k, layer, mode, size=22)


def trained():
    c = Channel(0, 'P1', decode_columns(head()))
    c.append(3, 1., column(39, 0, 130, 1), paired=True)
    newer = Channel(5, 'P1', decode_columns(head((24, 42), 2, 130)))
    check = c.compare(newer)
    assert check['rate_test'] == 'unknown'
    return newer


class TestChannels(unittest.TestCase):
    def test_inputs_must_precede_opening_and_distinct_prior_time(self):
        c = trained()
        c.append(9, 5., column(39, 0, 191, 1), paired=True)
        self.assertEqual(c.change(4., 5.)['status'], 'quiet')
        next_view = c.change(4., 5.01)
        self.assertEqual(next_view['delta'], 3.)
        self.assertEqual(next_view['writes'], [9])
        self.assertEqual(next_view['learned'], [0, 5])
        self.assertEqual(c.change(5., 6.)['status'], 'prior_tie')
        later = Channel(12, 'P1', decode_columns(head((28, 44), 3, 191)))
        self.assertEqual(c.compare(later)['rate_test'], 'true')
        self.assertEqual(next_view['learned'], [0, 5])

    def test_repeated_layer_additions_use_f32_order_and_own_lane(self):
        c = trained()
        for j, (k, layer, v) in enumerate([(7, 1, 2**24), (7, 1, 1), (7, 1, -2**24),
                                          (8, 1, 10), (7, 2, -.25)]):
            c.append(6+j, 4., column(k, layer, v))
        self.assertEqual(c.change(3., 5.)['delta'], 2.)
        later = Channel(12, 'P1', decode_columns(head((24, 42), 2, 130, (0, -.25, 10))))
        self.assertTrue(all(z['equal'] for z in c.compare(later)['lanes']))

    def test_bad_continuity_and_multiple_steps_cannot_train(self):
        for pair, level, ref, name in [((28, 44), 3, 190, 'P1'), ((29, 44), 3, 191, 'P1'),
                                        ((28, 44), 4, 191, 'P1'), ((28, 44), 3, 191, 'P2')]:
            x = trained()
            x.append(8, 5., column(39, 0, 191, 1), paired=True)
            fresh = Channel(10, name, decode_columns(head(pair, level, ref)))
            x.compare(fresh)
            self.assertIsNone(fresh.rate)
        c = trained()
        c.append(7, 1., column(39, 0, 160, 1), paired=True)
        c.append(9, 2., column(39, 0, 191, 1), paired=True)
        fresh = Channel(12, 'P1', decode_columns(head((32, 46), 4, 191)))
        self.assertEqual(c.compare(fresh)['status'], 'multiple')
        self.assertIsNone(fresh.rate)

    def test_unsupported_and_initial_updates_fail_closed(self):
        for field in [b'', column(39, 0, 110, 1), column(7, 0, 12), column(7, 2, math.inf),
                      column(8, 2, .4), column(40, 0, 8), column(8, 1, 13, 1)]:
            c = trained()
            c.append(9, 5., field)
            self.assertEqual(c.change(4., 6.)['status'], 'unsupported')
        c = Channel(0, 'P1', decode_columns(head()))
        c.append(2, 1., column(39, 0, 140, 1), paired=True)
        self.assertEqual(c.change(.5, 2.)['status'], 'no_prior_step')
        for buf in [head(index=1.5), head(index=13), head(pair=(math.nan, 0)), head()[:-1]]:
            self.assertIsNone(decode_columns(buf))
        buf = bytearray(head())
        struct.pack_into('>f', buf, 210, 1)
        self.assertIsNone(decode_columns(buf))

    def test_scale_boundary_rejects_singular_and_nonfinite_results(self):
        self.assertEqual(adjust(30., 50., 1.2, 40.), 25.)
        self.assertIsNone(adjust(30., 50., 1.2, -200.))
        self.assertIsNone(adjust(30., 1e-300, 1e-100, 40.))
        self.assertIsNone(adjust(30., 0., 1., 10.))
        self.assertIsNone(adjust(30., 10., 1., math.nan))
