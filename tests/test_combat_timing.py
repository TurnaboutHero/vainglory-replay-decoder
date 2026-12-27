"""The prior XP prefix may suggest a boundary, never move an observation."""
import unittest
from tests.test_native_stats import resource
from tests.test_progression_evidence import close, step
from tests.test_combat_evidence import player, signed
from vg.analysis.combat_evidence import CombatEvidence
from vg.analysis.progression_evidence import ProgressionEvidence
from vg.analysis.record_progression import Progression
from vg.core.vgr_records import iter_records


def trace(*parts, gaps=()):
    roles = {7: 'P1'}
    identities = {'P1': (243, 1)}
    xp = Progression(roles)
    training = ProgressionEvidence(roles, identities=identities)
    model = CombatEvidence(roles, identities=identities)
    n = 0
    for section, part in enumerate(parts):
        for r in iter_records(part):
            xp.observe(n, r)
            training.observe(n, section, r, xp.trace.pop(n, ()), gap=n in gaps)
            model.observe(n, section, r, training=training, gap=n in gaps)
            n += 1
    return model


class PoolTimingTests(unittest.TestCase):
    def test_both_edges_and_no_retroactive_timing_evidence(self):
        # Snapshot at t=1 already includes the +2 under the tail convention.
        # Snapshot at t=2 includes its own -3 under that convention.
        a = player() + close(.5)
        b = player(1, hp=12) + resource(1, 2, index=0) + signed(1.5, -1)
        c = player(2, hp=8) + signed(2, -3)
        h = trace(a, b, c)
        self.assertEqual(h.timing.rows, {})
        self.assertEqual(h.timing.summary()['pending'], 1)
        self.assertEqual(h.rows[5]['check']['predicted'], [13, 0, 0])
        self.assertEqual(h.seek(6)['P1']['value'], [5, 0, 0])
        e = trace(a, b, c + close(3))
        self.assertEqual(h.rows, e.rows)
        q, = e.timing.rows[7]
        self.assertEqual([q['from'], q['source'], q['through']], [2, 5, 6])
        self.assertEqual([q['row'][0], q['tail'][0]], [13, 8])
        self.assertEqual(q['matches'], [False, True])
        self.assertIsNone(q['candidate'])

    def test_new_profile_cannot_vote_on_same_window(self):
        a = player()
        b = player(1, hp=10, xp=0) + step(1, 1) + close(1.5)
        c = player(2, hp=10, xp=2) + step(2, 1) + close(2.5)
        self.assertEqual(trace(a, b, c).timing.rows[6][0]['candidate'], None)

    def test_prior_xp_profile_including_a_wrong_forecast_is_left_intact(self):
        # An earlier XP difference separates the two clocks before the
        # tested interval. Give the pool outcome to the other convention.
        for previous, want, votes in ((1, 'tail', [True, False]), (0, 'row', [False, True])):
            a = player()
            b = player(1, xp=previous) + step(1, 1) + close(1.5)
            c = player(2, hp=10, xp=1) + signed(2, -1) + close(2.5)
            d = player(3, hp=9 if previous else 10, xp=1) + close(3.5)
            x = trace(a, b, c, d)
            final = x.timing.rows[8][0]
            self.assertEqual(final['candidate'], want)
            self.assertEqual(final['matches'], votes)
            self.assertEqual(x.timing.counts['prior_checks'], 1)
            self.assertEqual(x.timing.counts['prior_equal'], 0)

    def test_invalid_input_gap_eof_or_equal_section_cut_never_choose_a_clock(self):
        a, b = player(), player(1) + close(1.1)
        c = player(2) + signed(2, -2)
        for e in [trace(a, b, c),
                  trace(a, b, c + close(3), gaps={5}),
                  trace(a, b, c + resource(2, 1, index=1) + close(3)),
                  trace(a, b, c, player(2) + close(3)),
                  trace(a, b, player(2, gate=3) + close(3))]:
            self.assertEqual(e.timing.rows, {})
            self.assertEqual(e.timing.counts['checks'], 0)
