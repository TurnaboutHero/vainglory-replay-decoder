"""Independent wire-order controls for the opt-in comparisons."""

import json
import struct
import tempfile
import unittest
from pathlib import Path

from tests.test_native_inventory import anchor, packet
from tests.test_wire_candidates import move, status, update
from vg.decoder_v2.record_inspection import Inspection


def unit(t, actor, tag, *, hero=False, repeat=False):
    width = (746 if hero else 122) + (0 if repeat else 4)
    p = bytearray(width)
    struct.pack_into('>III', p, 0, 42, 5, actor)
    p[745 if hero else 116] = tag
    return packet(t, 0x03f3 if hero else 0x03f2, p)


def vector(t, actor, values=(1, 2, 3), *, stop=False):
    return (packet(t, 0x03fb, struct.pack('>Ifff6x', actor, *values)) if stop else
            packet(t, 0x03fa, struct.pack('>IIfff2x', actor, 34, *values)))


class LinkTests(unittest.TestCase):
    def load(self, *sections):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for i, data in enumerate(sections):
            Path(tmp.name, f'm.{i}.vgr').write_bytes(data)
        return Inspection(Path(tmp.name, 'm.0.vgr'), evidence=True)

    def test_snapshot_echo_zero_key_and_controls(self):
        x = self.load(anchor() + unit(0, 11, 0) + move(1, 0, 2, 3),
                      anchor(2, 102) + unit(2, 11, 0, repeat=True) + move(2, 0, 2, 3, False))
        self.assertEqual(list(x.select(group='linked')), [2, 5])
        self.assertEqual(x.row(2)['link'], dict(status='unique_tag', source=1, comparison=None))
        self.assertEqual(x.row(5)['link'], dict(status='echo_pair', source=4, comparison=2))
        self.assertEqual(x.summary()['wire_checks']['counts']['echo_pair'], 1)
        y = self.load(anchor() + unit(0, 11, 0) + move(1, 0, 2, 3),
                      anchor(2, 102) + unit(2, 11, 0, repeat=True) + move(2, 0, 2, 4, False))
        self.assertEqual(y.row(5)['link']['status'], 'different_pair')
        self.assertIsNone(y.row(5)['link']['comparison'])

    def test_never_link_across_collision_destroy_gap_or_unseen_tail(self):
        for extra in (unit(0, 12, 4), unit(0, 11, 5), packet(0, 0x040b, struct.pack('>I2x', 11)),
                      packet(0, 0x03f8, bytes(10)), packet(0, 0x03f3, bytes(755))):
            x = self.load(anchor() + unit(0, 11, 4, hero=True) + extra + move(1, 4, 3, 4))
            self.assertIsNone(x.row(3)['link']['source'])
        for tag, t in ((255, 0), (4, 6)):
            x = self.load(anchor() + unit(0, 11, tag) + move(t, tag, 3, 4))
            self.assertFalse(list(x.select(group='linked')))
        x = self.load(anchor() + move(1, 4, 9, 8) + unit(1, 11, 4) + move(1, 4, 9, 8))
        self.assertIsNone(x.row(1)['link']['source'])
        self.assertEqual(x.row(3)['link']['source'], 2)
        bad = self.load(anchor() + unit(0, 11, 4) + move(1, 4, 3, 4) + b'xx')
        self.assertFalse(list(bad.select(group='linked')))
        self.assertIsNone(bad.summary()['wire_checks'])

    def test_short_pair_requires_same_time_immediately_preceding_spawn_key(self):
        prefix = anchor() + unit(0, 11, 4)
        for suffix in (move(1, 4, 2, 3, False), move(0, 3, 2, 3, False),
                       unit(0, 9, 6) + move(0, 4, 2, 3, False),
                       move(0, 4, float('nan'), 1, False)):
            self.assertFalse(list(self.load(prefix + suffix).select(group='linked')))
        val = self.load(prefix + move(0, 4, 2, 3, False))
        self.assertEqual(val.row(2)['link']['status'], 'same_time_tag')

    def test_stop_uses_only_latest_finite_equal_same_tick_operand_once(self):
        stop = vector(1, 11, stop=True)
        prefix = anchor() + unit(0, 11, 4) + vector(1, 11)
        x = self.load(prefix + packet(1, 0xeeee) + stop + stop)
        self.assertEqual(list(x.select(group='linked')), [4])
        self.assertEqual(x.row(4)['link'], dict(source=2, status='echo_triple', comparison=None))
        self.assertIsNone(x.row(5)['link']['source'])
        for middle in (vector(1, 11, (1, 2, 4)), packet(1, 0x03fa, bytes(21)), unit(1, 11, 4)):
            self.assertFalse(list(self.load(prefix + middle + stop).select(group='linked')))
        for suffix in (vector(2, 11, stop=True), vector(1, 34, stop=True),
                       vector(1, 11, (1, float('inf'), 3), stop=True)):
            self.assertFalse(list(self.load(prefix + suffix).select(group='linked')))

    def test_status_latest_prefix_key_reuse_and_expiry(self):
        first = anchor() + unit(0, 11, 4) + status(0, 11, 22, 33)
        x = self.load(first + update(0, 11, 33) + update(1, 11, 33, 0x0445) + update(1, 11, 33))
        self.assertEqual(list(x.select(group='linked')), [3, 4])
        self.assertEqual(x.row(3)['link']['source'], 2)
        for bad in (update(1, 22, 33), update(1, 11, 44), update(6, 11, 33),
                    status(0, 11, 25, 33) + update(0, 11, 33),
                    status(0, 11, 22, 33, code=21) + update(0, 11, 33),
                    unit(0, 11, 5) + update(0, 11, 33)):
            self.assertFalse(list(self.load(first + bad).select(group='linked')))
        y = self.load(first, anchor(1, 101) + update(1, 11, 33))
        self.assertFalse(list(y.select(group='linked')))
        self.assertNotIn('duration', json.dumps(y.row(4)['link']))
