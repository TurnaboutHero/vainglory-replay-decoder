"""Synthetic, independently framed checks for the all-record index."""

import math
from pathlib import Path
import struct
import tempfile
import unittest

from tests.test_native_inventory import anchor, packet
from vg.core.native_query import AuditedFrames
from vg.core.replay_input import ReplayInputError, numbered_sections, replay_sections
from vg.decoder_v2.record_ledger import Ledger


def index(*blocks):
    return Ledger(AuditedFrames(tuple(enumerate(blocks))))


class LedgerTests(unittest.TestCase):
    def test_same_clocks_are_ordered_within_sections_and_never_fused_across_them(self):
        first = anchor(0, 0)
        unknown = packet(0, 0xffff, b'abc')
        left = first + unknown + unknown + packet(2, 7)
        right = anchor(2, 1.75) + packet(2, 0xffff, b'd')
        book = index(left, right)
        self.assertEqual((len(book), book.tick_count), (6, 3))
        self.assertEqual([book.tick_bounds(i) for i in range(3)], [(0, 3), (3, 4), (4, 6)])
        p = book.position(2)
        self.assertEqual((p.section, p.index, p.offset, p.tick, p.tie),
                         (0, 2, len(first + unknown), 0, 2))
        self.assertEqual((p.payload_length, p.length, p.opcode), (3, 13, 65535))
        self.assertEqual(book.locate(0, p.offset), 2)
        self.assertEqual(book.position(4).projected_time, 1.75)
        self.assertEqual(book.position(4).tie, 0)
        self.assertEqual(book.reversals, 1)
        self.assertEqual(b''.join(book.wire(n) for n in range(6)), left + right)
        self.assertEqual(book.variants[(65535, 3)], 2)
        for n in (-1, 6):
            with self.assertRaises(IndexError):
                book.position(n)
        for tick in (-1, 3):
            with self.assertRaises(IndexError):
                book.tick_bounds(tick)
        for key in [(0, p.offset + 1), (0, len(left)), (2, 0), (1, -1)]:
            with self.assertRaises(KeyError):
                book.locate(*key)

    def test_framing_stops_at_first_bad_header_without_swallowing_next_section(self):
        good = packet(1, 0xffff, b'\x01\x02')
        for tail, kind in [
            (b'\x00' * 7, 'truncated_header'),
            (struct.pack('>fI', 1, 1) + good, 'invalid_width'),
            (struct.pack('>fI', 1, 2**32 - 1) + good, 'truncated_body'),
            (packet(math.inf, 7) + good, 'nonfinite_time'),
        ]:
            with self.subTest(kind=kind):
                book = index(good + tail, b'', good)
                self.assertEqual(len(book), 2)
                self.assertEqual(book.position(1).section, 2)
                self.assertIsNone(book.position(0).projected_time)
                self.assertEqual(book.issues[0],
                                 dict(section=0, offset=len(good), length=len(tail), reason=kind))
                self.assertEqual(book.issues[1]['reason'], 'empty_section')
                self.assertEqual(book.unframed, len(tail))
                self.assertEqual(book.size, 2 * len(good) + len(tail))
                self.assertEqual(book.tail(0), tail)
                self.assertEqual(book.framed_bytes, 2 * len(good))
                self.assertFalse(book.clock.valid)

    def test_mixed_and_record_only_keep_all_wire_rows(self):
        mixed = index(anchor(0, 10), anchor(2, 3))
        jumped = index(anchor(0, 0), anchor(2, 12))
        self.assertEqual(mixed.clock.status, 'mixed_segments')
        self.assertEqual(jumped.clock.status, 'record_order_only')
        for book in [mixed, jumped]:
            self.assertIsNone(book.position(0).projected_time)
            self.assertEqual(len(book), 2)
            self.assertEqual(book.unframed, 0)

    def test_signed_zero_huge_hole_and_gap_threshold(self):
        a = anchor(0, 0) + packet(-0.0, 0) + packet(5, 0) + packet(10.01, 0)
        book = index(a)
        self.assertEqual(book.position(1).timestamp_bits, 0x80000000)
        self.assertEqual(book.position(1).tick, 0)
        self.assertEqual(list(book.gaps), [3])
        self.assertEqual(book.tick_bounds(1), (2, 3))
        high = 2**64 - 1
        broken = Ledger(AuditedFrames(((0, a), (high, a))))
        self.assertEqual(broken.missing, [(1, high - 1)])
        self.assertEqual(broken.locate(high, 0), 4)
        self.assertNotEqual(book.scope, broken.scope)

    def test_numeric_discovery_does_not_relax_the_normal_reader(self):
        with tempfile.TemporaryDirectory() as base:
            files = [Path(base, f'game.{n}.vgr') for n in (0, 2, 10)]
            for path in reversed(files):
                path.touch()
            self.assertEqual(list(numbered_sections(files[0])), list(zip((0, 2, 10), files)))
            with self.assertRaises(ReplayInputError):
                replay_sections(files[0])
            Path(base, 'game.02.vgr').touch()
            with self.assertRaisesRegex(ReplayInputError, 'ambiguous'):
                numbered_sections(files[0])
