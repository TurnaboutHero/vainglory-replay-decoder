"""A resource hypothesis is fixed before the first A companion is observed."""
import unittest

from tests.test_score_evidence import assist, expire, kill, r, seats, team
from tests.test_combat_evidence import player
from vg.analysis.score_evidence import ScoreEvidence
from vg.analysis.score_amounts import Amounts
from vg.core.vgr_records import iter_records


def observe(*sections, size=6, gaps=(), disabled=None):
    players = {a: 'P' + str(a-6) for a in range(7, 7+size)}
    ids = {p: (243, team(a)) for a, p in players.items()}
    scores = ScoreEvidence(players, identities=ids, unavailable=disabled)
    amounts = Amounts()
    n = 0
    for section, data in enumerate(sections):
        for record in iter_records(data):
            scores.observe(n, section, record, gap=n in gaps)
            amounts.observe(n, section, scores, scores.rows.get(n, {}), gap=n in gaps)
            n += 1
    return amounts


def head(price=120., part=30., a=9, size=6):
    return seats(size) + r(6, 8, price) + kill() + r(6, a, part) + r(11, a)


class AmountTests(unittest.TestCase):
    def test_first_a_has_no_access_to_its_own_companion(self):
        p = head()
        before = observe(p)
        after = observe(p + r(12, 9, .5) + assist(10) + expire())
        self.assertTrue(before.summary()['pending'])
        prior = before.rows[10]
        self.assertEqual(prior['amount']['n'], 2)
        self.assertEqual(prior['amount']['k_input'], 6)
        self.assertEqual(prior['amount']['a_input'], 9)
        self.assertEqual(prior, after.rows[10])
        self.assertNotIn('weight_check', prior)
        self.assertTrue(after.rows[11]['weight_check']['equal'])
        self.assertTrue(after.rows[15]['count_check']['equal'])
        self.assertFalse(after.summary()['pending'])
        self.assertIsNone(after.summary()['awarded'])

    def test_disagreement_is_retained_without_changing_the_companion_forecast(self):
        m = observe(head() + r(12, 9, 1) + expire())
        self.assertFalse(m.rows[11]['weight_check']['equal'])
        self.assertFalse(m.rows[12]['count_check']['equal'])
        self.assertEqual(m.rows[12]['count_check']['actual'], 1)
        self.assertEqual(m.counts['count.checks'], 1)
        self.assertEqual(m.counts['one.count.hurts'], 1)

    def test_divide_once_and_rounded_third_are_separate(self):
        m = observe(head(126., 21., size=10) + r(12, 9, 1/3) + expire(), size=10)
        self.assertEqual(m.rows[14]['amount']['n'], 3)
        self.assertEqual(m.counts['weight.equal'], 1)
        self.assertFalse(m.rows[16]['count_check']['equal'])
        self.assertEqual(m.counts['count.equal'], 0)
        # round(100 / 6) differs from round(100 * round(1/3) / 2)
        m = observe(head(100., 100/6, size=10) + r(12, 9, 1/3) + expire(), size=10)
        self.assertEqual(m.counts['weight.equal'], 1)
        self.assertEqual(m.counts['multiply.weight.helps'], 1)

    def test_no_unique_fit_withholds_without_snapping_values(self):
        for amt, reason in [(40., 'no_fit'), (30.0001, 'no_fit'), (20., 'no_fit')]:
            x = observe(head(part=amt) + r(12, 9, .5) + expire())
            self.assertIsNone(x.rows[10]['amount']['n'])
            self.assertEqual(x.rows[10]['amount']['reason'], reason)
            self.assertEqual(x.counts['count.checks'], 0)
        a = observe(head(6*2.**-149, 2.**-149, size=10), size=10)
        self.assertEqual(a.rows[14]['amount']['reason'], 'ambiguous')

    def test_late_wrong_or_missing_input_never_replaced(self):
        for prior in [expire(1), r(6, 9, 120.), r(6, 8, 120., flag=0),
                      r(6, 8, 120., t=.75), r(6, 8, -1.), r(6, 8, float('nan'))]:
            p = seats() + r(6, 8, 120.) + prior + kill() + assist(9, .5) + expire()
            self.assertEqual(observe(p).counts['skip.k'], 1)
        with_noise = seats() + r(6, 8, 140.) + kill() + expire(1.) + r(11, 9)
        self.assertEqual(observe(with_noise).counts['skip.a'], 1)
        for q, reason in [(r(12, 9, .5, t=1.25), 'late'),
                          (expire(1.), 'other'), (r(12, 10, .5), 'other')]:
            x = observe(head() + q + r(12, 9, .5) + expire(1.4))
            self.assertEqual(x.counts['weight.'+reason], 1)
            self.assertEqual(x.counts['count.checks'], 0)
            self.assertNotIn('weight_check', x.rows.get(12, {}))

    def test_gaps_section_reuse_permanent_unknown_and_second_a(self):
        for x in (observe(head(), r(12, 9, .5)), observe(head()+r(12, 9, .5), gaps={11}),
                  observe(head() + player(1, actor=9, team=2) + expire())):
            self.assertEqual(x.counts['count.checks'], 0)
            self.assertEqual(x.counts['weight.held'], 1)
            self.assertFalse(x.summary()['pending'])
        x = observe(head() + r(12, 9, .5) + assist(9) + expire())
        self.assertEqual(x.counts['count.checks'], 0)
        self.assertEqual(x.counts['weight.equal'], 1)
        self.assertEqual(x.counts['count.held'], 1)
        self.assertEqual(observe(head(), disabled='invalid').rows, {})

    def test_three_entries_can_balance_even_when_the_side_is_unusable(self):
        # Equality of the arithmetic alone cannot admit three recipients
        # from a roster with only two teammates, or an opposing recipient.
        p = seats() + r(6, 8, 210.) + kill()
        x = observe(p + assist(9, 1/3) + assist(10, 1/3) + assist(11, 1/3) + expire())
        self.assertEqual(x.counts['no_fit'], 1)
        self.assertEqual(x.counts['weight.held'], 1)
        self.assertEqual(x.counts['count.held'], 1)
        self.assertEqual(x.counts['count.checks'], 0)
        p = seats() + r(6, 8, 140.) + kill()
        x = observe(p + assist(9, .5) + assist(11, .5) + expire())
        self.assertEqual(x.counts['weight.equal'], 1)
        self.assertEqual(x.counts['count.held'], 1)
        self.assertEqual(x.counts['count.checks'], 0)
        self.assertIsNone(x.summary()['awarded'])

    def test_previous_window_control_and_new_opening_on_same_record(self):
        p = head(120., 60.) + r(12, 9, 1) + r(6, 8, 80.) + kill()
        p += r(6, 9, 20.) + r(11, 9) + r(12, 9, .5) + assist(10) + expire()
        x = observe(p)
        self.assertEqual(x.counts['count.checks'], 2)
        self.assertEqual(x.counts['prior.weight.checks'], 1)
        self.assertEqual(x.counts['prior.weight.helps'], 1)
        self.assertEqual(x.counts['count.equal'], 2)
