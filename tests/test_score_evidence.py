"""Only synthetic signals. No time-nearest join, no awarded-kill assertions."""
import json
import math
import struct
import unittest

from tests.test_combat_evidence import action, player, signed, unit
from tests.test_native_roster import packet
from tests.test_native_stats import attribute
from vg.analysis.score_evidence import ScoreEvidence
from vg.core.vgr_records import iter_records


def team(a):
    return 2 if a in (8, 9, 10, 13, 14) else 1


def seats(n=6):
    return b''.join(player(actor=a, team=team(a)) for a in range(7, 7+n))


def run(*parts, gaps=(), n=6, retain=True, unavailable=None):
    roster = {a: 'P' + str(a-6) for a in range(7, 7+n)}
    ids = {p: (243, team(a)) for a, p in roster.items()}
    x = ScoreEvidence(roster, identities=ids, unavailable=unavailable, retain=retain)
    seq = 0
    for j, data in enumerate(parts):
        for r in iter_records(data):
            x.observe(seq, j, r, gap=seq in gaps)
            seq += 1
    return x


def r(index, who, value=1, t=1, flag=1, mode=0):
    return packet(0x41d, struct.pack('>IfBBBB2x', who, value, index, mode, flag, 0), t)


def death(t=1):
    return attribute(t, index=42) + r(10, 7, t=t)


def kill(a=8, t=1):
    return attribute(t, entity=a) + r(9, a, t=t)


def assist(actor, amount=0.5, t=1):
    return r(6, actor, 35, t) + r(11, actor, t=t) + r(12, actor, amount, t)


def expire(t=1.2):
    return packet(0xfffe, b'', t)


class CompanionTests(unittest.TestCase):
    def test_immediate_only_even_across_stamps_and_wrong_actor(self):
        body = seats() + attribute(1, entity=8)
        for tail, result in [(r(9, 8, t=1.01), 'match'), (r(10, 8), 'other'),
                             (r(9, 9), 'other'), (r(9, 8, 2), 'other'),
                             (r(9, 8, 1, flag=0), 'other'),
                             (expire(1)+r(9, 8), 'other'), (r(9, 8, t=1.11), 'late')]:
            z = run(body + tail)
            self.assertEqual(z.rows[7]['companion']['status'], result)
            self.assertEqual(z.counts['K.target'], 1)
            self.assertEqual(z.counts['K.match'], int(result == 'match'))
        z = run(body)
        self.assertTrue(z.summary()['pending']['companion'])
        self.assertEqual(z.rows[6], run(body+r(9, 8)).rows[6])
        self.assertFalse(z.counts['K.match'])

    def test_counter_shapes_resets_and_sentinels(self):
        for signal in [attribute(1, layer=1), attribute(1, mode=1), attribute(1, value=2),
                       attribute(1, value=math.nan), r(14, 7, 0, mode=1), r(11, 7, math.inf)]:
            z = run(seats()+signal+r(9, 7))
            self.assertNotIn('score', z.rows.get(6, {}))
            self.assertTrue(z.counts['held.invalid_counter'])
            json.dumps(z.rows, allow_nan=False)
        z = run(seats() + death() + r(9, 7, 0, mode=1) + r(15, 7, 0, mode=1))
        self.assertEqual(z.counts['D.match'], 1)
        self.assertEqual(z.counts['reset.9.D'], 1)
        self.assertEqual(z.counts['reset.15.D'], 1)
        self.assertNotIn('score', z.rows.get(8, {}))

    def test_cuts_width_reuse_and_freshness(self):
        source = seats() + attribute(1)
        for z in (run(source, r(9, 7)), run(source+r(9, 7), gaps=(7,)),
                  run(source+packet(0x41d, b'bad', 1)+r(9, 7))):
            self.assertFalse(z.counts['K.match'])
            self.assertEqual(z.counts['K.censored'], 1)
        for a in (unit(actor=7), player(actor=7), packet(0x40b, struct.pack('>I2x', 7), .5),
                  packet(0x432, struct.pack('>I18x', 7), .5)):
            self.assertFalse(run(seats()+a+death()).counts['D.target'])
        self.assertFalse(run(player(1)+death()).counts['D.target'])
        self.assertFalse(run(seats()+death(), unavailable='invalid_record_order').rows)
        self.assertFalse(run(seats()+death(), gaps=(6,)).counts['D.target'])


    def test_gap_does_not_let_a_reused_word_reacquire_a_binding(self):
        body = seats() + player(2, actor=7) + death(3)
        z = run(body, gaps=(6,))
        self.assertEqual(z.counts['held.reused'], 1)
        self.assertFalse(z.counts['D.target'])
        self.assertEqual(z.counts['D.unit'], 1)

    def test_opposite_index_is_a_negative_control_not_a_match(self):
        z = run(seats() + attribute(1) + r(10, 7))
        self.assertEqual(z.counts['K.rotated'], 1)
        self.assertEqual(z.counts['K.other'], 1)
        self.assertFalse(z.counts['K.match'])
        self.assertEqual(z.counts['positive.10'], 1)


class WeightTests(unittest.TestCase):
    def test_first_weight_locks_without_peeking_at_remaining_recipients(self):
        prefix = seats() + kill() + assist(9)
        partial = run(prefix)
        self.assertEqual(partial.rows[10]['forecast']['total'], 2)
        self.assertTrue(partial.summary()['pending']['assists'])
        for rest, total in [(b'', 1), (assist(10), 2)]:
            full = run(prefix + rest + expire())
            self.assertEqual(partial.rows[10], full.rows[10])
            check = full.rows[max(full.rows)]['share']
            self.assertEqual(check['observed'], total)
            self.assertEqual(check['equal'], total == 2)
            self.assertEqual(check['first'], 10)
            self.assertEqual(check['opening'], 6)
            self.assertEqual(full.counts['share.checks'], 1)
            self.assertEqual(full.summary(), run(prefix + rest + expire(), retain=False).summary())
            self.assertIsNone(full.summary()['kill_credit'])

    def test_fraction_is_exact_f32_and_later_missing_does_not_erase_a_test(self):
        third = seats(10) + kill() + assist(9, 1/3)
        z = run(third + assist(10, 1/3) + r(11, 13) + expire(), n=10)
        c = z.rows[max(z.rows)]['share']
        self.assertTrue(c['equal'])
        self.assertFalse(c['weights_complete'])
        self.assertEqual(c['predicted'], 3)
        for x in (0.33333, 0, 0.2, -0.25, math.inf, math.nan):
            z = run(seats(10)+kill()+assist(9, x)+expire(), n=10)
            self.assertFalse(z.counts['share.checks'])
            self.assertNotIn('forecast', z.rows.get(14, {}))
            json.dumps(z.rows, allow_nan=False)
        bad = run(seats()+kill()+assist(9, 1/4)+expire())
        self.assertFalse(bad.counts['share.checks'])
        self.assertEqual(bad.counts['share.held.capacity'], 1)

    def test_never_search_for_a_matching_weight_or_count_reused_names(self):
        body = seats()+kill()
        for more in [assist(9)+assist(9), assist(9)+assist(8), assist(9)+assist(11),
                     r(11, 9)+expire(1)+r(12, 9, .5)+assist(10)]:
            self.assertFalse(run(body+more+expire()).counts['share.checks'])
        z = run(body+assist(9)+assist(10, 1)+expire())
        self.assertEqual(z.counts['share.equal'], 1)
        self.assertFalse(z.counts['share.weights_complete'])
        self.assertFalse(run(body+assist(9), expire()).counts['share.checks'])
        self.assertFalse(run(body+assist(9)+expire(), gaps=(11,)).counts['share.checks'])

    def test_independent_stop_accepts_only_one_further_stamp(self):
        body = seats()+kill()+assist(9)
        z = run(body+assist(10, t=1.05)+expire(1.08))
        self.assertEqual(z.counts['share.equal'], 1)
        z = run(body+expire(1.02)+assist(10, t=1.03))
        self.assertEqual(z.rows[12]['share']['observed'], 1)
        self.assertFalse(z.counts['share.equal'])
        self.assertFalse(run(body+packet(0x41d, b'broken', 1)).counts['share.checks'])
        z = run(body+action(1, actor=11)+kill(9)+assist(8, 1)+expire())
        self.assertEqual(z.counts['share.checks'], 2)
        self.assertEqual(z.counts['share.equal'], 1)
        self.assertEqual(z.rows[11]['share']['observed'], 1)
