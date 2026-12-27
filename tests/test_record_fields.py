"""Widths, redaction and bounded, synthetic progression checks."""

import math
import struct
import unittest

from tests.test_native_inventory import packet, snapshot
from tests.test_native_stats import attribute, resource
from vg.analysis.record_fields import layout, project, wire_fields
from vg.analysis.record_progression import Progression
from vg.core.vgr_records import iter_records


def hero(level=1, progress=0, required=10, *, gate=0, loop=1, width=746):
    body = bytearray(snapshot(actor=7, length=width)[10:])
    for off, value in ((294, level), (318, progress), (322, required)):
        struct.pack_into('>f', body, off, value)
    struct.pack_into('>II', body, 326, gate, 0)
    struct.pack_into('>I', body, 705, loop)
    return packet(0, 0x03f3, body)


def delta(value=1):
    return packet(0, 0x0434, struct.pack('>II6s', 7, value, b'secret'))


def check(raw):
    model = Progression({7: 'P1'})
    for seq, record in enumerate(iter_records(raw)):
        model.observe(seq, record)
    return model


class FieldsTests(unittest.TestCase):
    def test_unknown_width_does_not_borrow_known_prefix(self):
        for opcode, width in [(0x0434, 15), (0x03f3, 747), (0x043e, 22), (0xabcd, 2)]:
            row = layout(opcode, width)
            self.assertEqual(row['fields'], [])
            self.assertEqual(row['unparsed'], [[0, width]])
        self.assertEqual(layout(0xabcd, 0)['unparsed'], [])
        self.assertEqual(layout(0xabcd, 2)['reference_status'], 'outside_reference')

    def test_byte_partition_and_sanitized_death_source(self):
        from vg.analysis.record_fields import _LAYOUTS
        for code, width in _LAYOUTS:
            desc = layout(code, width)
            used = [n for f in desc['fields'] for n in range(f['start'], f['end'])]
            other = [n for a, b in desc['unparsed'] for n in range(a, b)]
            self.assertEqual(sorted(used + other), list(range(width)))
            record = next(iter_records(packet(0, code, bytes(width))))
            self.assertEqual(len(project(record, wire_fields((code, width)), lambda *_: 'X')),
                             len(desc['fields']))
        row = layout(0x0430, 14)
        self.assertEqual(row['unparsed'], [[8, 14]])
        self.assertEqual([f['name'] for f in row['fields']], ['victim_ref', 'source_ref'])
        self.assertNotIn('killer', str(row))
        raw = packet(0, 0x0430, struct.pack('>II6s', 9, 8, b'secret'))
        self.assertEqual(project(next(iter_records(raw)), wire_fields((0x0430, 14)),
                                 lambda t, n: {9: 'P1', 8: 'A2'}[n]), ['P1', 'A2'])

    def test_wire_values_not_applied_operations(self):
        for data, expected in [(delta(), ['X', 1]), (resource(0, -1, 8), ['X', -1, 8, 0]),
                               (attribute(0, math.inf, 39, 1), ['X', None, 39, 0, 1])]:
            record = next(iter_records(data))
            fields = wire_fields((record.opcode, len(record.payload)))
            self.assertEqual(project(record, fields, lambda *_: 'X'), expected)
        self.assertEqual(layout(0x0434, 14)['unparsed'], [[8, 14]])

    def test_progression_uses_old_threshold_and_never_resets_on_drift(self):
        raw = (hero(width=750) + resource(0, 17, 8) + delta() + attribute(0, 18, 39, 1)
               + hero(2, 2, 18) + resource(0, 3, 8) + hero(2, 10, 18))
        model = check(raw)
        self.assertEqual(model.trace[2][0][2], [2, 7, 10])
        self.assertEqual(model.trace[4][0][-1], [True, False, True])
        self.assertEqual(model.trace[6][0][-1], [True] * 3)
        self.assertEqual(model.counts['drift'], 1)
        self.assertEqual(model.summary()['equal_float32'],
                         {'base_level': 2, 'xp_progress': 1, 'base_required': 2})

    def test_round_at_each_write_and_reject_unproved_lifetimes(self):
        self.assertEqual(check(hero() + resource(0, 2**24, 8) + resource(0, 1, 8)
                               + resource(0, -2**24, 8)).current['P1'][1], 0)
        for bad in [hero(gate=1), hero(loop=2), hero(progress=math.inf), hero(required=0),
                    hero(width=750), delta(2), delta(0), attribute(0, 12, 39, layer=2),
                    packet(0, 0x040b, struct.pack('>IH', 7, 0)), packet(0, 0x041d),
                    packet(0, 0x03f2, struct.pack('>III', 0, 0, 7)),
                    resource(0, math.nan, 8), resource(0, 3e38, 8) * 2]:
            m = check(hero() + bad + hero())
            self.assertIn('P1', m.blocked)
            self.assertEqual(m.current, {})
            self.assertEqual(m.counts['check'], 0)
        self.assertTrue(check(hero(level=12) + delta()).blocked)
        self.assertTrue(check(delta() + hero()).blocked)
