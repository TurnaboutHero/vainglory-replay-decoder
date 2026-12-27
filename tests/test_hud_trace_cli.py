"""Private bounded input and withheld comparisons. All local synthetic data."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
from unittest.mock import patch

from tests.test_hud_clock import HudCase, seam, tick
from tests.test_hud_trace import report, sample
from tests.test_native_stats import resource
from tests.test_packed_sections import block
from tests.test_player_state_service import state_snapshot


def signal(index, second, **fields):
    return dict(index=index, hud_second=second, playhead_second=second, ready=True,
                readings={'P1': fields})


class Holds(HudCase):
    def test_hidden_gap_even_when_both_observations_have_baselines(self):
        c = self.make(self.data + tick(1) + tick(2) + tick(8)
                      + self.k(8.5, 4, 1) + tick(9) + tick(10))
        a = report(c, signal(0, 1, kills=0), signal(1, 9, kills=4))
        self.assertTrue(all(r['tick_ends']['counters'] for r in a['samples']))
        self.assertIn('record_gap', a['edges'][0]['reasons'])
        self.assertIsNone(a['edges'][0]['counter_rows'])
        self.assertIsNone(a['ordered'])

    def test_hidden_reversal_even_when_neither_endpoint_touches_it(self):
        c = self.make(self.data + tick(1) + tick(2) + tick(2.8),
                      seam(3, 2.5) + tick(4) + tick(5) + tick(6))
        a = report(c, sample(3, 1), sample(4, 4))
        self.assertTrue(all(r['tick_ends']['counters'] for r in a['samples']))
        self.assertIn('projection_reversal', a['edges'][0]['reasons'])
        self.assertIsNone(a['ordered'])

    def test_left_exact_change_conflicting_checkpoint_and_unsupported_inputs(self):
        snap = state_snapshot(2.25, self.actor, counters=(0, 1, 0, 0), gold=(0, 0))
        c = self.make(self.data + self.k(1) + tick(2) + snap + tick(3) + tick(4))
        x = report(c, sample(1, 1), sample(2, 3))
        self.assertEqual(x['samples'][0]['reasons'], ['left_edge'])
        self.assertEqual(x['samples'][1]['reasons'], ['checkpoint_conflict'])
        self.assertIsNone(x['ordered'])
        bad = self.make(self.data + tick(1) + tick(2) + b'?')
        self.assertIn('framing', report(bad, sample(0, 1), sample(1, 2))['edges'][0]['reasons'])

    def test_missing_input_never_implies_zero(self):
        c = self.make(self.data + resource(.5, float('nan'), 6, entity=self.actor)
                      + tick(1) + tick(2) + tick(3))
        r = report(c, signal(0, 1, gold_balance=0), sample(1, 2))
        self.assertIn('unavailable', r['samples'][0]['reasons'])
        self.assertIsNone(r['ordered'])
        empty = dict(index=1, ready=True, hud_second=None)
        r = report(c, sample(0, 1), empty)
        self.assertIn('no_readings', r['edges'][0]['reasons'])
        self.assertIsNone(r['ordered'])

    def test_new_sample_after_unready_frame_cannot_bridge_or_relabel_it(self):
        c = self.make(self.data + tick(1) + tick(2) + tick(3) + tick(4))
        r = report(c, sample(0, 1), sample(1, 2, ready=False), sample(2, 3))
        self.assertTrue(all('not_ready' in e['reasons'] for e in r['edges']))
        self.assertIsNone(r['ordered'])
        for context in ('post-seek', 'unknown', 'sequential-5x'):
            r = report(c, sample(0, 1), sample(1, 2), context=context)
            self.assertIn('exploration_only', r['edges'][0]['reasons'])
            self.assertIsNone(r['ordered'])
            self.assertFalse(r['can_score_capture'])

    def test_omissions_and_playhead_are_reported_without_changing_the_hud(self):
        c = self.make(self.data + tick(1) + tick(2) + tick(3))
        r = report(c, sample(4, 1), sample(9, 2, playhead_second=0))
        for marker in ['missing_sample', 'playhead_reversal', 'clock_disagreement']:
            self.assertIn(marker, r['edges'][0]['reasons'])
        self.assertEqual(r['samples'][1]['hud_second'], 2)
        self.assertIsNone(r['samples'][1]['tick_ends'])
        self.assertIsNone(report(c, sample(0, 1), sample(1, 2, playhead_second=None))['ordered'])

    def test_counter_list_never_truncates_silently(self):
        c = self.make(self.data + tick(1) + self.k(1.25) * 65 + tick(2) + tick(3))
        r = report(c, sample(1, 1), sample(2, 2, 68))
        self.assertTrue(r['ordered']['counters'])
        self.assertTrue(r['edges'][0]['rows_overflow'])
        self.assertIsNone(r['edges'][0]['counter_rows'])


class Command(HudCase):
    def setUp(self):
        super().setUp()
        self.body = self.data + tick(1) + self.k(1.5) + tick(2) + tick(3)
        self.start.write_bytes(self.body)

    def cli(self, text, *options, error=False):
        from vg.decoder_v2.hud_trace import main
        out, err = io.StringIO(), io.StringIO()
        with patch('sys.stdin', io.StringIO(text)), redirect_stdout(out), redirect_stderr(err):
            code = main([str(self.start), *options])
        self.assertEqual(code, 2 if error else 0)
        for s in ('private.', 'Same', 'SENTINEL', 'payload', 'native_actor_id', str(self.root)):
            self.assertNotIn(s, out.getvalue() + err.getvalue())
        if '--template' not in options:
            self.assertNotIn('sha256:', out.getvalue() + err.getvalue())
        if error:
            self.assertEqual(out.getvalue(), '')
            self.assertTrue(err.getvalue())
            return
        self.assertFalse(err.getvalue())
        return json.loads(out.getvalue())

    def doc(self):
        template = self.cli('', '--template')
        self.assertEqual(template['samples'], [])
        self.assertEqual(template['context'], 'unknown')
        return template | dict(context='sequential-1x', samples=[sample(4, 1), sample(5, 2, 4)])

    def test_private_template_binding_and_input_immutable(self):
        doc = self.doc()
        self.assertTrue(self.cli(json.dumps(doc))['ordered']['counters'])
        self.assertEqual(self.body, self.start.read_bytes())
        self.start.write_bytes(self.body + tick(4))
        self.cli(json.dumps(doc), error=True)

    def test_local_sheet_cannot_assert_semantics_or_aliases(self):
        doc = self.doc()
        for patch in (dict(hud_second=False), dict(playhead_second=-1), dict(index=4), dict(ready=1),
                      dict(team_kills=[3]), dict(team_kills=[3, 0.0]), dict(team_kills=[True, 0]),
                      dict(readings={'P7': {'kills': 1}}), dict(readings={'P1': {'net_worth': 1}}),
                      dict(readings={'SENTINEL': {'kills': 1}}), dict(winner=2)):
            self.cli(json.dumps(doc | dict(samples=[doc['samples'][0], doc['samples'][1] | patch])), error=True)

    def test_bounded_duplicate_free_json_and_unsupported_schema(self):
        doc = self.doc()
        for text in ('', '[]', '{"context":1,"context":1}', '[' * 1200 + ']' * 1200,
                     json.dumps(doc).replace('"ready": true', '"ready": false, "ready": true'),
                     json.dumps(doc) + ' ' * (256 * 1024), json.dumps(doc | dict(context='SENTINEL')),
                     json.dumps(doc | dict(schema_version='other')), json.dumps(doc | dict(samples=[])),
                     json.dumps(doc | dict(samples=[sample(i, 1) for i in range(129)]))):
            self.cli(text, error=True)

    def test_recheck_failure_before_output(self):
        from vg.decoder_v2.record_inspection import Inspection
        text = json.dumps(self.doc())
        with patch.object(Inspection, 'recheck', side_effect=[None, ValueError('SENTINEL')]):
            self.cli(text, error=True)

    def test_packed_scope_uses_numbered_payloads(self):
        a, b = block() + tick(1) + tick(2), block(3) + tick(4)
        self.start.write_bytes(a + b)
        together = self.cli('', '--template', '--packed')
        self.start.write_bytes(a)
        self.start.with_name('private.1.vgr').write_bytes(b)
        self.assertEqual(self.cli('', '--template'), together)
