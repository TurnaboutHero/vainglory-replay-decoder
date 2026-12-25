"""Use the normal roster and resource parser to test exact group membership."""

import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest

from tests.test_native_roster import anchor, roster
from tests.test_progression_evidence import hero, step, close
from vg.decoder_v2.inspect_records import main
from vg.decoder_v2.record_inspection import Inspection


def headers(n=6, balance=True):
    def side(i):
        return 2 if balance and i > n // 2 else 1
    members = range(1, n + 1)
    return (anchor() + b''.join(roster(i, team=side(i)) for i in members)
            + b''.join(hero(actor=i, team=side(i)) for i in members))


def group(t, amount=1, members=range(1, 7), mode=0):
    return b''.join(step(t, amount, i, mode=mode) for i in members)


class SynchronousXPTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.p = Path(temp.name) / 'local.0.vgr'

    def inspect(self, data, **options):
        self.p.write_bytes(headers(**options) + data)
        return Inspection(self.p, progression=True)

    def test_group_visible_only_after_closure_with_actor_sources_and_recorded_interval(self):
        x = self.inspect(group(1) + group(2.25) + close(3))
        self.assertEqual(list(x.select(group='synchronous-xp')), [19, 25])
        self.assertNotIn('advancement', x.row(18))
        first, = x.row(19)['advancement']['synchronous_xp']
        last, = x.row(25)['advancement']['synchronous_xp']
        self.assertEqual(first['sources'], [[f'P{i}', 12 + i] for i in range(1, 7)])
        self.assertIsNone(first['previous'])
        self.assertIsNone(first['interval'])
        self.assertEqual((last['previous'], last['record_time'], last['interval']), (19, 2.25, 1.25))
        self.assertEqual(x.training.summary()['synchronous_xp'],
                         dict(eligible_roster=True, positive_operands=12, covered_operands=12,
                              groups=2, source_verified=False))
        stream = io.StringIO()
        with contextlib.redirect_stdout(stream):
            self.assertEqual(main([str(self.p), '--progression-evidence', '--group', 'synchronous-xp']), 0)
        self.assertEqual([r['seq'] for r in json.loads(stream.getvalue())['rows']], [19, 25])

    def test_incomplete_duplicate_shifted_or_unclosed_sets_never_count(self):
        for data in (group(1), group(1) + close(8), group(1) + step(1, 1, 6) + close(2),
                     group(1, members=[1, 1, 2, 3, 4, 5]) + close(2),
                     group(1, members=range(1, 6)) + step(1.001, 1, 6) + close(2),
                     group(1, members=range(1, 6)) + step(1, 1, 6, mode=1) + close(2),
                     group(1, members=range(1, 6)) + step(1, 1 + 2**-23, 6) + close(2),
                     group(1, members=range(1, 6)) + step(1, 1, 99) + close(2),
                     group(1, amount=-1) + close(2), group(1, amount=0) + close(2)):
            x = self.inspect(data)
            self.assertEqual(list(x.select(group='synchronous-xp')), [])
            self.assertEqual(x.training.summary()['synchronous_xp']['covered_operands'], 0)

    def test_amounts_have_independent_recurrences_with_no_mode_or_period_fit(self):
        x = self.inspect(group(1, 2.5) + step(1, 9, 1) + group(1, 3) + group(2) + group(4, 3) + close(5))
        rows = [x.row(i)['advancement']['synchronous_xp'] for i in x.select(group='synchronous-xp')]
        self.assertEqual([[q['operand'] for q in batch] for batch in rows], [[2.5, 3], [1], [3]])
        self.assertEqual(rows[2][0]['interval'], 3)
        self.assertIsNone(rows[1][0]['previous'])
        self.assertEqual(x.training.summary()['synchronous_xp']['positive_operands'], 25)
        self.assertEqual(x.training.summary()['synchronous_xp']['covered_operands'], 24)

    def test_balanced_roster_required_and_no_cross_section_join(self):
        for opts in (dict(n=2), dict(n=6, balance=False), dict(n=10)):
            x = self.inspect(group(1) + close(2), **opts)
            self.assertEqual(list(x.select(group='synchronous-xp')), [])
        x = self.inspect(group(1, members=range(1, 11)) + close(2), n=10)
        self.assertEqual(x.training.summary()['synchronous_xp']['covered_operands'], 10)
        self.p.write_bytes(headers() + group(1, members=range(1, 4)))
        q = self.p.with_name('local.1.vgr')
        q.write_bytes(anchor(1, game=101) +
                      b''.join(hero(1, actor=i, team=1 if i <= 3 else 2) for i in range(1, 7)) +
                      group(1, members=range(4, 7)) + close(2))
        x = Inspection(self.p, progression=True)
        self.assertEqual(list(x.select(group='synchronous-xp')), [])
        self.assertEqual(x.training.summary()['synchronous_xp']['positive_operands'], 6)
