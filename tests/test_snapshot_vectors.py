"""Snapshot operands stay section-local, even across identical values."""

import math
import struct
from types import SimpleNamespace
import unittest

from vg.analysis.record_fields import layout, project, wire_fields
from vg.analysis.snapshot_vectors import VectorIndex


def sample(team=1, width=746, value=0.0):
    payload = bytearray(width)
    struct.pack_into('>I', payload, 8, 5)
    payload[15] = team
    struct.pack_into('>fff', payload, 18, value, -3, 4.5)
    return SimpleNamespace(opcode=0x03f3, payload=payload, content_length=width + 2)


class SnapshotComponents(unittest.TestCase):
    def make(self):
        return VectorIndex({5: (1, 'P1')}, [dict(key='P1', team=1)])

    def test_zero_is_a_value_and_an_identical_repeat_has_a_new_source(self):
        x = self.make()
        x.observe(0, sample())
        self.assertEqual(x.seek(0, 0, ()), {})
        x.observe(1, sample(width=750))
        self.assertEqual(x.seek(3, 0, (4,)), {'P1': dict(source=1, values=[0, -3, 4.5])})
        self.assertEqual(x.seek(4, 0, (4,)), {})
        self.assertEqual(x.seek(4, 4, ()), {})
        x.begin()
        x.observe(5, sample())
        self.assertEqual(x.seek(5, 4, (4,))['P1']['source'], 5)
        self.assertEqual(x.seek(3, 0, (4,))['P1']['source'], 1)

    def test_disagreement_or_reused_lifetime_does_not_reappear(self):
        for bad in [sample(2), sample(width=741), SimpleNamespace(opcode=0x040b, payload=struct.pack('>Ixx', 5)),
                    SimpleNamespace(opcode=0x03f2, payload=b'')]:
            x = self.make()
            x.observe(1, sample())
            x.begin()
            x.observe(2, bad)
            x.begin()
            x.observe(3, sample())
            self.assertEqual(x.seek(3, 0, ()), {})
            self.assertIn('P1', x.seek(1, 0, ()))
        x = self.make()
        x.observe(1, sample())
        x.observe(2, sample())
        self.assertFalse(x.seek(2, 0, ()))

    def test_nonfinite_is_unavailable_and_partial_forms_have_no_projection(self):
        for width in [746, 750]:
            r = sample(value=math.inf, width=width)
            x = self.make()
            x.observe(1, r)
            self.assertFalse(x.seek(1, 0, ()))
            form = 0x03f3, width
            fields = wire_fields(form, evidence=True)
            values = project(r, fields, lambda *_: 'alias', evidence=True)
            row = {f.name: v for f, v in zip(fields, values, strict=True)}
            self.assertEqual([row[k] for k in ('side_byte', 'component_1', 'component_2', 'component_3')],
                             [1, None, -3, 4.5])
            self.assertNotIn('component_1', [f.name for f in wire_fields(form)])
        self.assertFalse(layout(0x03f3, 748, evidence=True)['fields'])
