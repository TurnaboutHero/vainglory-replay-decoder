"""Synthetic ordered actor checks. No recorded game material."""
import struct
import unittest

from vg.analysis.score_context import ActorContext
from vg.analysis.score_evidence import ScoreEvidence
from vg.core.vgr_records import VGRRecord


def hero(i):
    p = bytearray(746)
    struct.pack_into('>III', p, 0, i+10, 0, i)
    p[15] = 1 if i < 4 else 2
    struct.pack_into('>I', p, 705, 1)
    return p


def attribute(i, code):
    return struct.pack('>IIfBBB7x', i, 0, 1., code, 0, 0)


class Run:
    def __init__(self, **kw):
        players = {i: 'P'+str(i) for i in range(1, 7)}
        ids = {v: (i+10, 1 if i < 4 else 2) for i, v in players.items()}
        self.scores = ScoreEvidence(players, identities=ids, **kw)
        self.context = ActorContext()
        self.index = self.section = 0
        for i in players:
            self.add(0., 0x03f3, hero(i))

    def add(self, t, op=0x1234, p=b'', *, gap=False):
        n = self.index
        self.index += 1
        record = VGRRecord(0, t, len(p)+2, op, memoryview(p))
        self.scores.observe(n, self.section, record, gap=gap)
        row = self.scores.rows.get(n, {})
        self.context.observe(n, self.section, record, self.scores, row, gap=gap)
        return n

    def pair(self, t, actor, target=1, value=-1.):
        return self.add(t, 0x041e, struct.pack('>IIf10x', target, actor, value))

    def event(self, t=6., source=6):
        return self.add(t, 0x0430, struct.pack('>II6x', 1, source))

    def counters(self, t=6., k=5, assists=(4,)):
        self.add(t, 0x041c, attribute(1, 42))
        self.add(t, 0x041c, attribute(k, 41))
        for i in assists:
            self.add(t, 0x041d, struct.pack('>IfBB4x', i, 1., 11, 0))


class ContextTests(unittest.TestCase):
    def test_only_earlier_inputs_no_source_or_future_selection(self):
        r = Run()
        r.pair(.999, 6)
        first = r.pair(1., 4)
        r.pair(1., 4)
        second = r.pair(5.75, 5)
        r.pair(6., 6)
        r.pair(6., 5)
        n = r.event()
        before = r.context.rows[n]['prior'].copy()
        self.assertEqual(before['inputs'], [['P4', first], ['P5', second]])
        self.assertEqual(before['tied'], ['P5', 'P6'])
        r.counters()
        self.assertTrue(r.context.summary()['pending'])
        next_row = r.add(6.2)
        self.assertEqual(r.context.rows[n], {'prior': before})
        m = r.context.rows[next_row]['check']
        self.assertTrue(m['equal'])
        self.assertEqual(m['opening'], n)
        c = r.context.counts
        self.assertEqual(c['earlier.hit'], 2)
        self.assertEqual(c['plus_tied.extra'], 1)
        self.assertEqual(c['plus_tied.hurts'], 1)
        self.assertEqual(c['short.missing'], 1)
        self.assertEqual(c['same_pair_repeat'], 1)
        self.assertEqual(c['tied_competition'], 1)
        self.assertIsNone(r.context.summary()['effect'])
        self.assertIsNone(r.context.summary()['causal_attribution'])

    def test_same_stamp_can_also_help_without_changing_prior(self):
        r = Run()
        r.pair(6., 5)
        n = r.event()
        r.counters(6.0625, assists=())
        z = r.add(6.07)
        c = r.context.counts
        self.assertEqual(r.context.rows[n]['prior']['inputs'], [])
        self.assertFalse(r.context.rows[z]['check']['equal'])
        self.assertEqual(c['plus_tied.helps'], 1)
        self.assertEqual(c['empty_prior'], 1)

    def test_opposite_sign_direction_target_and_indirect_positive(self):
        r = Run()
        r.pair(3., 4, 5, 2.)
        r.pair(3., 6, 1, 1.)
        r.pair(4., 1, 6)
        r.pair(5., 6, 2)
        r.pair(5., 5)
        r.event()
        r.counters()
        r.add(6.25)
        c = r.context.counts
        self.assertEqual(c['with_positive.helps'], 1)
        self.assertEqual(c['reverse_positive.missing'], 1)
        for name in ('reverse', 'positive', 'other'):
            self.assertEqual(c[name+'.extra'], 1)
        self.assertEqual(c['earlier.hit'], 1)
        self.assertEqual(c['earlier.missing'], 1)

    def test_hold_boundary_gap_reuse_invalid_and_partial(self):
        for fault in ('gap', 'section', 'width', 'reuse', 'lifetime', 'unresolved'):
            with self.subTest(fault=fault):
                r = Run()
                r.pair(5., 4)
                r.event()
                r.counters()
                if fault == 'gap':
                    r.add(14., gap=True)
                elif fault == 'section':
                    r.section = 1
                    r.add(6.)
                elif fault == 'width':
                    r.add(6., 0x041e, b'')
                elif fault == 'reuse':
                    r.add(6., 0x03f3, hero(4))
                elif fault == 'lifetime':
                    r.add(6., 0x0432, struct.pack('>I18x', 4))
                else:
                    r.pair(6., 4, 5, float('nan'))
                self.assertFalse(r.context.summary()['pending'])
                self.assertEqual(r.context.counts['checks'], 0)
                self.assertIn('hold', r.context.rows[r.index-1])

    def test_repeated_recipient_wrong_side_and_unobserved_outcomes(self):
        for players in ((4, 4), (5,), (2,)):
            r = Run()
            r.event()
            r.counters(assists=players)
            self.assertEqual(r.context.counts['stop.recipient'], 1)
        r = Run()
        r.event()
        r.add(7.)
        self.assertEqual(r.context.counts['stop.no_d'], 1)
        r = Run()
        r.event()
        r.add(6., 0x041c, attribute(1, 42))
        r.add(7.)
        self.assertEqual(r.context.counts['stop.no_k'], 1)
        self.assertEqual(r.context.counts['checks'], 0)
        r = Run()
        r.event()
        r.counters()
        self.assertEqual(r.context.counts['checks'], 0)
        self.assertTrue(r.context.summary()['pending'])

    def test_missing_lookback_disabled_and_preceding_lifetime(self):
        r = Run(unavailable='clock')
        r.event()
        self.assertFalse(r.context.rows)
        for t in (3., 5.):
            r = Run()
            r.event(t)
            self.assertEqual(r.context.counts['open'], 0)
        r = Run()
        r.add(5., 0x0432, struct.pack('>I18x', 4))
        r.event()
        self.assertEqual(r.context.counts['skip.history'], 1)

    def test_simultaneous_new_action_closes_the_old_group(self):
        r = Run()
        r.event()
        r.counters()
        stop = r.add(6., 0x0430, struct.pack('>II6x', 2, 4))
        self.assertEqual(r.context.rows[stop]['check']['stop'], 'action')
        self.assertEqual(r.context.counts['skip.lifetime'], 1)
        self.assertFalse(r.context.summary()['pending'])

    def test_empty_source_can_still_miss_and_future_inputs_never_fill_prior(self):
        r = Run()
        start = r.event(source=777)
        r.counters()
        stop = r.add(6.0625, 0x041c, attribute(3, 42))
        self.assertNotIn('check', r.context.rows[start])
        self.assertEqual(r.context.rows[stop]['check']['stop'], 'counter')
        self.assertEqual(r.context.counts['earlier.missing'], 2)
        self.assertEqual(r.context.counts['earlier.extra'], 0)
        self.assertEqual(r.context.counts['choices'], 3)

    def test_unexpected_first_counter_or_wrong_death_is_held(self):
        for player, attr, reason in ((2, 42, 'subject'), (5, 41, 'subject'), (1, 42, 'order')):
            with self.subTest(player=player, attr=attr):
                r = Run()
                r.event()
                r.add(6., 0x041c, attribute(player, attr))
                if reason == 'order':
                    r.add(6., 0x041d, struct.pack('>IfBB4x', 4, 1., 11, 0))
                self.assertEqual(r.context.counts['stop.'+reason], 1)
                self.assertEqual(r.context.counts['checks'], 0)

    def test_surplus_and_missing_inputs_are_counted_independently(self):
        r = Run()
        r.pair(5., 6)
        r.event()
        r.counters()
        r.add(6.25)
        c = r.context.counts
        self.assertEqual(c['checks'], 1)
        self.assertEqual(c['earlier.hit'], 0)
        self.assertEqual(c['earlier.extra'], 1)
        self.assertEqual(c['earlier.missing'], 2)

    def test_unknown_layout_holds_even_if_the_prefix_looks_complete(self):
        for op, size in ((0x041c, 15), (0x041d, 12), (0x0430, 8)):
            with self.subTest(op=op):
                r = Run()
                r.pair(4., 4)
                r.event()
                r.counters()
                end = r.add(6., op, bytes(size))
                self.assertEqual(r.context.rows[end]['hold']['reason'], 'width')
                self.assertEqual(r.context.counts['checks'], 0)
                self.assertFalse(r.context.history)
                self.assertEqual(r.scores.counts['held.width'], 1)

    def test_actor_index_only_retains_two_stamps_per_directed_pair(self):
        r = Run()
        for i in range(480):
            r.pair(1. + i/100., 4)
        self.assertEqual(len(r.context.history), 1)
        self.assertEqual(len(next(iter(r.context.history.values()))), 2)
        first = r.event()
        self.assertEqual(r.context.rows[first]['prior']['inputs'], [['P4', first-1]])
