"""Only synthetic wire observations. Time and key comparisons have different targets."""
import json
import math
import struct
import unittest

from tests.test_combat_evidence import packet, unit
from tests.test_delayed_source import stream
from tests.test_status_windows import edit, end, mark, owners
from vg.analysis.combat_evidence import CombatEvidence
from vg.analysis.status_evidence import StatusEvidence
from vg.core.vgr_records import iter_records


def observe(*bodies, retain=True, gaps=(), unavailable=None, numbers=None):
    combat = CombatEvidence({7: 'P1'}, identities={'P1': (243, 1)},
                            retain=retain, unavailable=unavailable)
    model = StatusEvidence(combat, transitions=True)
    n = 0
    for section, body in enumerate(bodies):
        for record in iter_records(body):
            model.observe(n, numbers[section] if numbers else section, record, gap=n in gaps)
            n += 1
    baseline = stream(*bodies, gaps=gaps, retain=retain, unavailable=unavailable, sections=numbers)
    assert baseline.rows == model.rows and baseline.summary() == model.summary()
    return model.transitions


def cross_source():
    return (owners() + mark(0, peer=8, timer=4) + mark(1, 52, peer=8, timer=4, width=38)
            + mark(3, 53, timer=4, width=38))


def single(result):
    (records,) = result.rows.values()
    row, = records
    return row


class TimingTests(unittest.TestCase):
    def test_cross_peer_on_same_first_key_can_help_hurt_or_fail_both(self):
        order = cross_source()
        for value, before, after in [(3, False, True), (1, True, False), (2, False, False)]:
            heard = owners(4) + mark(4, peer=8, timer=value) + end()
            m = observe(order, heard)
            self.assertEqual(m.summary(), observe(order, heard, retain=False).summary())
            self.assertFalse(observe(order, heard, retain=False).rows)
            self.assertEqual(set(m.rows), {8})
            r = single(m)
            self.assertEqual((r['opening'], r['last'], r['repeat']), (2, 3, 7))
            self.assertEqual(r['timing']['candidate'], 4)
            self.assertEqual((r['timing']['v5'], r['timing']['estimate']), (1, 3))
            self.assertEqual((r['timing']['before'], r['timing']['after']), (before, after))
            c = m.summary()['counts']
            self.assertEqual(c['time.checks'], 1)
            self.assertEqual(c.get('time.helped', 0), after and not before)
            self.assertEqual(c.get('time.hurt', 0), before and not after)
            self.assertEqual(m.summary()['by_width']['34-38'], c)
            self.assertIsNone(m.summary()['effect'])
            self.assertIsNone(m.summary()['kill_credit'])
            json.dumps(m.summary(), allow_nan=False)
            json.dumps(m.rows, allow_nan=False)

    def test_not_retargeted_when_different_or_nonfinite_word_reappears(self):
        for body in (mark(4, 53, timer=3), mark(4, 52, peer=8, timer=3),
                     mark(4, peer=8, timer=math.inf), mark(4, 101, peer=8, timer=3)):
            m = observe(cross_source(), owners(4) + body + end())
            r = single(m)
            self.assertIsNone(r['timing']['after'])
            self.assertIsNone(r['timing']['before'])
            self.assertEqual(m.summary()['counts'].get('time.checks', 0), 0)
            self.assertEqual(m.summary()['counts']['windows'], 1)
            json.dumps(m.rows, allow_nan=False)

    def test_simultaneous_alternatives_do_not_propose_a_later_key(self):
        a = cross_source() + mark(3, 54, width=38, timer=4)
        r = single(observe(a, owners(4) + mark(4, peer=8, timer=3) + end()))
        self.assertEqual(r['timing']['reason'], 'signal_tie')
        self.assertIsNone(r['timing']['candidate'])
        self.assertEqual(r['key']['reason'], 'signal_tie')
        self.assertIsNone(r['key']['proposal'])

    def test_a_strictly_earlier_spawn_tie_is_not_a_key_binding(self):
        old = owners() + mark(0, peer=8, timer=4) + mark(0, 89, width=38)
        own = mark(1, 52, peer=8, timer=4, width=38)
        final = mark(3, 53, timer=4, width=38)
        heard = owners(4) + mark(4, peer=8, timer=3) + end()
        m = observe(old + own + final, heard)
        r = single(m)
        self.assertEqual(r['key']['reason'], 'contested')
        self.assertIsNone(r['key']['proposal'])
        self.assertTrue(r['timing']['prior_tie'])
        self.assertEqual(r['timing']['candidate'], 5)
        self.assertTrue(r['timing']['after'])
        self.assertEqual(r['timing']['wire_estimate'], 3)
        self.assertFalse(m.summary()['counts']['whole_section.after'])
        for tail in (mark(2, 89, width=38), mark(2, 0, width=38), edit(2, 0x445, key=89)):
            m = observe(old + own + tail + final, heard)
            r = single(m)
            self.assertEqual(r['timing']['reason'], 'contested')
            self.assertIsNone(r['timing']['candidate'])
            self.assertEqual(r['timing']['wire_estimate'], 3)

    def test_prior_conflict_cannot_be_reclassified_as_a_spawn_tie(self):
        a = (owners() + mark(0, peer=8) + mark(0, 0, width=38)
             + mark(0, 99, width=38) + mark(1, 52, peer=8, width=38)
             + mark(3, 53, width=38))
        r = single(observe(a, owners(4) + mark(4, peer=8) + end()))
        self.assertIsNone(r['timing']['candidate'])
        self.assertFalse(r['timing']['prior_tie'])
        self.assertEqual(r['timing']['reason'], 'contested')

    def test_same_time_within_signature_and_reused_key_not_a_v5_renewal(self):
        for tail in (mark(1, 53, width=22), mark(2, 52, width=38),
                     edit(2, 0x445, key=52), mark(2, 77, width=18, opcode=0x43e)):
            m = observe(owners() + mark(0) + mark(1, 52, width=22) + tail,
                        owners(4) + mark(4) + end())
            self.assertFalse(m.rows)


class SelectionTests(unittest.TestCase):
    def test_distinguish_first_presence_from_exact_middle_key_set_and_last_control(self):
        a = (owners() + mark(0, timer=1) + mark(2, 52, timer=4, width=22)
             + mark(3, 53, timer=4, width=22))
        for key, before, after, presence in [(52, False, True, True), (51, True, False, False),
                                             (53, False, False, True), (54, False, False, True)]:
            m = observe(a, owners(4) + mark(4, key, timer=3) + end())
            r = single(m)['key']
            self.assertEqual((r['v5'], r['proposal'], r['prior']), (2, 3, 2))
            self.assertEqual((r['before'], r['after']), (before, after))
            self.assertEqual(r['observed'], [7])
            self.assertEqual(r['switches'], 1)
            self.assertAlmostEqual(r['margin'], -1)
            self.assertIsNone(r['reason'])
            c = m.summary()['counts']
            self.assertEqual(c.get('presence.after', 0), presence)
            self.assertEqual(c.get('key.hurt', 0), before and not after)
            self.assertEqual(c.get('key.helped', 0), after and not before)
            self.assertEqual(c.get('key.last', 0), key == 53)

    def test_competing_peer_proposal_can_predict_no_repeat_of_this_signature(self):
        a = owners() + mark(0, 50, peer=8) + mark(1, width=22) + mark(2, 52, width=22)
        r = single(observe(a, owners(4) + mark(4, 50, peer=8) + end()))['key']
        self.assertEqual((r['v5'], r['selected'], r['narrow']), (3, 2, 3))
        self.assertEqual(r['observed'], [])
        self.assertIsNone(r['proposal'])
        self.assertIsNone(r['reason'])
        self.assertTrue(r['after'])
        self.assertFalse(r['before'])

    def test_edges_multi_signals_and_reuse_are_exposed_but_held(self):
        for initial, body, reason in [
            (1, mark(4), 'edge'),
            (1.03125, mark(4), 'edge'),
            (4, mark(4) + mark(4, 52), 'multiple_headers'),
            (4, mark(4) + mark(4, 88, width=38), 'header_signal'),
            (4, mark(4) + mark(4, 52, peer=8), 'header_conflict'),
            (4, mark(4) + edit(4, 0x445, key=52), 'header_update'),
        ]:
            with self.subTest(reason=reason):
                a = owners() + mark(0, timer=initial) + mark(1, 52, width=22)
                m = observe(a, owners(4) + body + end())
                r = single(m)['key']
                self.assertEqual(r['reason'], reason)
                self.assertIsNone(r['proposal'])
                self.assertIsNone(r['after'])
                c = m.summary()['counts']
                self.assertEqual(c.get('key.strict', 0), 0)
                self.assertEqual(c['key.before'], c['key.after'])

    def test_no_writes_or_backfill_at_cut_or_eof(self):
        a = cross_source()
        b = owners(4) + mark(4, peer=8)
        later = b + end()
        self.assertFalse(observe(a, b).rows)
        for kw in (dict(gaps=(5,)), dict(gaps=(8,)), dict(numbers=(0, 3)),
                   dict(unavailable='mixed_clock')):
            self.assertFalse(observe(a, later, **kw).rows)
        self.assertFalse(observe(a + end(4), later).rows)
        self.assertFalse(observe(a + packet(0x40b, struct.pack('>IH', 8, 0), 3.25), later).rows)
        self.assertFalse(observe(a, unit(4, definition=98) + unit(4, actor=9, definition=91)
                                 + mark(4, peer=8) + end()).rows)
        self.assertEqual(observe(a, later).rows, observe(a, later + end(6)).rows)


def with_pair(data, a, b):
    out = bytearray(data)
    struct.pack_into('>ff', out, 28, a, b)
    return bytes(out)


class AuxiliaryTests(unittest.TestCase):
    def test_positional_nonzero_vs_other_slot_and_wrong_layout(self):
        a = owners() + with_pair(mark(1, width=38), -.6, .8)
        b = owners(4) + with_pair(mark(4), -.6, .8) + end()
        c = observe(a, b).summary()['auxiliary']
        self.assertEqual(c['38.pair_nonzero'], 1)
        self.assertEqual(c['38.near_unit'], 1)
        for j in (18, 22):
            self.assertEqual(c[f'38.{j}.nz_checks'], 1)
            self.assertEqual(c[f'38.{j}.nz_equal'], 1)
            self.assertEqual(c.get(f'38.{j}.nz_swapped', 0), 0)
        bad = with_pair(mark(1, width=38), math.nan, 0)
        c = observe(owners() + bad, b).summary()['auxiliary']
        self.assertEqual(c['38.18.nonfinite'], 1)
        self.assertNotIn('38.18.nz_checks', c)
        self.assertFalse(observe(owners() + mark(1, width=22)).summary()['auxiliary'])

    def test_moved_or_stale_pairs_do_not_confirm_repetition(self):
        a = owners() + with_pair(mark(1, width=38), -2, 4)
        b = owners(4) + with_pair(mark(4), 4, -2) + end()
        c = observe(a, b).summary()['auxiliary']
        self.assertEqual(c['38.18.nz_swapped'], 1)
        self.assertEqual(c.get('38.22.nz_equal', 0), 0)
        c = observe(a + edit(1, 0x445), b).summary()['auxiliary']
        self.assertNotIn('38.18.nz_checks', c)
