"""Versioned wire shapes, independent of the legacy projection."""

import json
import math
import struct
import tempfile
import unittest
from pathlib import Path

from tests.test_native_inventory import anchor, packet
from tests.test_player_state_service import recording
from vg.analysis.record_fields import layout, project, wire_fields
from vg.core.vgr_records import iter_records
from vg.decoder_v2.record_inspection import Inspection


def move(t, tag, a, b, long=True):
    return packet(t, 0x03f8, struct.pack('>Bff', tag, a, b) + (b'trail' if long else b''))


def status(t, a, b, key, op=0x043e, width=22, code=17):
    return packet(t, op, struct.pack('>II2xIH', a, b, key, code) + bytes(width - 16))


def update(t, a, key, op=0x0443):
    return packet(t, op, struct.pack('>II6s', a, key, b'secret'))


class WireTests(unittest.TestCase):
    def load(self, data, **kwargs):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name, 'r.0.vgr')
        path.write_bytes(data)
        return Inspection(path, **kwargs)

    def test_default_opaque_variants_and_exact_only(self):
        x = self.load(anchor() + status(0, 3, 4, 123) + move(1, 22, 0, 0))
        self.assertEqual(list(x.select(group='opaque')), [1, 2])
        self.assertNotIn('turrets', x.summary())
        for op, width in [(0x03f2, 121), (0x03f8, 15), (0x03f9, 9), (0x03fb, 26), (0x0415, 22),
                          (0x043e, 16), (0x043f, 22), (0x0441, 13), (0x0432, 21), (0xffff, 22)]:
            self.assertFalse(layout(op, width, evidence=True)['fields'])

    def test_partition_and_provenance(self):
        from vg.analysis.record_fields import _EVIDENCE
        for form, (_, fields, _) in _EVIDENCE.items():
            op, width = form
            desc = layout(*form, evidence=True)
            self.assertEqual(desc['projection'], 'wire_candidate')
            self.assertTrue(desc['source'])
            used = [n for f in desc['fields'] for n in range(f['start'], f['end'])]
            other = [n for a, b in desc['unparsed'] for n in range(a, b)]
            self.assertEqual(sorted(used + other), list(range(width)))
            r = next(iter_records(packet(0, op, bytes(width))))
            self.assertEqual(len(project(r, fields, lambda *_: 'X', evidence=True)), len(fields))
            with self.assertRaises(ValueError):
                project(r, fields, lambda *_: 'X')

    def test_namespace_redaction_and_invalid_floats(self):
        k = 217845661
        x = self.load(recording() + status(0, 7, 8, k) + update(0, 7, k) + update(0, k, 7)
                      + move(1, 0, 3.25, math.inf), evidence=True)
        self.assertEqual(x.values(3), ['P1', 'A2', 'B1'])
        self.assertEqual(x.values(4), ['P1', 'B1'])
        self.assertNotEqual(x.values(5)[0], x.values(3)[2])
        self.assertEqual(list(x.select(reference='B1')), [3, 4])
        self.assertEqual(x.values(6)[1:], [3.25, None])
        self.assertNotIn(x.values(6)[0], ('zero', 'sentinel'))
        self.assertEqual(x.row(6)['unparsed'], [[9, 14]])
        out = json.dumps([x.row(n) for n in range(3, 7)], allow_nan=False)
        self.assertNotIn(str(k), out)
        self.assertNotIn('secret', out)
        self.assertNotIn('trail', out)
        self.assertNotIn('killer', out)
        self.assertNotIn('target', out)
        self.assertTrue(all(not x.row(n)['writes'] for n in range(3, 7)))

    def test_three_components_use_distinct_offsets(self):
        raw = packet(0, 0x03fa, struct.pack('>IIfff2x', 7, 8, -2, 5, 9))
        raw += packet(0, 0x03fb, struct.pack('>Ifff6x', 7, -2, 5, 9))
        raw += packet(0, 0x03f9, struct.pack('>BfffB', 7, -2, 5, 9, 3))
        x = self.load(raw, evidence=True)
        for n, start in enumerate((8, 4, 1)):
            self.assertEqual(x.values(n)[-3:], [-2, 5, 9])
            self.assertEqual(x.row(n)['fields'][-3]['start'], start)
        self.assertFalse(x.book.clock.valid)
        self.assertFalse(x.state.profiles)
