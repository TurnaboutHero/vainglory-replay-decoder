import struct
import unittest

from vg.analysis.combat_evidence import CombatEvidence
from vg.analysis.event_contacts import Contacts
from vg.analysis.score_context import ActorContext
from vg.analysis.score_evidence import ScoreEvidence
from vg.core.vgr_records import VGRRecord


def payload(kind, *fields, size):
    return struct.pack('>' + kind, *fields).ljust(size, b'\0')


def spawn(actor, hp=150, team=None, definition=None, tag=None, width=750):
    side = team or (1 if actor <= 3 else 2)
    p = bytearray(width)
    struct.pack_into('>III', p, 0, definition or 100 + actor, 0, actor)
    p[15] = side
    struct.pack_into('>3f', p, 18, 3 * actor, 0, actor + 1)
    struct.pack_into('>2f', p, 42, hp, 200)
    struct.pack_into('>I', p, 705, 1)
    p[745] = actor if tag is None else tag
    return bytes(p)


def signed(subject, source, value, code=10):
    return 0x041e, payload('IIfHBB', subject, source, value, code, 1, 0, size=22)


def action(subject, source):
    return 0x0430, payload('II', subject, source, size=14)


def unit(actor, index):
    if index in (41, 42):
        return 0x041c, payload('IIfBBB', actor, 0, 1, index, 0, 0, size=22)
    return resource(actor, index, 1)


def resource(actor, index, amount, mode=0):
    return 0x041d, payload('IfBBBB', actor, amount, index, mode, 1, 0, size=14)


class Feed:
    def __init__(self, *, definition=101, retain=True, observer=None):
        self.n = 0
        self.section = 0
        self.names = {i: 'P' + str(i) for i in range(1, 7)}
        self.ids = {name: (definition if i == 1 else 100 + i, 1 if i <= 3 else 2)
                    for i, name in self.names.items()}
        self.score = ScoreEvidence(self.names, identities=self.ids)
        self.prior = ActorContext()
        self.combat = CombatEvidence(self.names, identities=self.ids)
        self.observer = observer(self.score) if observer else Contacts(retain=retain)
        self.start()

    def start(self, **overrides):
        for i in self.names:
            p = spawn(i, definition=self.ids[self.names[i]][0], width=746 if self.section else 750)
            self.add(self.section * 10, 0x03f3, overrides.get(self.names[i], p))

    def add(self, t, op=0x0990, p=b'', gap=False):
        i = self.n
        self.n += 1
        r = VGRRecord(0, t, len(p) + 2, op, p)
        self.score.observe(i, self.section, r, gap=gap)
        self.prior.observe(i, self.section, r, self.score, self.score.rows.get(i, {}), gap=gap)
        self.combat.observe(i, self.section, r, gap=gap)
        self.observer.observe(i, self.section, r, self.score, self.combat,
                              self.prior.rows.get(i, {}), gap=gap)
        return i


def finish(f, *, missing=False):
    start = f.add(6, *action(4, 2))
    f.add(6, *unit(4, 42))
    if not missing:
        f.add(6, *unit(2, 41))
        f.add(6, *unit(1, 11))
    end = f.add(6.2)
    return start, end


class ContactTests(unittest.TestCase):
    def test_prefix_does_not_use_later_recipients(self):
        f = Feed()
        f.add(2, *signed(4, 1, -50))
        crossing = f.add(6, *signed(4, 2, -100))
        extra = f.add(6, *signed(4, 3, -80))
        start, stop = finish(f)
        prior = f.observer.rows[start]['contact']
        self.assertNotIn('actual', prior)
        self.assertEqual(prior['through'], ['P1', 'P2'])
        self.assertEqual(prior['zero'], crossing)
        self.assertEqual(prior['rows'], [[crossing, 'P2'], [extra, 'P3']])
        check = f.observer.rows[stop]['contact_check']
        self.assertEqual(check['surplus'], ['P3'])
        self.assertEqual(check['after_zero'], ['P3'])
        self.assertTrue(check['equal']['through'])
        self.assertFalse(check['equal']['all'])
        self.assertTrue(check['equal']['first'])
        self.assertFalse(check['equal']['last'])
        self.assertIsNone(f.observer.summary()['kill_credit'])

    def test_missing_health_or_no_zero_abstains(self):
        for kind in ('capacity', 'positive'):
            f = Feed()
            f.add(2)
            if kind == 'capacity':
                f.add(4, 0x0434, payload('I', 4, size=14))
            f.add(6, *signed(4, 2, -95))
            f.add(6, *signed(4, 1, -60 if kind == 'capacity' else -5))
            start, end = finish(f)
            self.assertIsNone(f.observer.rows[start]['contact']['through'])
            self.assertIsNone(f.observer.rows[end]['contact_check']['equal']['through'])
            self.assertTrue(f.observer.rows[end]['contact_check']['equal']['all'])

    def test_two_senders_can_both_precede_zero(self):
        f = Feed()
        f.add(2)
        f.add(6, *signed(4, 1, -20))
        f.add(6, *signed(4, 2, -160))
        f.add(6, *signed(4, 1, -20))
        _, end = finish(f)
        check = f.observer.rows[end]['contact_check']
        self.assertTrue(check['equal']['through'])
        self.assertEqual(check['surplus'], [])
        self.assertFalse(check['equal']['first'])

    def test_omitting_a_late_sender_can_lose_a_real_counter_recipient(self):
        f = Feed()
        f.add(2)
        f.add(6, *signed(4, 2, -150))
        f.add(6, *signed(4, 1, -20))
        _, end = finish(f)
        check = f.observer.rows[end]['contact_check']
        self.assertFalse(check['equal']['through'])
        self.assertTrue(check['equal']['all'])
        self.assertEqual(check['after_zero'], ['P1'])
        self.assertEqual(f.observer.counts['multi.through.worse'], 1)

    def test_repeated_crossing_after_a_set_is_not_a_unique_origin(self):
        f = Feed()
        f.add(2)
        f.add(6, *signed(4, 1, -150))
        f.add(6, *resource(4, 0, 10, mode=1))
        f.add(6, *signed(4, 2, -20))
        start, _ = finish(f)
        self.assertIsNone(f.observer.rows[start]['contact']['zero'])

    def test_missing_counter_pending_and_gap_are_not_failures(self):
        f = Feed()
        f.add(2)
        f.add(6, *signed(4, 2, -155))
        f.add(6, *signed(4, 1, -30))
        start, end = finish(f, missing=True)
        self.assertIn('contact', f.observer.rows[start])
        self.assertIn('contact_hold', f.observer.rows[end])
        self.assertEqual(f.observer.counts['multi.checks'], 0)
        f = Feed()
        f.add(5)
        f.add(6, *signed(4, 1, -60))
        f.add(6, *signed(4, 2, -160))
        start = f.add(6, *action(4, 1))
        self.assertTrue(f.observer.summary()['pending'])
        f.add(12, gap=True)
        self.assertFalse(f.observer.summary()['pending'])
        self.assertEqual(f.observer.counts['multi.checks'], 0)
        self.assertNotIn('contact_check', f.observer.rows[start])


def shot(a, b, c, value, kind=94):
    return 0x040d, payload('IIfHBBB', 7, 8, value, kind, a, b, c, size=22)


def play(a, b, choice=2):
    return 0x0415, payload('IIB', a, b, choice, size=14)


class RelayTests(unittest.TestCase):
    def feed(self, **kwargs):
        from vg.analysis.event_relay import Relays
        f = Feed(definition=kwargs.pop('definition', 243))
        f.observer = Relays(**kwargs)
        f.section += 1
        f.start()
        return f

    def test_distinct_contacts_and_order_are_exposed_without_attribution(self):
        f = self.feed()
        p = f.add(10.2, *play(1, 4))
        s = f.add(11, *shot(1, 1, 4, 0))
        m = f.add(12, *signed(4, 1, -32))
        n = f.add(12, *shot(1, 4, 5, 1))
        r = f.observer.rows[n]['relay']
        self.assertNotIn('outcome', r)
        self.assertEqual(r['previous']['seq'], s)
        self.assertTrue(r['previous']['equal'])
        self.assertEqual(r['prior_input'], m)
        self.assertEqual(f.observer.rows[s]['relay']['previous']['seq'], p)
        n1 = f.add(12.5, *signed(5, 1, -12))
        n2 = f.add(12.5, *signed(6, 4, -5))
        checks = f.observer.rows[n1]['relay_checks']
        self.assertEqual({c['name'] for c in checks if c['opening'] == n}, {'first', 'target', 'source'})
        outcome = f.observer.rows[n2]['same_side']
        self.assertTrue(outcome['relay']['equal'])
        self.assertEqual(outcome['relay']['target'], 'other')
        self.assertIsNone(f.observer.summary()['cast_success'])

    def test_first_wrong_target_not_replaced_and_actor_must_match(self):
        f = self.feed()
        f.add(11, *play(1, 6))
        p = f.add(12, *shot(1, 1, 4, 0))
        self.assertFalse(f.observer.rows[p]['relay']['previous']['equal'])
        n = f.add(13, *shot(1, 4, 5, 1))
        first = f.add(13, *signed(5, 2, -1, 5))
        wrong = f.add(13.2, *signed(5, 3, -5))
        f.add(13.3, *signed(5, 1, -5))
        premature = f.add(13.4, *signed(4, 5, -10))
        f.add(13.5, *signed(4, 4, -10))
        tests = [v for i in (first, wrong) for v in f.observer.rows[i]['relay_checks'] if v['opening'] == n]
        self.assertEqual([(v['name'], v['equal'], v['tied']) for v in tests],
                         [('first', False, True), ('target', False, False)])
        self.assertFalse(f.observer.rows[premature]['same_side']['relay']['equal'])
        c = f.observer.counts
        self.assertEqual(c['relay.target.hit'], 0)
        self.assertEqual(c['relay.target.checks'], 1)
        self.assertEqual(c['relay.side.checks'], 1)
        self.assertEqual(c['relay.side.alternative_c'], 1)

    def test_scope_drops_gap_width_reused_tags_and_other_definitions(self):
        for op, p in [(0x040b, payload('I', 5, size=6)), (0x0432, payload('I', 1, size=22)),
                      (0x03f3, spawn(5, width=746)), (0x041e, bytes(9)),
                      (0x03f2, bytes(116) + bytes([4]) + bytes(5))]:
            f = self.feed()
            f.add(11, *shot(1, 4, 5, 1))
            f.add(11.1, op, p)
            f.add(11.2, *signed(5, 1, -5))
            self.assertEqual(f.observer.counts['relay.target.checks'], 0, op)
        f = self.feed(definition=108)
        f.add(11, *shot(1, 4, 5, 1))
        self.assertEqual(f.observer.counts['relay.open'], 0)
        f = self.feed()
        f.add(11, *shot(1, 4, 5, 1))
        f.add(17, gap=True)
        self.assertFalse(f.observer.summary()['pending'])
        self.assertEqual(f.observer.counts['relay.side.absent'], 0)

    def test_coverage_includes_the_end_and_counts_later_absences(self):
        f = self.feed()
        f.add(11, *shot(1, 4, 5, 1))
        self.assertTrue(f.observer.summary()['pending'])
        f.add(16, *signed(5, 1, -10))
        f.add(16.001, *signed(4, 4, -10))
        self.assertEqual(f.observer.counts['relay.side.absent'], 1)
        self.assertEqual(f.observer.counts['relay.target.hit'], 1)
        self.assertFalse(f.observer.summary()['pending'])

    def test_timestamp_ties_report_order_but_never_increase_later_hits(self):
        f = self.feed()
        f.add(11, *shot(1, 4, 5, 1))
        same = f.add(11, *signed(5, 4, -5))
        self.assertTrue(f.observer.rows[same]['same_side']['relay']['tied'])
        self.assertEqual(f.observer.counts['relay.side.tied'], 1)
        self.assertEqual(f.observer.counts['relay.side.later_hit'], 0)
        f.add(11, *signed(5, 1, -1))
        self.assertEqual(f.observer.counts['relay.target.hit'], 0)

    def test_multiple_launches_and_self_contacts(self):
        f = self.feed()
        f.add(10.1, *play(1, 4))
        f.add(10.2, *play(1, 5))
        i = f.add(11, *shot(1, 1, 5, 0))
        self.assertIsNone(f.observer.rows[i]['relay']['previous'])
        f.add(12, *shot(1, 4, 5, 1))
        f.add(12.1, *shot(1, 6, 5, 1))
        f.add(12.2, *signed(6, 6, -10))
        self.assertEqual(f.observer.counts['relay.side.checks'], 0)
        self.assertEqual(f.observer.counts['side.self'], 1)
        self.assertEqual(f.observer.counts['relay.stop.overlap'], 1)

class ReturnTests(unittest.TestCase):
    def begin(self):
        from vg.analysis.event_returns import Returns
        f = Feed()
        f.observer = Returns()
        f.section = 1
        f.start(P4=spawn(4, hp=0, width=746))
        return f

    def test_d_pair_does_not_cross_an_untested_header(self):
        f = self.begin()
        a = f.add(11, *action(4, 1))
        d = f.add(11, *unit(4, 42))
        f.section = 2
        f.start(P4=spawn(4, hp=0, width=746))
        v = f.add(24, 0x0432, payload('Ifff', 4, 10, 0, 20, size=22))
        row = f.observer.rows[v]['return_vector']
        self.assertEqual((row['status'], row['action'], row['death']), ('paired', a, d))
        self.assertIsNone(row['initial_xz'])
        f.section = 3
        f.start(P4=spawn(4, hp=200, width=746))
        self.assertEqual(f.observer.counts['0432.zero.cap'], 1)
        self.assertIsNone(f.observer.summary()['respawn'])
        f.add(31, *action(4, 1))
        f.add(31, *unit(4, 42))
        f.section = 5
        f.start()
        v = f.add(51, 0x0432, payload('I', 4, size=22))
        self.assertEqual(f.observer.rows[v]['return_vector']['status'], 'no_pair')

    def test_ties_repeats_gaps_and_other_changes_are_not_a_reset(self):
        for why in ('tie', 'duplicate', 'gap', 'lifetime', 'skin'):
            f = self.begin()
            f.add(11, *action(4, 1))
            f.add(11, *unit(4, 42))
            if why == 'duplicate':
                f.add(11, *unit(4, 42))
            if why == 'lifetime':
                f.add(12, 0x040b, payload('I', 4, size=6))
            if why == 'skin':
                f.section = 2
                p = bytearray(spawn(4, width=746))
                p[7] = 9
                f.start(P4=bytes(p))
            f.add({'skin': 21, 'tie': 11}.get(why, 13), 0x0432,
                  payload('I', 4, size=22), gap=why == 'gap')
            self.assertEqual(f.observer.counts['0432.paired'], 0)
        f = self.begin()
        f.add(11, 0x0409, payload('I', 4, size=22))
        f.add(11, *resource(4, 0, 25))
        f.section = 2
        f.start()
        self.assertEqual(f.observer.counts['0409.zero.checks'], 0)

    def test_only_one_distinct_vector_comparison(self):
        for case, expected in [('exact', True), ('vertical', False), ('peer_tie', None),
                               ('missing', None), ('repeat', None), ('invalid', None)]:
            with self.subTest(case=case):
                f = self.begin()
                f.add(11, *action(4, 1))
                f.add(11, *unit(4, 42))
                marker = f.add(12, 0x0431, payload('I', 4, size=6))
                p = payload('Ifff', 4, 4, 0, 2, size=22)
                if case != 'missing':
                    peer = f.add(13, 0x0409, p)
                if case == 'repeat':
                    f.add(13.5, 0x0409, p)
                y = 1 if case == 'vertical' else float('nan') if case == 'invalid' else 0
                n = f.add(13 if case == 'peer_tie' else 14, 0x0432,
                          payload('Ifff', 4, 4, y, 2, size=22))
                row = f.observer.rows[n]['return_vector']
                self.assertIs(row['equal'], expected)
                if expected is not None:
                    self.assertEqual((row['marker'], row['peer']), (marker, peer))
                    self.assertEqual(row['marker_order'], 'before')
                self.assertEqual(f.observer.counts['peer.checks'], int(expected is not None))
                self.assertIsNone(f.observer.summary()['world_position'])

class EndpointTests(unittest.TestCase):
    def begin(self, hp=150, pool=0):
        from vg.analysis.event_endpoints import Endpoints
        f = Feed()
        f.observer = Endpoints()
        f.section = 1
        f.start(P4=self.header(hp, pool))
        return f

    @staticmethod
    def header(hp, pool=0, balance=0., worth=0.):
        p = bytearray(spawn(4, hp=hp, width=746))
        struct.pack_into('>ff', p, 338, pool, pool)
        struct.pack_into('>ff', p, 286, balance, worth)
        return p

    def close(self, f, *fields):
        seq = f.n + 3
        f.section += 1
        f.start(P4=self.header(*fields))
        return f.observer.rows.get(seq, {})

    def test_one_signed_write_with_pool_and_second_write_control(self):
        f = self.begin(pool=50)
        n = f.add(12, *signed(4, 2, -70))
        f.add(14, *resource(4, 0, 10))
        self.assertNotIn(n, f.observer.rows)
        r = self.close(f, 140)['health_window']
        self.assertEqual((r['input'], r['before'], r['after']), (n, [150., 50., 0.], [140., 0., 0.]))
        self.assertTrue(r['equal'])
        self.assertFalse(r['omitted_equal'])
        self.assertFalse(r['plain_equal'])
        self.assertIsNone(f.observer.summary()['applied_damage'])

    def test_clipped_heal_and_opposite_sign_are_not_hidden(self):
        f = self.begin(200)
        f.add(11, *signed(4, 4, 5))
        r = self.close(f, 200)['health_window']
        self.assertTrue(r['equal'] and r['omitted_equal'])
        f = self.begin(150)
        f.add(11, *signed(4, 2, -50))
        r = self.close(f, 150)['health_window']
        self.assertTrue(r['omitted_equal'])
        self.assertFalse(r['equal'])

    def test_ablating_an_ally_is_not_single_or_applied_damage(self):
        f = self.begin()
        f.add(11, *signed(4, 1, -25))
        i = f.add(13, *signed(4, 5, -30))
        r = self.close(f, 95)['health_window']
        self.assertEqual((r['scope'], r['source'], r['input']), ('same_side', 'P5', i))
        self.assertTrue(r['equal'])
        self.assertFalse(r['omitted_equal'])

    def test_omit_only_well_formed_score_companion_credits(self):
        for clean in (True, False):
            f = self.begin()
            f.add(11, *resource(4, 6, 5))
            n = f.add(12, *resource(4, 6, 100))
            f.add(12, *unit(4, 41))
            if not clean:
                f.add(12)
            f.add(12, *unit(4, 9))
            f.add(13, *resource(4, 6, -10))
            row = self.close(f, 150, 0, 95, 105)
            if clean:
                r = row['credit_window']
                self.assertEqual(r['markers'], [[n, 'K']])
                self.assertTrue(r['equal'])
                self.assertFalse(r['omitted_equal'])
                self.assertEqual(r['omitted'], [0., 5.])
                self.assertIsNone(f.observer.summary()['awarded_gold'])
            else:
                self.assertNotIn('credit_window', row)

    def test_missing_anchor_or_changed_capacity_cannot_confirm(self):
        for case in ('capacity', 'gap', 'nan', 'edge', 'rebind', 'unsupported', 'multiple'):
            f = self.begin()
            f.add(10 if case == 'edge' else 11, *signed(4, 1, -50))
            if case == 'capacity':
                f.add(12, *resource(4, 1, 200))
            if case == 'gap':
                f.add(12, gap=True)
            if case == 'nan':
                f.add(12, *resource(4, 0, float('nan')))
            if case == 'rebind':
                f.add(12, 0x03f3, spawn(4, width=746))
            if case == 'unsupported':
                f.add(12, 0x041e, b'')
            if case == 'multiple':
                f.add(12, *signed(4, 3, -10))
            self.assertNotIn('health_window', self.close(f, 100), case)
