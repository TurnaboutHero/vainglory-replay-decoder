"""Synthetic status words with support and contradiction in the same trace."""
import json
import math
import struct
import unittest

from tests.test_combat_evidence import packet, ref, unit
from tests.test_delayed_source import stream


def mark(t, key=51, *, owner=8, peer=9, kind=23, width=34, count=4, timer=10, opcode=None):
    body = struct.pack('>IIeIHH', owner, peer, timer, key, kind, count)
    return packet(opcode or (0x43e if width == 22 else 0x43f), body.ljust(width, b'\0'), t)


def edit(t, code, value=0, *, owner=8, key=51, tail=0):
    body = struct.pack('>II', owner, key)
    body += struct.pack('>fH' if code == 0x441 else '>IH', value, tail)
    return packet(code, body, t)


def owners(t=0, other=91):
    return unit(t) + unit(t, actor=9, definition=other)


def end(t=5):
    return packet(0x700, b'', t)


def compare(a, b=None, **kw):
    if b is None:
        b = mark(4, timer=6)
    return stream(owners() + a, owners(4) + b + end(), **kw)


def closed(model):
    return next(r['window'] for r in model.rows.values() if 'window' in r)


class StatusLinks(unittest.TestCase):
    def test_owner_prediction_has_a_peer_and_different_key_control(self):
        model = stream(owners() + mark(0, 21, owner=9, peer=8) + mark(0) + edit(1, 0x443, 7)
                       + edit(2, 0x445) + edit(3, 0x445))
        c = model.windows.counts
        self.assertEqual(c['443.owner_equal'], 1)
        self.assertEqual(c['443.shift_checks'], 1)
        self.assertEqual(c['443.shift_equal'], 0)
        self.assertEqual(c['443.peer_equal'], 0)
        self.assertEqual(c['445.owner_equal'], 2)
        self.assertEqual(model.rows[3]['status']['owner_spawn'], 0)
        self.assertEqual(model.rows[3]['status']['peer_spawn'], 1)
        self.assertEqual(model.rows[4]['status']['quantity_before'], 4)
        self.assertEqual(model.rows[4]['status']['quantity_after'], 7)
        self.assertEqual(model.rows[6]['status']['opening'], 3)
        self.assertEqual(model.rows[6]['status']['previous'], 5)
        self.assertEqual(model.rows[6]['status']['reason'], 'after_marker')
        self.assertIsNone(model.rows[6]['status']['quantity_after'])

    def test_duplicate_wrong_owner_and_unseen_update_do_not_repair(self):
        for feed, reason in [
            (edit(1, 0x443), 'unobserved'),
            (mark(0) + mark(1, width=22) + edit(2, 0x443), 'reused_key'),
            (mark(0) + edit(1, 0x443, owner=9) + edit(2, 0x443), 'owner_conflict'),
            (edit(1, 0x443) + mark(2, width=38), 'earlier_update'),
            (mark(0, peer=18), 'peer_missing'), (mark(0, key=0), 'reserved_key'),
            (mark(0, owner=0), 'owner_missing'), (mark(1), 'outside_header'),
            (mark(0) + edit(1, 0x441, float('inf')), 'unsupported_operand'),
            (mark(0) + edit(1, 0x445, 1), 'unsupported_operand'),
            (mark(0) + edit(1, 0x443, 1, tail=3), 'unsupported_operand'),
            (mark(0) + edit(1, 0x447, 5), 'underflow'),
            (mark(0) + ref(0x40b, 8) + edit(2, 0x443), 'lifetime'),
            (mark(0) + ref(0x432, 9, 22) + edit(2, 0x443), 'lifetime'),
            (mark(0) + ref(0x430, 8, 14) + edit(2, 0x443), 'lifetime'),
            (mark(0) + unit(1) + edit(2, 0x443), 'lifetime'),
            (mark(0) + edit(0, 0x443), 'same_tick'),
            (mark(1, width=22) + edit(2, 0x443) * 2, 'same_tick'),
            (mark(0, width=16), 'unsupported_width'),
            (mark(0, width=38, opcode=0x43e), 'unsupported_width'),
        ]:
            with self.subTest(reason=reason):
                model = stream(owners() + feed)
                self.assertEqual(model.rows[max(model.rows)]['status']['reason'], reason)
                json.dumps(model.rows, allow_nan=False)

    def test_no_future_in_prefix_and_no_invented_state_for_sentinels_or_short_form(self):
        start = owners() + mark(1, peer=0, width=22, timer=math.inf)
        one = stream(start)
        row = one.rows[2]['status']
        self.assertIsNone(row['quantity'])
        self.assertIsNone(row['timer'])
        self.assertEqual(row['timer_kind'], 'nonfinite')
        self.assertIsNone(row['peer_spawn'])
        self.assertTrue(row['reserved_peer'])
        self.assertEqual(one.rows[2], stream(start + edit(2, 0x443) + mark(3)).rows[2])
        self.assertIsNone(one.summary()['effect'])
        self.assertIsNone(one.summary()['expiry'])

    def test_markers_and_nonappearance_are_observations_not_deletions(self):
        absent = mark(4, 75)
        for events, group, present in [
            (b'', 'plain', True), (edit(1, 0x445), 'last445', False),
            (edit(1, 0x445), 'last445', True), (edit(1, 0x446), 'last446', False),
            (edit(1, 0x446) + edit(2, 0x441, 3), 'after446', True),
        ]:
            model = compare(mark(0) + events, mark(4) if present else absent)
            check, = closed(model)
            self.assertEqual(check['group'], group)
            self.assertEqual(check['repeat'] is not None, present)
            self.assertIsNone(check['reason'])
            self.assertNotIn('removed', check)
            self.assertEqual(model.windows.counts['strict.' + group + '.checks'], 1)
            self.assertEqual(model.windows.counts['strict.' + group + '.present'], int(present))
            if events:
                self.assertNotIn('timer', check)

    def test_same_section_gap_breaks_the_key_and_actor_scope(self):
        model = stream(owners() + mark(0) + edit(1, 0x443, 6) + edit(7, 0x443, 7)
                       + mark(8, 77, width=22), gaps=(4,))
        self.assertEqual(model.rows[3]['status']['quantity_after'], 6)
        self.assertEqual(model.rows[4]['status']['reason'], 'unobserved')
        self.assertNotIn('previous', model.rows[4]['status'])
        self.assertEqual(model.rows[5]['status']['reason'], 'owner_missing')
        self.assertEqual(model.windows.counts['boundary.cut'], 1)
        # A complete observation after the cut still cannot repair an earlier edit.
        self.assertNotIn('window', model.rows[4])

    def test_no_lookahead_through_unclosed_headers_gaps_or_lifetime_cuts(self):
        first = owners() + mark(0)
        second = owners(4) + mark(4)
        for model in [stream(first, second), stream(first, second + end(), gaps=(3,)),
                      stream(first, second + end(), gaps=(6,)), stream(first, second + end(), sections=(0, 2)),
                      stream(first + end(4), second + end()), stream(first, owners(4) + end()),
                      stream(first, second + end(), unavailable='invalid_record_order')]:
            self.assertFalse(any('window' in row for row in model.rows.values()))
            self.assertFalse(model.windows.counts['strict.plain.checks'])
        self.assertEqual(closed(stream(first, second + end()))[0]['repeat'], 5)
        self.assertIn('window', stream(first, second + end()).rows[6])
        for old, new in [
            (first, unit(4, extra=4) + unit(4, actor=9) + mark(4)),
            (first, owners(4, other=2) + mark(4)), (first, owners(4) + mark(4, kind=12)),
            (first, second + mark(4)), (first, second + edit(4, 0x441, 2)),
            (first, second + ref(0x430, 8, 14, 4)), (first + unit(1), second),
            (first + ref(0x40b, 8), second), (first + edit(0, 0x445), second),
        ]:
            model = stream(old, new + end())
            self.assertTrue(closed(model)[0]['reason'])
            self.assertEqual(model.windows.counts['strict.plain.checks'], 0)
        unusable = stream(first, owners(4) + mark(4, key=0) + end())
        self.assertEqual(closed(unusable)[0]['reason'], 'no_clean_header')
        held = stream(first, second + end(), retain=False)
        self.assertFalse(held.rows)
        self.assertEqual(held.summary(), stream(first, second + end()).summary())
