"""The opt-in local combat projection through the actual reader and CLI."""
from contextlib import redirect_stderr, redirect_stdout
import gzip
import io
import json
from pathlib import Path
import tempfile
import unittest

from tests.test_combat_evidence import action, signed, play, player, close
from tests.test_combat_projectiles import units, shot
from tests.test_native_roster import anchor, roster
from tests.test_progression_evidence import grant
from vg.decoder_v2.inspect_records import main
from vg.decoder_v2.record_inspection import Inspection


def sample():
    # Includes zero-valued tag, projection mismatch, a failed impact
    # association and two different records at exactly the same time.
    return (anchor() + roster(7, b'HIDDEN_LABEL') + units() + grant(1) + play() + shot() +
            signed(actor=8, source=9) + signed() + action() + close(1),
            anchor(2, 102) + player(2, hp=3) + close(2.5))


class CombatCli(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name, 'example.0.vgr')
        self.part = self.path.with_name('example.1.vgr')
        a, b = sample()
        self.path.write_bytes(a)
        self.part.write_bytes(b)

    def call(self, *args, fail=False):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            try:
                code = main([str(self.path), *map(str, args)])
            except SystemExit as exc:
                code = exc.code
        self.assertEqual(code, 2 if fail else 0, err.getvalue())
        self.assertNotIn('HIDDEN_LABEL', out.getvalue() + err.getvalue())
        if fail:
            self.assertFalse(out.getvalue())
        if out.getvalue():
            return json.loads(out.getvalue())

    def test_opt_in_compatibility_and_aliased_fields(self):
        for flags in ((), ('--field-evidence',), ('--progression-evidence',)):
            self.assertNotIn('combat_evidence', self.call(*flags))
            self.assertNotIn('combat', self.call(*flags, '--record', 2)['rows'][0])
            self.call(*flags, '--group', 'zero-crossing', fail=True)
        meta = self.call('--combat-evidence')
        self.assertTrue(meta['schema_version'].endswith('.v4'))
        self.assertEqual(meta['combat_evidence']['counts']['hero.source_checks'], 1)
        self.assertIsNone(meta['winner'])
        x = Inspection(self.path, combat=True)
        prior = Inspection(self.path, progression=True)
        self.assertEqual(x.summary()['progression_evidence'], prior.summary()['progression_evidence'])
        self.assertEqual(x.summary()['players'], prior.summary()['players'])
        for i in x.select():
            a, b = x.row(i, snapshot=True), prior.row(i, snapshot=True)
            for key in ('seq', 'tick', 'tie', 'writes', 'before', 'after', 'progression',
                        'advancement_before', 'advancement_after', 'offset'):
                self.assertEqual(a[key], b[key])
        row = x.row(7)
        self.assertEqual(row['combat']['projectile']['spawns'], [2, 2, 3])
        values = [f['value'] for f in row['fields']]
        self.assertEqual(values, ['E1', 'J1', 1., 2, 'T1', 'T1', 'T2'])
        self.assertEqual(row['unparsed'], [[17, 22]])
        self.assertEqual(list(x.select(reference='J1')), [7])
        self.assertEqual(list(x.select(group='skills')), [2, 5, 13])

    def test_filters_time_order_and_sparse_seek(self):
        def rows(*args):
            return self.call('--combat-evidence', *args)['rows']
        for group, indices in [('hp-observed', [2, 3, 4, 13]), ('hp-step', [8, 9]),
                               ('hp-change', [8, 9]), ('hp-check', [13]),
                               ('zero-crossing', [8, 9]), ('source-check', [10]),
                               ('play', [6]), ('projectile', [7]), ('impact-test', [8]),
                               ('combat-review', [13])]:
            with self.subTest(group=group):
                self.assertEqual([r['seq'] for r in rows('--group', group)], indices)
        row, = rows('--record', 9)
        self.assertEqual(row['combat_before']['P1']['value'], [10, 0, 0])
        self.assertEqual(row['combat_after']['P1']['value'], [0, 0, 0])
        self.assertEqual(row['combat']['crossing']['source_spawn'], 3)
        source, = rows('--group', 'source-check', '--tick', row['tick'])
        self.assertEqual(source['combat']['source_check']['crossing'], 9)
        self.assertNotIn('combat_after', source)
        self.assertEqual(rows('--section', 1, '--offset', 0)[0]['combat_after'], {})
        self.assertEqual(rows('--record', 13)[0]['combat_after']['P1']['value'][0], 3.)

    def test_streaming_preserves_indices_and_excludes_private_bytes(self):
        output = self.path.with_name('steps.jsonl.gz')
        self.call('--combat-evidence', '--group', 'hp-step', '--snapshot', '--format', 'jsonl', '-o', output)
        with gzip.open(output, 'rt', encoding='utf-8') as f:
            body = f.read()
        lines = [json.loads(s) for s in body.splitlines()]
        self.assertEqual([r['seq'] for r in lines if r.get('type') == 'record'], [8, 9])
        for needle in ('HIDDEN_LABEL', 'wire_hex', self.path.name):
            self.assertNotIn(needle, body)

    def test_mixed_clock_truncation_late_identity_and_gaps(self):
        for raw in [anchor(2, 10) + player(2), anchor(2, 102) + player(2) + b'x']:
            self.part.write_bytes(raw)
            x = Inspection(self.path, combat=True)
            self.assertEqual(x.summary()['combat_evidence']['unavailable'], 'invalid_record_order')
            self.assertEqual(list(x.select(group='hp-observed')), [])
            self.assertEqual(x.row(9, snapshot=True)['combat_after'], {})
            self.assertTrue(x.row(9)['fields'])
        self.part.unlink()
        self.path.write_bytes(anchor() + player() + roster(7) + signed())
        self.assertFalse(Inspection(self.path, combat=True).combat.seek(3))
        self.path.write_bytes(sample()[0] + signed(t=8))
        self.assertFalse(Inspection(self.path, combat=True).combat.seek(12))
