"""Exercise the actual inspector and CLI with a tiny anonymous pair of sections."""

import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest

from tests.test_native_roster import anchor, roster
from tests.test_progression_evidence import close, grant, hero, step
from vg.analysis.record_fields import layout, wire_fields, project
from vg.core.vgr_records import iter_records
from vg.decoder_v2.inspect_records import main
from vg.decoder_v2.record_inspection import Inspection


class ProgressionInterfaceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.p = Path(temp.name) / 'example.0.vgr'
        self.q = self.p.with_name('example.1.vgr')
        self.p.write_bytes(anchor() + roster(7, name=b'NotForExport') + hero() + step(1))
        self.q.write_bytes(anchor(2, game=102) + hero(2, xp=2, ranks=(0, 0, 1)) +
                           step(2) + grant(2) + close(3))

    def cli(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            status = main([str(self.p), '--progression-evidence', *map(str, args)])
        self.assertEqual(status, 0)
        self.assertNotIn('NotForExport', out.getvalue())
        self.assertNotIn('opaque', out.getvalue().replace('opaque_records', ''))
        return json.loads(out.getvalue()) if out.getvalue() else None

    def test_old_opt_ins_do_not_change_and_new_exact_spans_partition_payloads(self):
        old = Inspection(self.p, evidence=True)
        plain = Inspection(self.p)
        self.assertTrue(plain.schema.endswith('.v1'))
        self.assertTrue(old.schema.endswith('.v2'))
        self.assertNotIn('progression_evidence', old.summary())
        self.assertEqual(old.row(7)['fields'], [])
        x = Inspection(self.p, progression=True)
        self.assertTrue(x.schema.endswith('.v3'))
        self.assertEqual(x.summary()['progression'], old.summary()['progression'])
        self.assertEqual(x.summary()['base_levels'], old.summary()['base_levels'])
        self.assertEqual(x.row(7, snapshot=True)['after'], old.row(7, snapshot=True)['after'])
        self.assertEqual(x.row(7)['unparsed'], [[8, 14]])
        self.assertEqual([f['value'] for f in x.row(7)['fields']], ['P1', 8])
        for width in (746, 750):
            d = layout(0x03f3, width, progression=True)
            self.assertEqual([f['start'] for f in d['fields'] if 554 <= f['start'] < 578],
                             list(range(554, 578, 4)))
            cells = [(f['start'], f['end']) for f in d['fields']] + d['unparsed']
            self.assertEqual(sorted(n for a, b in cells for n in range(a, b)), list(range(width)))
        for op, width in ((0x03f3, 747), (0x043a, 8), (0x043a, 15), (0x043b, 14)):
            self.assertEqual(wire_fields((op, width), progression=True), ())
        fields = wire_fields((0x043a, 14), progression=True)
        with self.assertRaises(ValueError):
            project(next(iter_records(grant(1))), fields, lambda *_: '', evidence=True)

    def test_filter_selects_record_that_closes_an_observation_without_backdating(self):
        x = Inspection(self.p, progression=True)
        self.assertEqual(list(x.select(group='skills')), [2, 5, 7])
        self.assertEqual(list(x.select(group='profile')), [8])
        self.assertEqual(list(x.select(group='skills', opcodes=[0x43a], reference='P1')), [7])
        self.assertNotIn('checks', x.row(5)['advancement'])
        self.assertEqual(x.row(8, snapshot=True)['advancement_before']['profile'], 'unobserved')
        self.assertEqual(x.row(8, snapshot=True)['advancement_after']['profile'], 'wide_tick')
        self.assertEqual(x.row(8)['advancement']['checks'][0]['source'], 5)
        self.assertEqual(self.cli()['progression_evidence'], x.training.summary())
        result = self.cli('--group', 'profile', '--snapshot')
        self.assertEqual(result['rows'][0]['advancement'], x.row(8)['advancement'])
        dest = self.p.with_name('rows.jsonl')
        self.cli('--format', 'jsonl', '--group', 'skills', '-o', dest)
        self.assertEqual([json.loads(v)['seq'] for v in dest.read_text().splitlines()[1:]], [2, 5, 7])
        with self.assertRaises(ValueError):
            list(Inspection(self.p, evidence=True).select(group='profile'))
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            main([str(self.p), '--group', 'skills'])

    def test_bad_clocks_or_unconfirmed_actors_never_make_derived_claims(self):
        self.q.write_bytes(self.q.read_bytes()[:-1])
        x = Inspection(self.p, progression=True)
        self.assertEqual(x.training.summary()['xp_profile'], 'unsupported')
        self.assertFalse(x.training.rows)
        self.assertTrue(x.summary()['framing_issues'])
        self.q.write_bytes(anchor(2, game=102) + hero(2, xp=9) + close(3))
        x = Inspection(self.p, progression=True)
        self.assertEqual(list(x.select(group='progression-review')), [6])
        self.assertEqual(x.training.summary()['xp_profile'], 'contradiction')

    def test_reused_number_cannot_join_different_definitions_or_sides(self):
        for frame in (hero(2, definition=900), hero(2, team=0), hero(2, team=2),
                      roster(7, team=2, time=2) + hero(2, team=2)):
            self.q.write_bytes(anchor(2, game=102) + frame + grant(2) + close(3))
            x = Inspection(self.p, progression=True)
            self.assertEqual(x.training.summary()['stop'], 'uncorroborated_snapshot_identity')
            self.assertEqual(x.training.summary()['joint_profile'], 'unsupported')
            self.assertFalse(list(x.select(group='profile')))
            self.assertEqual(x.training.seek(len(x.book) - 1)['skills'], {})

    def test_sentinel_actions_cannot_create_a_player(self):
        self.q.write_bytes(anchor(2, game=102) + hero(2, xp=1) + grant(2, actor=0xffffffff) + close(3))
        x = Inspection(self.p, progression=True)
        self.assertEqual(x.row(6)['fields'][0]['value'], 'sentinel')
        self.assertEqual(list(x.select(group='skills')), [2, 5])
        self.assertEqual(x.training.summary()['pending_grants'], 0)
