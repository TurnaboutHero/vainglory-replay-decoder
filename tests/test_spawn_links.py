"""Only invented recordings. These checks concern serialized references."""
import json
from pathlib import Path
import struct
import tempfile
import unittest

from tests.test_impact_totals import S, T, header
from tests.test_native_inventory import packet
from vg.core.vgr_records import iter_records
from vg.decoder_v2.record_inspection import Inspection


UNIT = 0x20001  # same low word as two different roster actors
START = len(list(iter_records(header())))


def spawn(at=1, peer=S, *, unit=UNIT, width=126, tag=61, side=1, definition=90):
    payload = bytearray(width)
    struct.pack_into('>III', payload, 0, definition, 0, unit)
    struct.pack_into('>IB', payload, 112, peer, tag)
    payload[121] = side
    return packet(at, 0x03f2, payload)


def signal(at=1, peer=S, *, unit=UNIT, op=0x043e, width=22):
    return packet(at, op, struct.pack('>II', unit, peer) + bytes(width - 8))


def destroy(at=2, unit=UNIT):
    return packet(at, 0x040b, struct.pack('>IH', unit, 0))


def move(at=2, tag=61):
    return packet(at, 0x03f8, struct.pack('>Bff5x', tag, 1, 2))


class SpawnCases(unittest.TestCase):
    def files(self, *parts):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for i, part in enumerate(parts):
            Path(tmp.name, f'private-local.{i}.vgr').write_bytes(part)
        return Path(tmp.name, 'private-local.0.vgr')

    def check(self, *parts, record=START, packed=False):
        from vg.decoder_v2.spawn_links import spawn_report
        return spawn_report(Inspection(self.files(*parts), packed=packed), record=record)

    def test_first_peer_mismatch_is_final_despite_later_agreement(self):
        v = self.check(header() + spawn() + signal(peer=UNIT) + signal(2))
        self.assertEqual(v['status'], 'observed')
        self.assertEqual(v['counts']['long.signal.different'], 1)
        self.assertEqual(v['counts']['long.later.equal'], 1)
        self.assertEqual(v['counts']['long.signal.self'], 1)
        w = v['detail']
        self.assertEqual(w['binding'], 'roster')
        self.assertNotEqual(w['actor'], w['peer'])
        hit = w['checks']['signal']
        self.assertEqual(hit['status'], 'different')
        self.assertEqual(hit['at']['seq'], START + 1)
        self.assertEqual(hit['at']['tick'], w['at']['tick'])
        self.assertGreater(hit['at']['tie'], w['at']['tie'])
        self.assertIsNone(v['owner'])
        self.assertIsNone(v['kill_credit'])

    def test_prior_only_full_word_and_opposite_side_are_not_filtered(self):
        v = self.check(header() + spawn(peer=T) + signal(peer=T, op=0x043f, width=38))
        self.assertFalse(v['detail']['same_side_byte'])
        self.assertEqual(v['counts']['long.signal.equal'], 1)
        self.assertEqual(v['counts']['long.paired.peer'], 1)
        self.assertEqual(v['counts']['long.paired.rotated'], 0)
        self.assertEqual(v['detail']['peer_at']['opcode'], '03f3')

    def test_later_actor_cannot_repair_a_missing_reference(self):
        v = self.check(header() + spawn(peer=99) + spawn(2, unit=99, tag=62) + signal(2, 99))
        self.assertEqual(v['detail']['binding'], 'missing')
        self.assertIsNone(v['detail']['peer_at'])
        self.assertNotIn('long.signal.equal', v['counts'])

    def test_roster_and_other_subjects_are_separate(self):
        v = self.check(header() + spawn(unit=99) + spawn(peer=99, tag=62) + signal(peer=99),
                       record=START + 1)
        self.assertEqual(v['detail']['binding'], 'other')
        self.assertEqual(v['detail']['peer_at']['seq'], START)
        self.assertEqual(v['counts']['long.other.signal.equal'], 1)
        self.assertNotIn('long.paired.n', v['counts'])

    def test_reserved_self_and_earlier_removal_never_bind(self):
        for peer, why in [(0, 'zero'), (0xffffffff, 'sentinel'), (UNIT, 'self')]:
            with self.subTest(peer=peer):
                x = self.check(header() + spawn(peer=peer) + signal(peer=peer))
                self.assertEqual(x['detail']['binding'], why)
                self.assertIsNone(x['detail']['peer_at'])
        y = self.check(header() + spawn(unit=99) + destroy(2, 99) + spawn(3, 99) + signal(3, 99),
                       record=START + 2)
        self.assertEqual(y['detail']['binding'], 'closed')

    def test_duplicate_before_followup_and_removed_peer_withhold(self):
        x = self.check(header() + spawn() + spawn(2) + signal(2))
        self.assertEqual(x['detail']['closed_by'], 'repeated_actor')
        self.assertEqual(x['counts']['long.signal.withheld'], 2)
        y = self.check(header() + spawn(unit=99) + spawn(peer=99, tag=62) +
                       destroy(2, 99) + signal(3, 99), record=START + 1)
        self.assertEqual(y['counts']['long.other.signal.withheld'], 1)
        self.assertEqual(y['detail']['closed_by'], 'peer_destroy')

    def test_death_reference_is_not_a_destroy_marker(self):
        v = self.check(header() + spawn() + signal(2, op=0x0430, width=14) + signal(3))
        self.assertEqual(v['counts']['long.signal.equal'], 1)
        self.assertNotIn('long.destroy', v['counts'])

    def test_no_lookahead_for_status_or_other_pairs(self):
        x = self.check(header() + signal() + spawn() + signal(1, T, op=0x0415, width=14)
                       + signal(2, T, op=0x041e) + signal(3, S, op=0x041e), record=START + 1)
        self.assertEqual(x['counts']['long.play.different'], 1)
        self.assertEqual(x['counts']['long.input.different'], 1)
        self.assertEqual(x['detail']['checks']['signal']['status'], 'unobserved')
        self.assertEqual(x['detail']['next']['status'], 'open_end')

    def test_reassigned_tag_requires_distinct_id_and_a_prior_destroy(self):
        x = self.check(header() + spawn() + destroy() + move(2) + spawn(3, unit=23) + move(3),
                       record=START + 3)
        self.assertEqual(x['detail']['tag']['state'], 'reassigned')
        self.assertEqual(x['detail']['tag']['retired']['seq'], START + 1)
        self.assertEqual(x['detail']['tag']['first_use']['seq'], START + 4)
        self.assertEqual(x['counts']['tag.unbound'], 1)
        for between, why in [(destroy(3), 'tied'), (b'', 'collision')]:
            v = self.check(header() + spawn() + between + spawn(3, unit=23) + move(4),
                           record=START + 1 + int(bool(between)))
            self.assertEqual(v['detail']['tag']['state'], why)
            self.assertIsNone(v['detail']['tag']['first_use'])

    def test_next_header_exact_signature_independent_of_predicted_word(self):
        a = header() + spawn() + signal()
        b = header(4) + spawn(4, T, width=122) + signal(4, T, op=0x043f, width=34)
        x = self.check(a, b)
        self.assertEqual(x['detail']['next']['status'], 'different')
        self.assertEqual(x['counts']['short.header.equal'], 1)
        self.assertEqual(x['counts']['long.signal.equal'], 1)
        for field in (dict(tag=52), dict(definition=17), dict(side=2)):
            v = self.check(a, header(4) + spawn(4, width=122, **field))
            self.assertEqual(v['detail']['next']['status'], 'identity_change')

    def test_absence_reappearance_and_section_cut_are_distinct(self):
        a = header() + spawn()
        b = header(4) + spawn(4, width=122)
        self.assertEqual(self.check(a, header(4))['detail']['next']['status'], 'not_observed')
        y = self.check(a + destroy(), b)
        self.assertEqual(y['detail']['next']['status'], 'after_destroy')
        self.assertEqual(y['detail']['closed_by'], 'destroy')
        self.assertEqual(self.check(a, b + signal(4))['detail']['checks']['signal']['status'], 'unobserved')

    def test_compact_shot_tags_and_status_words_are_not_interchangeable(self):
        raw = struct.pack('>IIfHBBB5x', 61, 61, 0.0, 79, 61, 61, 255)
        v = self.check(header() + spawn() + packet(2, 0x040d, raw))
        self.assertEqual(v['detail']['tag']['first_use']['opcode'], '040d')
        self.assertEqual(v['detail']['tag']['uses'], 1)
        self.assertEqual(v['counts']['tag.reserved'], 1)
        self.assertEqual(v['detail']['checks']['signal']['status'], 'unobserved')

    def test_bad_order_missing_modes_bad_width_gap_and_truncation(self):
        a = header() + spawn()
        for pieces in [(a + b'\x01',), (a + signal(0),), (a + signal(2, width=23),),
                       (a + signal(7),), (header(mode=b'*GameMode_Test*') + spawn(),)]:
            with self.subTest(length=len(pieces[0])):
                v = self.check(*pieces, record=None)
                self.assertEqual(v['status'], 'withheld')
                self.assertTrue(v['reasons'])
                self.assertIsNone(v['detail'])
                self.assertEqual(v['counts'], {})

    def test_privacy_and_selection(self):
        raw = header() + spawn() + signal()
        for seq in (0, True, -1, START + 1, START + 2):
            with self.assertRaises(ValueError):
                self.check(raw, record=seq)
        x = self.check(raw)
        y = self.check(raw, record=None)
        self.assertEqual(x['counts'], y['counts'])
        self.assertIsNone(y['detail'])
        for word in ('certainly-not-for-export', 'private-local', 'sha256:', str(S), str(UNIT)):
            self.assertNotIn(word, json.dumps(x))

    def test_destroy_after_actor_reuse_does_not_belong_to_original_spawn(self):
        a = header() + spawn() + spawn(2, tag=62) + destroy(3)
        v = self.check(a, header(4) + spawn(4, width=122))
        self.assertIsNone(v['detail']['destroy'])
        self.assertEqual(v['detail']['next']['status'], 'cut')
        self.assertEqual(v['counts']['long.signal.withheld.repeated_actor'], 1)
        self.assertEqual(v['counts']['long.signal.withheld.invalid_actor'], 1)
        # A real earlier marker remains valid, even when the number reappears.
        z = self.check(header() + spawn() + destroy(2) + spawn(3, tag=62))
        self.assertEqual(z['detail']['destroy']['seq'], START + 1)

    def test_repeated_short_outside_header_is_still_unsupported(self):
        v = self.check(header() + spawn() + spawn(2, width=122))
        self.assertEqual(v['status'], 'withheld')
        self.assertEqual(v['reasons'], ['misplaced_short_spawn'])

    def test_separate_peer_misses_from_no_read_or_missing_actor(self):
        a = (header() + spawn() + signal(1, UNIT)
             + spawn(2, unit=51, tag=62) + signal(2, T, unit=51)
             + spawn(3, unit=52, tag=63) + signal(3, 0, unit=52)
             + spawn(4, 101, unit=53, tag=64) + spawn(5, unit=54, tag=65))
        c = self.check(a)['counts']
        self.assertEqual(c['long.nonreserved'], 5)
        for group in ['mismatch.self', 'mismatch.other', 'mismatch.reserved',
                      'signal.withheld.missing', 'signal.unobserved']:
            self.assertEqual(c['long.' + group], 1)
        self.assertEqual(c['long.signal.different'], 3)
        self.assertEqual(c['long.paired.n'], 3)
        self.assertEqual(c['long.paired.peer'], 0)

    def test_compact_reference_can_be_zero_and_reuse_stays_quarantined(self):
        a = bytearray(header())
        for i, rec in enumerate(iter_records(a), 1):
            if rec.opcode == 0x03f3:
                a[rec.offset + 10 + 745] = i
        v = self.check(bytes(a) + spawn(tag=0) + move(1, 0) + destroy(2)
                       + spawn(2, unit=22, tag=0) + destroy(3, 22)
                       + spawn(4, unit=23, tag=0) + move(4, 0))
        self.assertEqual(v['detail']['tag']['uses'], 1)
        self.assertEqual(v['counts']['tag.tied'], 1)
        self.assertEqual(v['counts']['tag.blocked'], 1)
        self.assertEqual(v['counts']['tag.ambiguous'], 1)
