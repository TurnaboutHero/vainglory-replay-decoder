"""Generated records only. Equal keys in different namespaces never imply a link."""

from pathlib import Path
import struct
import tempfile
from types import SimpleNamespace
import unittest

from tests.test_native_inventory import packet
from tests.test_player_state_service import recording
from vg.analysis.record_links import WireTracker
from vg.analysis.record_fields import layout
from vg.decoder_v2.record_inspection import Inspection


def word(op, key=17, *, length=None):
    size = length or {0x040d: 22, 0x040e: 30, 0x040f: 46, 0x0410: 22}[op]
    return SimpleNamespace(opcode=op, payload=struct.pack('>I', key) + bytes(size - 4), timestamp=1.0)


class PairedWordTests(unittest.TestCase):
    def test_three_widths_one_followup_and_never_a_second_use(self):
        for op in (0x040d, 0x040e, 0x040f):
            tracker = WireTracker()
            self.assertIsNone(tracker.observe(0, word(op)))
            self.assertEqual(tracker.observe(1, word(0x0410)), ('paired_key', 0, None))
            self.assertEqual(tracker.observe(2, word(0x0410)), ('conflicting_key', None, None))

    def test_collision_reversal_reset_width_and_reserved_keys(self):
        for op in (0x040e, 0x0410):
            tracker = WireTracker()
            tracker.observe(0, word(op))
            self.assertEqual(tracker.observe(1, word(0x040d))[0], 'conflicting_key')
            self.assertEqual(tracker.observe(2, word(0x0410))[0], 'conflicting_key')
        for adjacent in [True, False]:
            tracker = WireTracker()
            tracker.observe(0, word(0x040d))
            tracker.clear(adjacent=adjacent)
            self.assertEqual(tracker.observe(1, word(0x0410))[0], 'unbound_key')
        tracker.observe(2, word(0x040d, 19))
        self.assertEqual(tracker.observe(3, word(0x040e, length=31))[0], 'unsupported_layout')
        self.assertEqual(tracker.observe(4, word(0x0410, 19))[0], 'unbound_key')
        for key in (0, 0xffffffff):
            self.assertEqual(tracker.observe(5, word(0x040d, key))[0], 'reserved_key')
        self.assertFalse(layout(0x040d, 21, evidence=True)['fields'])

    def test_exact_local_alias_and_no_default_projection(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp, 'mock.0.vgr')
            p.write_bytes(recording(actor=17) + b''.join(
                packet(1, op, word(op).payload) for op in (0x040e, 0x0410)))
            x = Inspection(p, evidence=True)
            n = len(x.book) - 1
            self.assertEqual(x.values(n), ['E1'])
            self.assertEqual(x.row(n)['unparsed'], [[4, 22]])
            self.assertEqual(list(x.select(reference='E1')), [n - 1, n])
            self.assertEqual(x.row(n)['link']['source'], n - 1)
            self.assertFalse(Inspection(p).values(n))

    def test_reference_words_only_at_verified_offsets(self):
        for op, width, offset in [(0x0419, 30, 4), (0x041a, 14, 0),
                                  (0x041b, 14, 0), (0x043c, 14, 0)]:
            projection = layout(op, width, evidence=True)
            self.assertEqual([(f['encoding'], f['start'], f['end']) for f in projection['fields']],
                             [('actor', offset, offset + 4)])
            self.assertFalse(layout(op, width)['fields'])
            self.assertFalse(layout(op, width + 1, evidence=True)['fields'])
