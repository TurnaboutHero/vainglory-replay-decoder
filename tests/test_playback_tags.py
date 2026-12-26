"""Synthetic short-tag checks. Use deliberately colliding low words."""
import struct

from tests.test_impact_totals import S, header
from tests.test_native_inventory import packet
from tests.test_playback_links import Fragments
from tests.test_spawn_links import START, UNIT, destroy, move, signal, spawn
from vg.decoder_v2.record_playback import Playback
from vg.decoder_v2.spawn_links import spawn_report


def marker(t=2, a=61, b=67, flag=1):
    return packet(t, 0x048c, struct.pack('>BB4xB7x', a, b, flag))


PEER = 0x30001


def full(t=2, peer=PEER):
    return signal(t, peer, op=0x0415, width=14)


class TagTraceTests(Fragments):
    base = header() + spawn() + spawn(unit=PEER, tag=67, side=2)

    def read(self, tail):
        return Playback(self.view(self.base + tail), compact=True)

    def test_pair_uses_no_future_evidence_and_check_waits_for_group_end(self):
        k = START + 3
        view = self.view(self.base + full(peer=S) + marker() + full() + move() + move(3))
        control = spawn_report(view, event=k+2)
        c = Playback(view, compact=True)
        self.assertEqual(c.short[k], ('pair', START, START+1))
        self.assertEqual(c.short[k], self.read(full(peer=S) + marker()).short[k])
        self.assertNotIn(k, c.checks)
        self.assertNotIn(k + 1, c.checks)
        self.assertEqual(c.checks[k+2], [(k, 'equal', k+1)])
        self.assertEqual(c.tag_rows[k+2], [(0, 'first', START)])
        self.assertEqual(control['event']['references'][0]['spawn']['seq'], c.tag_rows[k+2][0][2])
        self.assertEqual(control, spawn_report(view, event=k+2))
        self.assertFalse(Playback(view).short)
        self.assertEqual(c.state(k+2), Playback(view).state(k+2))

    def test_order_missing_multiple_and_different(self):
        k = START+2
        c = self.read(marker() + marker(3) + 2*full(3) + marker(4) + full(4, S))
        self.assertEqual(c.checks[k], [(k, 'missing', None)])
        self.assertEqual(c.checks[k+3], [(k+1, 'multiple', None)])
        self.assertEqual(c.checks[k+5], [(k+4, 'different', k+5)])
        c = self.read(marker() + destroy(2, PEER) + full())
        self.assertEqual(c.checks[k+2], [(k, 'unresolved', None)])

    def test_shape_width_and_invalid_pair_are_held(self):
        k = START+2
        tail = marker(b=255, flag=0) + marker(b=255) + marker(flag=2) + packet(2, 0x048c, b'?')
        tail += marker(b=61) + marker(a=255) + spawn(2, unit=77, tag=62) + marker(b=62)
        c = self.read(tail)
        self.assertEqual(c.short[k], ('single', START, None))
        self.assertEqual([c.short[k+j][0] for j in (1, 2, 3, 4, 5, 7)],
                         ['flag', 'flag', 'width', 'sides', 'sentinel', 'sides'])
        self.assertFalse(c.checks)

    def test_strict_handoff_and_collision(self):
        k = START+2
        extra = dict(unit=77, tag=67, side=2)
        c = self.read(destroy(2, PEER) + spawn(2, **extra) + marker() +
                      destroy(3, 77) + spawn(4, unit=78, tag=67, side=2) + marker(4))
        self.assertEqual([c.short[k+j][0] for j in (2, 5)], ['ambiguous']*2)
        c = self.read(destroy(2, PEER) + spawn(3, **extra) + marker(3) + full(3, 77))
        self.assertEqual(c.short[k+2], ('pair', START, k+1))
        self.assertEqual(c.checks[k+3], [(k+2, 'equal', k+3)])
        c = self.read(spawn(2, **extra) + marker())
        self.assertEqual(c.short[k+1][0], 'ambiguous')
        c = self.read(destroy(2, PEER) + marker())
        self.assertEqual(c.refs[k][0], 'remove_request')
        self.assertEqual(c.short[k+1][0], 'retired')

    def test_reused_actor_short_cycles_and_unbound_are_never_assigned(self):
        k = START+2
        c = self.read(destroy(2, UNIT) + spawn(3) + marker(3))
        self.assertEqual(c.short[k+2][0], 'ambiguous')
        c = Playback(self.view(header() + marker(1) + spawn()), compact=True)
        self.assertEqual(c.short[START][0], 'missing')
        x = self.view(self.base, header(3) + marker(3))
        self.assertEqual(Playback(x, compact=True).short[len(x.book)-1][0], 'missing')

    def test_gap_and_late_failure_quarantine_entire_short_table(self):
        for view in (self.view(self.base + marker() + full() + move(9)),
                     self.view(self.base + marker() + full(), header(3, skin=18))):
            c = Playback(view, compact=True)
            self.assertEqual(c.short[START+2], ('withheld', None, None))
            self.assertFalse(c.tag_rows)
            self.assertFalse(c.checks)
            self.assertTrue(c.reference_hold)

    def test_projectile_operands_remain_ordered_even_if_equal(self):
        data = bytearray(22)
        data[14:17] = bytes((61, 61, 255))
        c = self.read(packet(2, 0x040d, data))
        self.assertEqual(c.tag_rows[START+2],
                         [(14, 'first', START), (15, 'first', START), (16, 'sentinel', None)])

    def test_reverse_lookup_is_over_reference_rows_only_and_stops_at_rebinding(self):
        data = bytearray(22)
        data[14:17] = bytes((67, 67, 61))
        extra = spawn(3, unit=77, tag=67, side=2)
        tail = (marker() + full() + move() + packet(2, 0x040d, data) + destroy(2, PEER)
                + extra + marker(3) + full(3, 77))
        c = self.read(tail)
        k = START + 2
        self.assertEqual(c.links(k + 3), (START+1, START))
        self.assertEqual(c.trace(START+1), [START+1, k, k+1, k+3, k+4])
        self.assertEqual(c.trace(k+5), [k+5, k+6, k+7])
        self.assertEqual(c.trace(START), [START, k, k+1, k+2, k+3, k+6, k+7])
        self.assertEqual(c.frame(k)['registrations_used'], c.links(k))
        self.assertNotIn('trace', c.frame(k))
        for n in (k, k+4):
            with self.assertRaises(ValueError):
                c.trace(n)
