"""All fixtures synthetic. A same-side count does not assign a kill."""
import math
import struct
import unittest

from tests.test_event_witnesses import Feed, action, payload, resource, signed, spawn, unit
from vg.analysis.event_evidence import EventEvidence, groups


def start():
    return Feed(observer=EventEvidence)


def bundle(f, t=6, *, subject=4, source=2, assists=(5,)):
    a = f.add(t, *action(subject, source))
    d = f.add(t, *unit(subject, 42))
    f.add(t, *unit(source, 41))
    for who in assists:
        f.add(t, *unit(who, 11))
    last = f.add(t + .2)
    return a, d, last


class SideCounterTests(unittest.TestCase):
    def test_odd_assist_is_an_observation_even_if_excluded_by_normal_rules(self):
        f = start()
        before = f.add(1, *signed(4, 5, -1))
        a, d, last = bundle(f)
        self.assertNotIn('side_checks', f.observer.rows[before])
        check, = f.observer.rows[last]['side_checks']
        self.assertEqual((check['input'], check['action'], check['death']), (before, a, d))
        self.assertEqual(check['same'], ['P5'])
        self.assertEqual(check['elapsed'], 5)
        self.assertEqual(check['writes'], [['P2', d + 1], ['P5', d + 2]])
        self.assertTrue(check['found'])
        self.assertIsNone(f.observer.summary()['sides']['attribution'])
        self.assertIsNone(f.score.summary()['kill_credit'])
        self.assertIn('side-check', groups(f.observer.rows[last]))
        self.assertIn('event-review', groups(f.observer.rows[last]))

    def test_same_stamp_self_references_keep_order_and_alternate_codes(self):
        f = start()
        f.add(6, *signed(4, 4, -2, 7))
        _, _, last = bundle(f, source=4, assists=(5, 6))
        r, = f.observer.rows[last]['side_checks']
        self.assertEqual((r['elapsed'], r['code'], r['same']), (0, 7, ['P4', 'P5', 'P6']))
        self.assertEqual(f.observer.sides.counts['other.others'], 2)
        f = start()
        f.add(5, *signed(4, 5, -1))
        _, _, last = bundle(f, assists=(1,))
        r, = f.observer.rows[last]['side_checks']
        self.assertFalse(r['found'])
        self.assertEqual(r['same'], [])

    def test_no_backfill_past_overlap_or_truncated_tail(self):
        f = start()
        f.add(4, *signed(4, 5, -20))
        second = f.add(4, *signed(4, 6, -2))
        self.assertTrue(f.observer.rows[second]['side_blocked'])
        third = f.add(8, *signed(4, 5, -4))
        self.assertTrue(f.observer.rows[third]['side_blocked'])
        bundle(f, 9)
        self.assertFalse(f.observer.sides.counts['closed'])
        f = start()
        f.add(5, *signed(4, 5, -1))
        f.add(6, *action(4, 2))
        f.add(6, *unit(4, 42))
        f.add(6, *unit(2, 41))
        self.assertEqual(f.observer.sides.summary()['pending'], 1)
        self.assertEqual(f.observer.sides.counts['closed'], 0)

    def test_censor_conflicts_and_missing_observations(self):
        for reason in ('gap', 'lifetime', 'section', 'width', 'unresolved', 'timeout',
                       'repeated', 'subject', 'order', 'no_k', 'no_d', 'identity'):
            with self.subTest(reason=reason):
                f = start()
                f.add(1, *signed(4, 5, -10))
                if reason == 'section':
                    f.section += 1
                    f.start()
                elif reason == 'gap':
                    f.add(2, gap=True)
                elif reason == 'timeout':
                    bundle(f, 6.01)
                elif reason == 'width':
                    f.add(2, 0x041e, b'')
                elif reason == 'identity':
                    f.add(2, 0x03f3, spawn(5))
                elif reason == 'lifetime':
                    f.add(2, 0x040b, payload('I', 5, size=6))
                elif reason == 'unresolved':
                    f.add(2, *resource(4, 11, math.nan))
                elif reason == 'repeated':
                    bundle(f, assists=(5, 5))
                else:
                    f.add(2, *action(4, 2))
                    if reason != 'no_d':
                        f.add(2, *unit(5 if reason == 'subject' else 4, 42))
                    if reason == 'order':
                        f.add(2, *unit(1, 11))
                    f.add(2.2)
                self.assertEqual(f.observer.sides.counts['stop.' + reason], 1)
                self.assertFalse(f.observer.sides.counts['closed'])
                stop = next(r for r in f.observer.rows.values() if 'side_stops' in r)
                self.assertIn('event-held', groups(stop))

    def test_a_new_action_closes_the_previous_test_before_its_own_counters(self):
        f = start()
        f.add(1, *signed(4, 4, -5))
        f.add(1, *signed(6, 6, -5))
        for p in (4, 6):
            f.add(2, *action(p, 1))
            f.add(2, *unit(p, 42))
            f.add(2, *unit(1, 41))
            f.add(2, *unit(p, 11))
        f.add(2.2)
        rows = [v for g in f.observer.rows.values() for v in g.get('side_checks', [])]
        self.assertEqual([r['same'] for r in rows], [['P4'], ['P6']])

    def test_positive_reset_after_crossing_holds_only_the_threshold_check(self):
        f = start()
        f.add(6, *signed(4, 1, -180))
        f.add(6, *resource(4, 0, 100, mode=1))
        _, _, n = bundle(f, assists=(1,))
        item = f.observer.rows[n]['contact_check']
        self.assertIsNone(item['equal']['through'])
        self.assertFalse(item['equal']['all'])


class ControlTests(unittest.TestCase):
    def test_control_stops_and_observations_have_their_own_opening(self):
        from tests.test_event_witnesses import shot
        f = Feed(definition=243, observer=EventEvidence)
        i = f.add(1, *shot(1, 1, 5, 0, kind=93))
        j = f.add(1.2, *signed(5, 2, -2))
        k = f.add(6.1)
        events = f.observer
        self.assertEqual(events.rows[i]['relay']['kind'], 'control')
        self.assertEqual(events.groups(i), {'relay-control'})
        self.assertEqual(events.groups(j), {'relay-control'})
        self.assertIn('relay-control', events.groups(k))
        for seq, name in ((j, 'relay_checks'), (k, 'relay_stops')):
            for item in events.rows[seq][name]:
                self.assertEqual((item['kind'], item['opening']), ('control', i))
        self.assertNotIn('relay-root', events.groups(i))
        self.assertNotIn('relay-check', events.groups(j))
        self.assertNotIn('event-review', events.groups(j))
        self.assertFalse(events.summary()['relays']['pending'])

    def test_mixed_checks_stay_separate_on_one_closing_row(self):
        from tests.test_event_witnesses import shot
        f = Feed(definition=243, observer=EventEvidence)
        f.add(1, *shot(1, 1, 5, 0, kind=93))
        f.add(1.1, *shot(1, 1, 5, 0))
        j = f.add(2, *signed(5, 1, -2))
        self.assertEqual(f.observer.groups(j), {'relay-control', 'relay-check'})
        rows = f.observer.rows[j]['relay_checks']
        self.assertEqual({r['kind'] for r in rows}, {'direct', 'control'})
        self.assertTrue(all(r['equal'] for r in rows))
        self.assertEqual(len(rows), 6)


class FieldTests(unittest.TestCase):
    def test_binary32_fields_separate_wrong_word_from_unobserved_effects(self):
        from vg.analysis.endpoint_fields import differences
        change = differences('health', [1., 0., 20.], [1. + 2**-23, -0., 19.])
        self.assertEqual(change, [
            dict(field='hp', steps=1, direction='higher'),
            dict(field='pool4', steps=None, direction='sign'),
            dict(field='pool5', steps=2**19, direction='lower')])
        self.assertEqual(differences('credit', [4., 5.], [4., 5.]), [])
        self.assertEqual(differences('credit', [4., 5.], [4., 6.])[0]['field'], 'total')

    def test_only_mismatches_are_listed(self):
        f = start()
        f.add(2, *signed(4, 1, -25))
        f.section = 1
        f.start(P4=spawn(4, hp=125 + 2**-17, width=746))
        m, = [row['health_window'] for row in f.observer.rows.values() if 'health_window' in row]
        self.assertFalse(m['equal'])
        self.assertEqual(m['differences'], [dict(field='hp', direction='higher', steps=1)])
        self.assertEqual(m['predicted'][0], 125.)

    def test_isolate_direct_writes_and_prior_layout_without_backfilling(self):
        def entry(i, value):
            p = bytearray(spawn(i, width=746))
            struct.pack_into('>f', p, 346, value)
            return p

        f = start()
        x = f.add(2, *resource(4, 5, 12))
        y = f.add(2, *resource(4, 5, -2))
        f.add(3, *resource(4, 0, 1))
        f.add(5, *resource(4, 4, 9))
        f.section = 1
        f.start(P4=entry(4, 10))
        first = next(n for n, row in f.observer.rows.items() if 'pool_windows' in row)
        a, b = f.observer.rows[first]['pool_windows']
        self.assertFalse(a['equal'])
        self.assertTrue(a['unchanged'])
        self.assertEqual((b['first'], b['last'], b['count']), (x, y, 2))
        self.assertTrue(b['equal'])
        self.assertIsNone(b['prior_positive'])
        f.add(11, *resource(4, 5, -2))
        f.section = 2
        f.start(P4=entry(4, 8))
        f.add(21, *resource(5, 5, 9))
        f.section = 3
        f.start(P5=entry(5, 3))
        steps = [s for row in f.observer.rows.values() for s in row.get('pool_windows', []) if s['index'] == 5]
        self.assertEqual([v['prior_positive'] for v in steps], [None, None, first])
        self.assertFalse(steps[-1]['equal'])
        self.assertEqual(steps[-1]['predicted'], 9)
        self.assertNotEqual(steps[-1]['player'], b['player'])

    def test_no_direct_check_across_cuts_signed_impacts_or_tied_edges(self):
        for why in ('width', 'gap', 'signed', 'close_stamp', 'start_stamp'):
            f = start()
            f.add(0 if why == 'start_stamp' else 10 if why == 'close_stamp' else 1, *resource(4, 4, 2))
            if why == 'gap':
                f.add(2, gap=True)
            if why == 'width':
                f.add(2, 0x041d, b'')
            if why == 'signed':
                f.add(2, *signed(4, 2, -1))
            f.section = 1
            f.start()
            self.assertFalse(any('pool_windows' in r for r in f.observer.rows.values()), why)

    def test_nonzero_word_in_an_unsupported_header_is_not_prior_support(self):
        f = start()
        f.section = 1
        bad = bytearray(spawn(4, width=746))
        struct.pack_into('>f', bad, 54, 1.)
        struct.pack_into('>f', bad, 346, 50.)
        f.start(P4=bad)
        f.section = 2
        f.start()
        f.add(21, *resource(5, 5, 10))
        f.add(22, *signed(5, 2, -2))
        f.section = 3
        f.start()
        m, = [row['health_window'] for row in f.observer.rows.values() if 'health_window' in row]
        self.assertGreater(m['predicted'][2], 0)
        self.assertIsNone(m['prior_pool5'])
        self.assertFalse(m['near_edge'])

    def test_close_to_an_edge_does_not_change_exact_arithmetic(self):
        f = start()
        f.add(.05, *signed(4, 1, 4))
        f.add(8, *resource(4, 0, -4))
        f.section = 1
        f.start()
        m, = [row['health_window'] for row in f.observer.rows.values() if 'health_window' in row]
        self.assertTrue(m['near_edge'])
        self.assertTrue(m['equal'])
        self.assertEqual(m['differences'], [])
