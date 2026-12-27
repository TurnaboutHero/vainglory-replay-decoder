"""Invented timers in an ordinary synthetic recording. No screen-derived times."""
import struct
import unittest

from tests.test_native_inventory import anchor, packet
from vg.core.native_query import AuditedFrames
from vg.decoder_v2.record_ledger import Ledger


def spawn(owner, time, tag=11):
    payload = bytearray(746)
    struct.pack_into('>I4xI', payload, 0, tag, owner)
    payload[15] = 1 if owner % 2 else 2
    return packet(time, 0x03f3, payload)


def timer(time, owner, value, *, key=4, config=30, charge=1):
    body = struct.pack('>IIffB5x', owner, key, value, config, charge)
    return packet(time, 0x048a, body)


def edit(time=4, value=20, mode=1, key=4):
    return packet(time, 0x0428, struct.pack('>IIfBx', 1, key, value, mode))


def mark(time):
    return packet(time, 0xffff)


def book(*pieces):
    return Ledger(AuditedFrames(tuple(enumerate(pieces))))


def pair(*, delta=0, peers=(2, 3), update=None, insert=b'', trailing=b'', early=b'',
         later=b'', direct=14, charge=1, config=30, other=18, tag=11):
    old = anchor(0, 5) + spawn(1, 0) + timer(0, 1, 0)
    new = anchor(10, 15 + delta) + spawn(1, 10, tag) + timer(10, 1, direct, charge=charge, config=config)
    for i in peers:
        old += spawn(i, 0) + timer(0, i, 28)
        new += spawn(i, 10) + timer(10, i, 18 if i == 2 else other)
    old += early + mark(1) + mark(3) + (edit() if update is None else update) + insert + mark(8) + trailing
    return old, new + later


def check(*pieces, section=0):
    from vg.decoder_v2.elapsed_witness import elapsed_report
    return elapsed_report(book(*pieces), section=section)


def direct_row(report):
    row, = [r for r in report['detail']['rows'] if r['kind'] == 'direct']
    return row


class TimerEvidence(unittest.TestCase):
    def test_elapsed_corroborates_the_record_without_changing_the_projection(self):
        parts = pair(delta=.25, charge=0)
        out = check(*parts)
        self.assertEqual(out['status'], 'observed')
        self.assertFalse(out['can_score_capture'])
        self.assertEqual(out['counts']['header'], 2)
        d = direct_row(out)
        self.assertEqual(d['operand_elapsed'], 6)
        self.assertEqual(d['record_elapsed'], 6)
        self.assertEqual(d['projected_elapsed'], 6.25)
        self.assertTrue(d['byte16_changed'])
        self.assertEqual(d['interior']['seconds'], [4, 4])
        self.assertEqual(d['interior']['10ms'], dict(candidates=1, relation='inside', status='unique'))
        b = book(*parts)
        self.assertEqual(b.position(d['source']).tick, d['tick'])
        self.assertEqual(b.record(d['repeat']).opcode, 0x048a)
        self.assertEqual(b.position(d['source']).projected_time, 9)
        self.assertEqual(b.position(d['repeat']).projected_time, 15.25)

    def test_two_possible_stamps_do_not_choose_a_tick(self):
        d = direct_row(check(*pair(insert=mark(4.005))))
        self.assertEqual(d['interior']['10ms'], dict(candidates=2, relation='inside', status='multiple'))

    def test_neighbor_only_is_still_a_failed_comparison(self):
        d = direct_row(check(*pair(direct=14.03, insert=mark(4.03))))
        self.assertEqual(d['interior']['10ms'], dict(candidates=1, relation='outside', status='mismatch'))
        self.assertEqual(d['interior']['50ms']['status'], 'multiple')

    def test_no_tick_is_a_counterexample_even_with_positive_inputs(self):
        d = direct_row(check(*pair(direct=14.5)))
        self.assertEqual(d['interior']['10ms'], dict(candidates=0, relation='outside', status='mismatch'))

    def test_peer_range_partly_inside_is_not_a_hit(self):
        d = direct_row(check(*pair(direct=14.009, other=17.997)))
        self.assertEqual(d['interior']['10ms'], dict(candidates=1, relation='partial', status='partial'))

    def test_wider_tolerance_can_erase_uniqueness(self):
        info = direct_row(check(*pair(insert=mark(4.025))))['interior']
        self.assertEqual(info['10ms']['status'], 'unique')
        self.assertEqual(info['50ms']['status'], 'multiple')

    def test_conflicting_peer_is_never_discarded(self):
        part = check(*pair(peers=(2, 3, 4), other=17.95))
        self.assertEqual(direct_row(part)['interior']['withheld'], 'spread')
        self.assertEqual(part['counts']['interior.withheld.spread'], 1)

    def test_two_distinct_other_owners_are_required(self):
        a, b = pair(peers=(2,), early=timer(0, 1, 28, key=9) + timer(0, 2, 28, key=9))
        d = direct_row(check(a, b + timer(10, 1, 18, key=9) + timer(10, 2, 18, key=9)))
        self.assertEqual(d['interior'], dict(withheld='thin', other_owners=1, keys=2))

    def test_tie_ordinals_do_not_imply_distinct_ticks(self):
        a, b = pair(early=timer(0, 1, 0, key=7), insert=mark(4) + edit(key=7))
        report = check(a, b + timer(10, 1, 14, key=7))
        items = [d for d in report['detail']['rows'] if d['kind'] == 'direct']
        self.assertEqual([row['tie'] for row in items], [0, 2])
        self.assertEqual(len({row['tick'] for row in items}), 1)
        self.assertEqual([row['interior']['10ms']['candidates'] for row in items], [1, 1])

    def test_all_later_writes_at_the_target_stamp_matter_only_within_that_tie(self):
        for extra in (edit(10), timer(10, 1, 14), spawn(1, 10)):
            self.assertEqual(check(*pair(later=extra))['counts']['direct'], 0)
        self.assertEqual(check(*pair(later=edit(11) + spawn(1, 11)))['counts']['direct'], 1)

    def test_relative_mode_multiple_edits_short_and_unstable_config_are_held(self):
        for reason, settings in [
            ('old.mode', dict(update=edit(mode=0))), ('old.mode', dict(update=edit(mode=2))),
            ('old.multiple', dict(insert=edit())), ('old.multiple', dict(insert=edit(6))),
            ('old.outside_source', dict(update=edit(value=11))),
            ('old.outside_source', dict(update=edit(value=float('inf')))),
            ('old.outside_source', dict(update=edit(value=4097))),
            ('next.config', dict(config=20)), ('next.target_life', dict(tag=12)),
            ('next.target_numeric', dict(direct=float('nan'))),
            ('old.not_unique_start', dict(early=timer(0, 1, 0))),
            ('old.not_unique_start', dict(insert=timer(4, 1, 10))),
        ]:
            with self.subTest(reason=reason):
                report = check(*pair(**settings))
                self.assertEqual(report['held_keys']['direct.' + reason], 1)
                self.assertEqual(report['counts']['direct'], 0)

    def test_cuts_reuse_and_unresolved_charge_key_are_barriers(self):
        for op, width in ((0x03f2, 122), (0x03f3, 746), (0x0430, 14),
                          (0x0432, 22), (0x040b, 6), (0x0429, 14)):
            body = bytearray(width)
            struct.pack_into('>I', body, 8 if op in (0x03f2, 0x03f3) else 0, 1)
            out = check(*pair(insert=packet(6, op, body)))
            self.assertEqual(out['held_keys']['direct.old.source_life'], 1)

    def test_missing_repeat_and_zero_are_distinct(self):
        a, b = pair()
        out = check(a, anchor(10, 15))
        self.assertEqual(out['held_keys']['direct.next.missing'], 1)
        out = check(*pair(direct=0))
        self.assertEqual(out['counts']['direct'], 1)
        self.assertEqual(out['counts']['direct.record.10ms'], 0)

    def test_no_fallback_on_missing_snapshot_or_header_order(self):
        a, b = pair()
        out = check(a.replace(timer(0, 1, 0), b''), b)
        self.assertEqual(out['held_keys']['direct.old.no_start'], 1)
        out = check(a.replace(spawn(1, 0) + timer(0, 1, 0), timer(0, 1, 0) + spawn(1, 0)), b)
        self.assertEqual(out['held_keys']['direct.old.source_life'], 1)
        out = check(a, b.replace(timer(10, 1, 14), b'') + timer(11, 1, 14))
        self.assertEqual(out['held_keys']['direct.next.missing'], 1)

    def test_source_must_be_interior(self):
        a, b = pair(update=edit(6))
        self.assertEqual(check(*pair(early=edit(0), update=b''))['held_keys']['direct.old.edge'], 1)
        self.assertEqual(check(a[:-len(mark(8))], b)['held_keys']['direct.old.edge'], 1)

    def test_other_timer_unchanged_after_a_large_delta_remains_a_miss(self):
        a, b = pair()
        out = check(a, b.replace(timer(10, 2, 18), timer(10, 2, 28)))
        self.assertEqual(out['counts']['header.record.10ms'], 1)
        self.assertEqual(direct_row(out)['interior']['withheld'], 'spread')


class InputLimits(unittest.TestCase):
    def test_unknown_variant_rejects_the_edge_only(self):
        a, b = pair()
        for op in (0x0428, 0x03f3, 0x048a):
            self.assertEqual(check(a + packet(8, op), b)['held_sections'], {'width': 1})
            self.assertEqual(check(a, b + packet(10, op))['held_sections'], {'width': 1})
            self.assertEqual(check(a, b + packet(11, op))['status'], 'observed')

    def test_unsupported_time_coverage_is_not_extrapolated(self):
        a, b = pair()
        for reason, old, new in [
            ('gap', a[:-len(mark(8))], b), ('shared', a + mark(10), b),
            ('spacing', a, anchor(11.125, 15)), ('misplaced', a, mark(9) + b),
            ('startup', a.replace(anchor(0, 5), anchor(0, 0)), b),
            ('anchor_order', a, anchor(10, 5)), ('no_successor', a, None),
        ]:
            with self.subTest(reason=reason):
                report = check(old, new) if new else check(old)
                self.assertEqual(report['held_sections'], {reason: 1})
                self.assertEqual(report['status'], 'withheld')

    def test_unmapped_mixed_modes_and_bad_frames(self):
        a, b = pair()
        for new in (anchor(10, 21), anchor(10, 1), b[:-1], b'', b + b,
                    anchor(10, 15, b'*GameMode_HF_Ranked*'), anchor(10, 15, b'?')):
            out = check(a, new)
            self.assertEqual(out['status'], 'withheld')
            self.assertTrue(out['reasons'])
            self.assertNotIn('detail', out)

    def test_nonconsecutive_sections_and_bad_selectors(self):
        from vg.decoder_v2.elapsed_witness import elapsed_report
        a, b = pair()
        gapped = Ledger(AuditedFrames(((0, a), (2, b))))
        self.assertIn('missing_sections', elapsed_report(gapped)['reasons'])
        for bad in (-1, 2, True, '0', 1.0):
            with self.assertRaises(ValueError):
                elapsed_report(book(a, b), section=bad)

    def test_summary_never_pretends_to_cover_an_open_tail(self):
        report = check(*pair(), section=None)
        self.assertNotIn('detail', report)
        self.assertEqual(report['held_sections'], {'no_successor': 1})
        self.assertEqual(report['counts']['intervals'], 1)
        self.assertEqual(report['counts']['interior.10ms.unique'], 1)

    def test_float_resolution_and_section_length_limits(self):
        early, late = pair()
        self.assertEqual(check(early.replace(anchor(0, 5), anchor(0, 16380)),
                               late.replace(anchor(10, 15), anchor(10, 16390)))['held_sections'], {'resolution': 1})
        for interval in (9, 11):
            self.assertEqual(check(early, anchor(interval, 15))['counts']['intervals'], 1)

    def test_blind_duplicate_actors_are_never_bound_by_compatibility(self):
        old, new = pair()
        report = check(old, new + spawn(1, 10))
        self.assertEqual(report['held_keys']['direct.next.target_life'], 1)
        report = check(old, new + timer(10, 1, 20))
        self.assertEqual(report['held_keys']['direct.next.duplicate'], 1)

    def test_record_order_and_equal_endpoints_are_not_enough(self):
        a, b = pair()
        out = check(a + mark(7), b)
        self.assertIn('unmapped', out['reasons'])
        out = check(a, b + timer(10, 1, 14))
        self.assertNotIn('direct', out['counts'])

    def test_different_owner_edit_cannot_restore_a_missing_input(self):
        a, b = pair()
        updated = edit(key=8)
        out = check(a.replace(edit(), updated), b)
        self.assertEqual(out['held_keys']['direct.old.no_start'], 1)
        self.assertEqual(out['counts']['direct'], 0)
        self.assertEqual(out['counts']['header'], 2)
