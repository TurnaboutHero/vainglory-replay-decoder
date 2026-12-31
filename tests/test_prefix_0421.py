"""Synthetic framed observations, with no external files or gameplay labels."""
import struct
import unittest

from vg.analysis.prefix_0421 import compare_0421
from vg.core.native_query import AuditedFrames, GameTime, RecordTime


def record(opcode, payload, t=1):
    return struct.pack('>fIH', t, len(payload) + 2, opcode) + payload


def anchor(t=0, mode=b'*GameMode_5v5_demo*'):
    return record(0x046F, struct.pack('>64sfB', mode, t, 0), t)


def registration(definition=272, actor=21, other=42, width=126, t=1):
    p = bytearray(width)
    struct.pack_into('>I4xI', p, 0, definition, actor)
    struct.pack_into('>I', p, 112, other)
    return record(0x03F2, p, t)


def link(value=5.5, actor=21, other=42, key=9, width=30, tail=1, t=1):
    return record(0x0421, struct.pack('>IIIffI', key, other, actor, value, -1, tail)
                  + bytes(width-24), t)


def tagged(opcode, key, width=6, t=1):
    return record(opcode, struct.pack('>I', key) + bytes(width-4), t)


def frames(*sections, cutoff=None):
    return AuditedFrames(tuple(enumerate(sections)), cutoff)


class PrefixQuery(unittest.TestCase):
    def test_two_exact_signatures_and_swapped_control(self):
        for d, value, swap in ((272, 5.5, 7), (377, 7, 5.5)):
            src = frames(anchor() + registration(d) + link(value))
            r = compare_0421(src, 2)
            self.assertEqual((r.status, r.definition, r.registration, r.opening),
                             ('match', d, 1, 2))
            self.assertTrue(r.same_group)
            self.assertIsNone(r.next_word_equal)
            wrong = frames(anchor() + registration(d) + link(swap))
            self.assertEqual(compare_0421(wrong, 2).status, 'conflict')

    def test_group_is_observed_not_mandatory(self):
        src = frames(anchor(mode=b'*GameMode_HF_demo*') + registration() + link(t=1.026))
        r = compare_0421(src, 2)
        self.assertEqual((r.status, r.same_group), ('match', False))

    def test_strictly_earlier_and_no_future_veto(self):
        self.assertEqual(compare_0421(frames(anchor() + link() + registration()), 1).status,
                         'withheld')
        src = frames(anchor() + registration() + link() + tagged(0x0423, 9) + registration())
        self.assertEqual(compare_0421(src, 2).status, 'match')

    def test_each_reference_and_the_layout_must_match(self):
        for start, target in ((registration(other=91), link()),
                              (registration(actor=12), link()),
                              (registration(378), link()),
                              (registration(width=122), link()),
                              (registration(), link(width=29)),
                              (registration(), link(key=0)),
                              (registration(other=0), link(other=0)),
                              (registration(actor=0xFFFFFFFF), link(actor=0xFFFFFFFF)),
                              (registration(), link(value=5.50001))):
            with self.subTest(size=len(target)):
                r = compare_0421(frames(anchor() + start + target), 2)
                self.assertNotEqual(r.status, 'match')
                self.assertIsNone(r.definition)

    def test_unsupported_width_reuse_and_close(self):
        for obstacle in (registration(), tagged(0x040B, 21), tagged(0x0423, 9),
                         tagged(0x03F1, 3), tagged(0x0422, 9, 30), link(),
                         tagged(0x040B, 100, 7), tagged(0x03F3, 1, 5)):
            r = compare_0421(frames(anchor() + registration() + obstacle + link()), 3)
            self.assertEqual(r.status, 'withheld')
        r = compare_0421(frames(anchor() + registration() + tagged(0x040B, 22) + link()), 3)
        self.assertEqual(r.status, 'match')

    def test_exact_first_group_prefix_excludes_next_word(self):
        prior = anchor() + registration() + link()
        for tail in (1, 2, 0xFFFFFFFF):
            src = frames(prior, anchor(2) + link(width=25, tail=tail, t=2))
            r = compare_0421(src, 4)
            self.assertEqual((r.status, r.registration, r.opening, r.definition,
                              r.next_word_equal), ('match', 1, 2, 272, tail == 1))

    def test_short_form_does_not_create_a_binding(self):
        prior = anchor() + registration() + link()
        for target in (link(t=2, width=25, value=7), link(t=2, width=25, key=10),
                       link(t=2, width=25, other=43), link(t=2, width=25, actor=99),
                       link(t=3, width=25)):
            self.assertNotEqual(compare_0421(frames(prior, anchor(2) + target), 4).status,
                                'match')
        src = frames(prior, anchor(2) + link(width=25, t=2), anchor(3) + link(width=25, t=3))
        self.assertEqual(compare_0421(src, 6).status, 'withheld')

    def test_preceding_boundary_interrupts_carry(self):
        prior = anchor() + registration() + link()
        current = anchor(2) + link(width=25, t=2)
        for stop in (tagged(0x0423, 9), tagged(0x040B, 21), registration(), link()):
            self.assertEqual(compare_0421(frames(prior + stop, current), 5).status, 'withheld')
        for stop in (tagged(0x0423, 9, t=2), tagged(0x040B, 21, t=2),
                     registration(t=2), link(width=25, t=2)):
            src = frames(prior, anchor(2) + stop + link(width=25, t=2))
            self.assertEqual(compare_0421(src, 5).status, 'withheld')

    def test_gap_and_audit_failures(self):
        start = anchor() + registration()
        self.assertEqual(compare_0421(frames(start + link(t=6)), 2).status, 'match')
        self.assertEqual(compare_0421(frames(start + link(t=6.1)), 2).status, 'withheld')
        crossed = frames(start + link(), anchor(7) + link(width=25, t=7))
        self.assertEqual(compare_0421(crossed, 4).status, 'withheld')
        for src in (frames(start + link() + b'\0'),
                    frames(start + link(t=0.99)),
                    frames(start + link(), anchor(2, b'*GameMode_HF_demo*')),
                    AuditedFrames(((1, start + link()),))):
            self.assertEqual(compare_0421(src, 2).status, 'withheld')

    def test_respect_cutoff_and_row_number(self):
        data = anchor() + registration() + link(t=2)
        for kind in (RecordTime, GameTime):
            self.assertEqual(compare_0421(frames(data, cutoff=kind(1)), 2).status, 'withheld')
            self.assertEqual(compare_0421(frames(data, cutoff=kind(2)), 2).status, 'match')
        for bad in (True, -1, 1.0):
            with self.assertRaises(ValueError):
                compare_0421(frames(data), bad)
        self.assertEqual(compare_0421(frames(data), 1).status, 'withheld')

    def test_snapshot_before_copy_is_a_guard_never_a_replacement(self):
        prior = anchor() + registration() + link()
        refresh = registration(width=122, t=2)
        end = link(width=25, t=2)
        src = frames(prior, anchor(2) + refresh + end)
        r = compare_0421(src, 5)
        self.assertEqual((r.status, r.registration, r.opening), ('match', 1, 2))
        for offset in (0, 4, 112, 116, 121):
            changed = bytearray(refresh)
            changed[10+offset] ^= 1
            src = frames(prior, anchor(2) + changed + end)
            self.assertEqual(compare_0421(src, 5).status, 'withheld')
        src = frames(prior, anchor(2) + refresh + refresh + end)
        self.assertEqual(compare_0421(src, 6).status, 'withheld')
        self.assertEqual(compare_0421(frames(anchor(), anchor(2) + refresh + end), 3).status,
                         'withheld')

    def test_all_positions_of_compact_row(self):
        prior = anchor() + registration() + link()
        for i in range(25):
            target = bytearray(link(width=25, t=2))
            target[10+i] ^= 1
            result = compare_0421(frames(prior, anchor(2) + target), 4)
            self.assertEqual(result.status == 'match', i >= 20, i)
            if i >= 20:
                self.assertEqual(result.next_word_equal, i == 24)

    def test_word_only_and_joint_valid_changes(self):
        # The other allowed code is one byte away. A correlated change to
        # the earlier definition as well cannot be distinguished here.
        first = frames(anchor() + registration() + link(7))
        other = frames(anchor() + registration(377) + link(7))
        result = compare_0421(first, 2)
        self.assertEqual((result.status, result.definition, result.registration, result.opening),
                         ('conflict', None, 1, 2))
        self.assertEqual(compare_0421(other, 2).definition, 377)

    def test_unknown_or_reserved_never_establishes_a_link(self):
        for d in (0, 0xFFFFFFFF, 999):
            self.assertEqual(compare_0421(frames(anchor() + registration(d) + link()), 2).status,
                             'withheld')
        for item in (link(other=21), link(value=float('nan')), link(value=float('inf'))):
            self.assertEqual(compare_0421(frames(anchor() + registration() + item), 2).status,
                             'withheld')
        self.assertEqual(compare_0421(frames(anchor() + link(width=25)), 1).status,
                         'withheld')
        self.assertEqual(compare_0421(frames(anchor()), 1).status, 'withheld')
