"""Wire layout controls. None of these tests use game or account data."""
import math
import struct
import unittest

from tests.test_native_roster import packet
from vg.analysis.record_fields import layout, project, wire_fields
from vg.core.vgr_records import iter_records


class CombatLayouts(unittest.TestCase):
    def read(self, opcode, payload, **profile):
        r = next(iter_records(packet(opcode, payload)))
        fields = wire_fields((opcode, len(payload)), **profile)
        values = project(r, fields, lambda ns, value: 'local', **profile)
        return dict(zip([f.name for f in fields], values, strict=True))

    def test_hero_pools_exact_layouts_only(self):
        for width in (746, 750):
            p = bytearray(width)
            struct.pack_into('>5f', p, 42, 70, 90, 30, 0, 0)
            struct.pack_into('>3f', p, 338, 10, 10, 7)
            values = self.read(0x3f3, p, combat=True)
            self.assertEqual([values[k] for k in ('health_word', 'capacity_base', 'capacity_bonus',
                             'capacity_scale', 'alternate_pool', 'pool_4', 'pool_4_mirror', 'pool_5')],
                             [70, 90, 30, 0, 0, 10, 10, 7])
            prior = self.read(0x3f3, p, progression=True)
            self.assertNotIn('health_word', prior)
            self.assertTrue(prior.items() <= values.items())
            self.assertEqual(self.read(0x3f3, p[:-1], combat=True), {})

    def test_uninterpreted_health_flags_and_exact_suffixes(self):
        for op, p, stop in [
            (0x41e, struct.pack('>IIfHBB6s', 1, 2, -4.5, 21, 42, 17, b'secret'), 16),
            (0x41d, struct.pack('>IfBBBB2s', 1, -10000., 0, 1, 42, 17, b'xx'), 12),
        ]:
            x = self.read(op, p, combat=True)
            self.assertEqual([x['presentation_a'], x['presentation_b']], [42, 17])
            self.assertEqual(x['actor'], 'local')
            self.assertNotIn('damage', x)
            self.assertNotIn('heal', x)
            self.assertEqual(layout(op, len(p), combat=True)['unparsed'], [[stop, len(p)]])
            self.assertEqual(self.read(op, p[:stop], combat=True), {})
            self.assertNotIn('presentation_a', self.read(op, p, progression=True))

    def test_play_index_target_and_vector_are_separate(self):
        p = struct.pack('>IIB5s', 4, 11, 7, b'other')
        self.assertEqual(self.read(0x415, p, combat=True),
                         dict(first_ref='local', second_ref='local', ability_index=7))
        q = struct.pack('>IfffB5s', 4, 12.5, math.nan, -1, 8, b'other')
        v = self.read(0x416, q, combat=True)
        self.assertEqual([v[f'component_{i}'] for i in (1, 2, 3)], [12.5, None, -1])
        self.assertEqual(v['ability_index'], 8)
        self.assertNotIn('second_ref', v)
        self.assertEqual(self.read(0x417, q, combat=True), {})
        self.assertEqual(self.read(0x416, q, progression=True), dict(first_ref='local'))

    def test_request_without_attacker_and_override_words(self):
        self.assertEqual(self.read(0x424, b'\0'*4 + b'\x08x', combat=True),
                         dict(first_ref='local', request_flag=8))
        self.assertEqual(self.read(0x425, b'\0'*6, combat=True), dict(target_ref='local'))
        self.assertEqual(self.read(0x425, b'\0'*6, progression=True), {})
        p = struct.pack('>IIIBx', 2, 3, 9, 6)
        self.assertEqual(self.read(0x41a, p, combat=True),
                         dict(first_ref='local', original_slot=3, replacement_slot=9, override_control=6))
        self.assertEqual(self.read(0x41b, p, combat=True), dict(first_ref='local', original_slot=3))

    def test_consumed_ranges_form_a_partition_and_reject_extended_variants(self):
        for op, width, stop in [(0x3f2, 122, None), (0x3f2, 126, None), (0x3f3, 746, None),
                                (0x415, 14, 9), (0x416, 22, 17), (0x41a, 14, 13), (0x41b, 14, 8),
                                (0x424, 6, 5), (0x425, 6, 4), (0x432, 22, 16)]:
            x = layout(op, width, combat=True)
            spans = [(f['start'], f['end']) for f in x['fields']]
            self.assertEqual(sorted(i for a, b in spans + x['unparsed'] for i in range(a, b)),
                             list(range(width)))
            self.assertEqual(x['projection'], 'wire_candidate')
            if stop:
                self.assertEqual(x['unparsed'], [[stop, width]])
            self.assertEqual(wire_fields((op, width+1), combat=True), ())
        self.assertEqual(self.read(0x3f2, bytes(122), combat=True)['entity_control_word'], 0)
        self.assertEqual(self.read(0x432, struct.pack('>Ifff6x', 8, 2, 3, 4), combat=True)['component_3'], 4)
