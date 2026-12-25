"""Ordered reference diagnostics. Synthetic values deliberately disagree."""
import json
import unittest

from tests.test_combat_evidence import action, player, ref, resource, signed, track, unit
from vg.analysis.combat_evidence import CombatEvidence
from vg.analysis.status_evidence import StatusEvidence
from vg.core.vgr_records import iter_records


def stream(*segments, gaps=(), retain=True, unavailable=None, sections=None):
    old = CombatEvidence({7: 'P1'}, identities={'P1': (243, 1)}, retain=retain, unavailable=unavailable)
    model = StatusEvidence(old)
    seq = 0
    for section, body in enumerate(segments):
        for record in iter_records(body):
            model.observe(seq, sections[section] if sections else section, record, gap=seq in gaps)
            seq += 1
    return model


BASE = player() + unit() + unit(actor=9) + signed()


class DelayedTests(unittest.TestCase):
    def test_v4_checks_are_preserved_even_where_a_later_word_matches(self):
        feed = BASE + signed(t=2, source=9) + action(t=2, source=9)
        model = stream(feed)
        old = track(feed)
        self.assertEqual(model.combat.summary(), old.summary())
        self.assertEqual(model.combat.rows, old.rows)
        row = model.rows[5]['source']
        self.assertEqual((row['crossing'], row['first'], row['last'], row['candidate_spawn']), (3, 4, 4, 2))
        self.assertEqual(row['status'], 'singleton')
        self.assertFalse(row['original_equal'])
        self.assertTrue(row['candidate_equal'])
        self.assertEqual(model.delayed.counts['later.wrong.singleton.equal'], 1)
        self.assertFalse(model.combat.rows[4]['step']['changed'])
        self.assertIsNone(model.summary()['kill_credit'])
        self.assertIsNone(model.summary()['applied_damage'])
        self.assertEqual(model.rows[4], stream(feed[:-24]).rows[4])
        self.assertEqual(model.summary(), stream(feed, retain=False).summary())
        self.assertFalse(stream(feed, retain=False).rows)

    def test_backfires_and_unchanged_inputs_are_counted(self):
        seq = BASE + signed(t=2, source=9) * 2 + action(t=2)
        model = stream(seq)
        row = model.rows[6]['source']
        self.assertEqual((row['first'], row['last'], row['distinct']), (4, 5, 1))
        self.assertFalse(row['candidate_equal'])
        self.assertTrue(row['original_equal'])
        self.assertEqual(model.delayed.counts['later.right.singleton'], 1)
        self.assertEqual(model.delayed.counts['later.right.singleton.equal'], 0)

    def test_no_selection_by_answer_or_reordering(self):
        for a, b in ((8, 9), (9, 8)):
            model = stream(BASE + signed(2, source=a) + signed(2, source=b) + action(2, source=9))
            row = model.rows[6]['source']
            self.assertEqual(row['status'], 'multiple')
            self.assertIsNone(row['candidate_equal'])
            self.assertTrue(row['member'])
            self.assertEqual(row['first_equal'], a == 9)
            self.assertEqual(row['last_equal'], b == 9)
        for feed, status in [
                (signed(source=9) + action(source=9), 'same_tick'),
                (signed(2, source=9) + action(3, source=9), 'no_input'),
                (signed(2, value=0, source=9) + action(2, source=9), 'no_input'),
                (action(2, source=9) + signed(2, source=9), 'no_input')]:
            model = stream(BASE + feed)
            row, = [r['source'] for r in model.rows.values() if 'source' in r]
            self.assertEqual(row['status'], status)
            self.assertIsNone(row['candidate_equal'])
        self.assertEqual(stream(BASE + signed(2) + action(3)).delayed.counts['bucket.no_check'], 1)
        self.assertEqual(stream(BASE + signed(2)).summary()['pending_source_ticks'], 1)

    def test_dead_reused_unknown_or_new_at_this_time_is_not_a_forecast(self):
        for middle in (ref(0x40b, 9), ref(0x432, 9, 22), action(actor=9), unit(1, actor=9),
                       signed(2, source=9) + ref(0x40b, 9, t=2), action(actor=8)):
            model = stream(BASE + middle + signed(2, source=9) + action(2, source=9))
            row = model.rows[max(model.rows)]['source']
            self.assertEqual(row['status'], 'unbound')
            self.assertIsNone(row['candidate_equal'])
        model = stream(BASE + unit(2, actor=10) + signed(2, source=10) + action(2, source=10))
        self.assertEqual(model.rows[6]['source']['status'], 'unbound')
        model = stream(BASE + signed(2, source=17) + action(2, source=17))
        self.assertEqual(model.rows[5]['source']['status'], 'unbound')
        self.assertTrue(model.rows[5]['source']['member'])

    def test_gap_cut_invalid_layout_and_no_forecast_do_not_fabricate_inputs(self):
        first = BASE + signed(2, source=9)
        for model in (stream(first, action(2)), stream(first + action(2), gaps=(5,)),
                      stream(first + ref(0x41e, t=2) + action(2)), stream(first + ref(0x430, t=2)),
                      stream(first + resource(2, 7, index=0, mode=1) + action(2)),
                      stream(first + action(2), unavailable='mixed')):
            self.assertEqual(model.delayed.counts['later.checks'], 0)
            self.assertFalse(any('source' in r for r in model.rows.values()))
            json.dumps(model.summary(), allow_nan=False)
        # A positive 041e at zero leaves v4's candidate unchanged, unlike a direct SET.
        covered = stream(first + signed(2, value=7) + action(2))
        self.assertEqual(covered.rows[6]['source']['last'], 4)
        model = stream(first + action(2) + action(2))
        self.assertEqual(model.delayed.counts['later.checks'], 1)
        self.assertEqual(stream(first, action(2)).delayed.counts['bucket.censored'], 1)
        direct = stream(first + resource(2, 7, index=0, mode=1) + action(3))
        self.assertEqual(direct.delayed.counts['bucket.censored'], 1)
        self.assertEqual(direct.delayed.counts['bucket.no_check'], 0)
