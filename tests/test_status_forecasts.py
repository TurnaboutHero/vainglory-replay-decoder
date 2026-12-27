"""Pre-header hypotheses cannot depend on the next key or observed value."""
import math
import unittest

from tests.test_delayed_source import stream
from tests.test_status_windows import edit, mark, owners
from vg.analysis.status_forecasts import Forecasts


def plan(signals, *, stamp=5):
    model = stream(owners() + signals)
    old = model.windows.current
    return Forecasts(old, stamp, model.stamp).choose(old.keys[51])


class KeyChainTests(unittest.TestCase):
    def test_keep_then_switch_then_keep_an_intermediate_key(self):
        a = mark(0, timer=1.5) + mark(1, 52, timer=1, width=22)
        b = mark(3, 53, timer=3, width=22) + mark(4, 54, timer=2, width=22)
        p = plan(a + b)
        self.assertIsNone(p.owner.reason)
        self.assertEqual(p.owner.current.seq, 4)
        self.assertEqual(p.owner.before.seq, 3)
        self.assertEqual(p.owner.latest.seq, 5)
        self.assertEqual(p.owner.switches, 1)
        self.assertEqual(p.owner.margin, -1)
        self.assertFalse(p.owner.edge)
        self.assertEqual(p.owner.forecast(p.first), 4)
        self.assertIs(p.owner.current, p.narrow.current)
        self.assertEqual(p.source.seq, 5)
        self.assertEqual(p.v5, 1)

    def test_no_positive_tail_and_both_exact_and_near_expiry(self):
        for v in (2, 2.03125, 1.96875):
            with self.subTest(timer=v):
                p = plan(mark(0, timer=v) + mark(2, 52, width=22, timer=1))
                self.assertIsNone(p.owner.forecast(p.first))
                self.assertTrue(p.owner.edge)
                self.assertEqual(p.owner.switches, int(v <= 2))
        q = plan(mark(0) + mark(2, 52, width=22, timer=3))
        self.assertTrue(q.owner.edge)
        self.assertIsNone(q.owner.forecast(q.first))
        self.assertEqual(q.owner.long_forecast(q.first), q.first.seq)

    def test_latest_interval_and_max_interval_can_disagree(self):
        q = plan(mark(0) + mark(1, 52, width=38, timer=.5) + mark(3, 53, width=38, timer=4))
        self.assertEqual((q.owner.forecast(q.first), q.owner.long_forecast(q.first)), (4, 2))
        self.assertEqual(q.owner.margin, -1.5)

    def test_cross_peer_does_not_merge_keys_or_select_by_last_value(self):
        a = mark(0, peer=8, timer=1.5) + mark(1, 52, peer=8, width=38, timer=1.5)
        b = mark(2, 53, width=38, timer=1.5)
        p = plan(a + b, stamp=3)
        self.assertTrue(p.candidate)
        self.assertEqual((p.candidate.seq, p.v5, p.estimate), (4, -.5, .5))
        self.assertEqual(p.owner.forecast(p.first), 2)
        self.assertIsNone(p.narrow.forecast(p.first))
        other = plan(a + mark(3, 53, width=38, timer=1.5), stamp=4)
        self.assertEqual(other.owner.current.seq, 4)
        self.assertIsNone(other.owner.forecast(other.first))
        self.assertEqual(other.candidate.seq, 4)
        self.assertEqual(other.owner.switches, 1)

    def test_peer_and_kind_controls_are_not_owner_evidence(self):
        a = mark(0) + mark(1, 52, width=38)
        p = plan(a + mark(2, 53, width=38, owner=9) + mark(3, 54, width=38, owner=9, peer=8))
        self.assertIsNone(p.candidate)
        self.assertEqual((p.peer.seq, p.kind.seq, p.source.seq), (4, 5, 3))
        self.assertEqual(p.v5, p.estimate)
        self.assertEqual(p.reason, 'no_later_signal')

    def test_ties_conflicts_and_unstable_operands_veto_timing(self):
        base = mark(0, peer=8) + mark(1, 52, peer=8, width=38)
        for tail, reason in (
            (mark(1, 53, width=38), 'signal_tie'),
            (mark(2, 53, width=22), 'variant_change'),
            (mark(2, 53, width=38, count=9), 'quantity_change'),
            (mark(2, 53, width=38, timer=8), 'timer_change'),
            (mark(2, 53, width=38, timer=math.nan), 'nonpositive'),
            (mark(2, 53, width=38, peer=99), 'contested'),
            (mark(2, 53, width=38, peer=0), 'reserved_peer'),
            (mark(2, 53, width=38) + edit(3, 0x443, 2, key=53), 'edited'),
            (mark(2, 53, width=38) * 2, 'contested'),
        ):
            with self.subTest(reason=reason):
                p = plan(base + tail)
                self.assertIsNone(p.candidate)
                self.assertEqual(p.reason, reason)
                self.assertEqual(p.v5, p.estimate)

    def test_different_peers_share_only_the_eligible_suffix(self):
        from tests.test_combat_evidence import unit
        anchors = (owners() + unit(actor=10) + mark(0, peer=8) + mark(.5, 52, peer=8, width=38)
                   + mark(1, 53, width=38, timer=4) + mark(2, 54, width=38, timer=4)
                   + mark(3, 55, peer=10, width=38, timer=4))
        section = stream(anchors).windows.current
        for order in ((51, 53), (53, 51)):
            forecasts = Forecasts(section, 5, 3)
            rows = {k: forecasts.choose(section.keys[k]) for k in order}
            self.assertEqual(rows[51].reason, 'timer_change')
            self.assertIsNone(rows[51].candidate)
            self.assertEqual(rows[53].candidate.seq, section.keys[55].seq)

    def test_bad_intermediate_cannot_be_bridged(self):
        p = plan(mark(0) + mark(1, 52, width=22, timer=0) + mark(3, 53, width=22))
        self.assertEqual(p.narrow.reason, 'nonpositive')
        self.assertEqual(p.owner.reason, 'nonpositive')
        self.assertIsNone(p.owner.forecast(p.first))

    def test_a_tied_or_contested_owner_is_not_a_limited_peer_fallback(self):
        p = plan(mark(0) + mark(1, 52, width=22) + mark(1, 53, width=22, peer=8))
        self.assertIsNone(p.narrow.reason)
        self.assertEqual(p.owner.reason, 'signal_tie')
        self.assertIsNone(p.owner.forecast(p.first))
