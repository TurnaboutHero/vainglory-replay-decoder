"""Standalone score CLI tests. The synthetic roster is deliberately private."""
import gzip
import json
from pathlib import Path
import tempfile
import unittest

from tests import test_combat_cli
from tests.test_combat_evidence import action, signed, unit
from tests.test_native_roster import anchor, roster
from tests.test_score_evidence import assist, death, expire, kill, r, seats, team
from vg.decoder_v2.record_inspection import Inspection


def sample(marker=10):
    header = anchor() + b''.join(roster(i, b'HIDDEN_LABEL'+bytes([65+i]), team=team(i))
                                for i in range(7, 13)) + seats() + unit(actor=20)
    event = signed(.5) + action(source=20) + death() + r(6, 8, marker) + kill()
    return header + event + assist(9) + assist(10) + expire()


class ScoreCli(unittest.TestCase):
    call = test_combat_cli.CombatCli.call

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name, 'test.0.vgr')
        self.path.write_bytes(sample())

    def test_same_record_order_and_unchanged_legacy_profiles(self):
        old = Inspection(self.path, transitions=True)
        new = Inspection(self.path, scores=True)
        prior, after = old.summary(), new.summary()
        self.assertEqual(self.call('--score-evidence'), json.loads(json.dumps(after)))
        evidence = after.pop('score_evidence')
        self.assertEqual(evidence.pop('actor_context'), new.actor_context.summary())
        self.assertEqual(evidence.pop('amounts'), new.amounts.summary())
        self.assertEqual(evidence, new.scores.summary())
        self.assertTrue(after.pop('schema_version').endswith('.v7'))
        self.assertTrue(prior.pop('schema_version').endswith('.v6'))
        self.assertEqual(prior, after)
        for n in range(len(old.book)):
            row = new.row(n, snapshot=True)
            current = row.pop('score_evidence', None)
            if current is not None:
                self.assertEqual(current.pop('amounts', None), new.amounts.rows.get(n))
            self.assertEqual(current, new.scores.rows.get(n))
            self.assertEqual(row, old.row(n, snapshot=True))
        with self.assertRaises(ValueError):
            list(old.select(group='score-change'))
        self.call('--transition-evidence', '--group', 'score-source', fail=True)

    def test_filters_exact_tick_and_private_export(self):
        x = Inspection(self.path, scores=True)
        for group, n in [('score-unit', 4), ('score-pair', 4), ('score-source', 1),
                         ('score-marker', 1), ('score-change', 1), ('assist-prediction', 1),
                         ('assist-check', 1), ('score-held', 0), ('score-mismatch', 0),
                         ('score-cs', 0)]:
            self.assertEqual(len(list(x.select(group=group))), n, group)
        at, = x.select(group='score-source')
        tick = x.book.position(at).tick
        record = self.call('--score-evidence', '--record', at, '--snapshot')['rows'][0]
        self.assertEqual(record['score_evidence']['route']['movement'], 'help')
        target = self.path.with_name('comparison.jsonl.gz')
        self.call('--score-evidence', '--tick', tick, '--group', 'score-source',
                  '--format', 'jsonl', '-o', target)
        with gzip.open(target, 'rt') as stream:
            payload = stream.read()
            self.assertNotIn('HIDDEN_LABEL', payload)
            self.assertNotIn('wire_hex', payload)
            self.assertIn('"route"', payload)
            for line in payload.splitlines():
                json.loads(line)

    def test_amount_guess_is_frozen_before_the_first_weight(self):
        # Original sample deliberately has no fit.
        unmatched = Inspection(self.path, scores=True)
        self.assertEqual(list(unmatched.select(group='amount-review')), [22])
        self.path.write_bytes(sample(140))
        x = Inspection(self.path, scores=True)
        self.assertEqual(list(x.select(group='amount-prior')), [22])
        self.assertEqual(list(x.select(group='amount-review')), [])
        def amounts(n):
            record = self.call('--score-evidence', '--record', n)['rows'][0]
            return record['score_evidence']['amounts']
        self.assertEqual(set(amounts(22)), {'amount'})
        self.assertEqual(amounts(22)['amount']['n'], 2)
        self.assertEqual(amounts(23)['weight_check']['first'], 22)
        self.assertTrue(amounts(27)['count_check']['equal'])
        self.assertIsNone(x.summary()['score_evidence']['amounts']['awarded'])

    def test_invalid_clock_never_yields_a_partial_join(self):
        self.path.write_bytes(sample()+expire(.01))
        r = self.call('--score-evidence')
        self.assertEqual(r['score_evidence']['unavailable'], 'invalid_record_order')
        self.assertFalse(r['score_evidence']['counts'])
        self.assertFalse(r['score_evidence']['amounts']['counts'])


def long_sample():
    fixture = anchor() + b''.join(roster(i, b'LOCAL'+bytes([65+i]), team=team(i))
                                  for i in range(7, 13)) + seats() + unit(actor=20)
    event = (signed(2.) + signed(4., source=9) + signed(6., source=10) + action(6., source=20)
             + death(6.) + r(6, 8, 10, t=6.) + kill(t=6.) + assist(9, t=6.) + assist(10, t=6.))
    return fixture + event + expire(6.2)


class EarlierInputs(unittest.TestCase):
    call = test_combat_cli.CombatCli.call
    setUp = ScoreCli.setUp

    def test_later_assist_does_not_rewrite_the_closed_comparison(self):
        # The second A is visible past both the action and K budgets.
        # A physically adjacent weight can also arrive outside the budget.
        at, inside, outside = 6., 6.0625, 6.1875
        header = anchor() + b''.join(roster(i, b'TEST'+bytes([65+i]), team=team(i))
                                     for i in range(7, 13)) + seats()
        inputs = signed(3.) + signed(4., source=9) + signed(5., source=10)
        body = (action(at, source=8) + death(inside) + r(6, 8, 10, inside) + kill(t=inside)
                + r(6, 9, 3, inside) + r(11, 9, t=inside) + r(12, 9, .5, outside))
        data = header + inputs + body
        self.path.write_bytes(data)
        before = Inspection(self.path, scores=True)
        end, = before.select(group='actor-difference')
        evidence = before.score_row(end)
        self.assertEqual(evidence['companion']['status'], 'late')
        check = evidence['context']['check']
        self.assertEqual(check['stop'], 'limit')
        self.assertEqual(len(check['expected']), 3)
        self.assertEqual(len(check['recipients']), 2)
        self.assertEqual(before.actor_context.counts['earlier.extra'], 1)
        self.path.write_bytes(data + assist(10, t=outside) + expire(7.))
        after = Inspection(self.path, scores=True)
        self.assertEqual(after.score_row(end), evidence)
        self.assertEqual(list(after.select(group='actor-difference')), [end])
        self.assertEqual(list(after.select(group='assist-prediction')), [])
        self.assertEqual(after.scores.counts['A.target'], 2)
        self.assertEqual(after.scores.counts['share.outside'], 1)

    def test_prior_and_independent_closure_selectors(self):
        self.path.write_bytes(long_sample())
        x = Inspection(self.path, scores=True)
        first, = x.select(group='actor-prior')
        end, = x.select(group='actor-check')
        self.assertGreater(end, first)
        self.assertEqual(list(x.select(group='actor-difference')), [end])
        self.assertEqual(x.actor_context.counts['plus_tied.helps'], 1)
        self.assertFalse(x.actor_context.counts['earlier.exact'])
        self.assertEqual(list(x.select(group='actor-held')), [])
        early = self.call('--score-evidence', '--record', first)['rows'][0]['score_evidence']
        self.assertNotIn('check', early['context'])
        self.assertEqual(len(early['context']['prior']['inputs']), 2)
        self.assertEqual(len(early['context']['prior']['tied']), 1)
        self.assertNotIn('LOCAL', json.dumps(early))
        late = self.call('--score-evidence', '--record', end)['rows'][0]['score_evidence']
        self.assertEqual(late['context']['check']['opening'], first)
        self.assertEqual(len(late['context']['check']['recipients']), 3)
