"""Public invocation, local stdin and output guards. Synthetic captures only."""

from contextlib import redirect_stderr, redirect_stdout
import io
import json
from unittest.mock import patch

from tests.test_hud_clock import HudCase, tick
from tests.test_player_state_actor_evidence import create_recording
from vg.decoder_v2.inspect_records import main


class HudCliTests(HudCase):
    def setUp(self):
        super().setUp()
        self.source = self.data + tick(1) + self.k(1.5) + tick(2) + tick(3)
        self.start.write_bytes(self.source)

    def run_cli(self, *args, readings='', code=0):
        out, err = io.StringIO(), io.StringIO()
        with patch('sys.stdin', io.StringIO(readings)), redirect_stderr(err), redirect_stdout(out):
            try:
                actual = main([str(self.start), *args])
            except SystemExit as exc:
                actual = exc.code
        self.assertEqual(actual, code, err.getvalue())
        self.assertEqual(self.start.read_bytes(), self.source)
        for hidden in ('Same', 'private.', 'LOCAL_ONLY', str(self.root), 'sha256:', 'native_actor_id'):
            self.assertNotIn(hidden, out.getvalue() + err.getvalue())
        if code:
            self.assertEqual(out.getvalue(), '')
        return json.loads(out.getvalue()) if out.getvalue() else None

    def test_many_windows_one_recording_no_raw_scope(self):
        report = self.run_cli('--hud-second', '2', '--hud-second', '1', '--hud-second', '12')
        self.assertEqual(report['schema_version'], 'decoder_v2.hud_clock.v1')
        self.assertEqual(report['teams']['P1'], 1)
        self.assertEqual([w['hud_second'] for w in report['windows']], [2, 1, 12])
        self.assertEqual([w['status'] for w in report['windows']], ['conditional', 'conditional', 'withheld'])
        self.assertFalse(any(w['can_score_capture'] for w in report['windows']))
        self.assertIsNone(report['windows'][0]['playhead_second'])
        self.assertEqual(report['clock']['reversals'], 0)
        self.assertNotIn('comparison', report['windows'][0])
        self.assertEqual(self.run_cli()['schema_version'], 'decoder_v2.record_inspection.v1')

    def test_local_stdin_comparison_with_observed_playhead(self):
        output = self.root / 'audit.json'
        args = ('--hud-second', '1', '--capture-context', 'post-seek', '--playhead-second', '4',
                '--hud-stdin', '--format', 'json', '-o', str(output))
        observed = '{"P1":{"kills":1,"gold_balance":0}}'
        self.run_cli(*args, readings=observed)
        rows = json.loads(output.read_bytes())
        sample, = rows['windows']
        self.assertEqual(sample['context'], 'post-seek')
        self.assertEqual(sample['playhead_second'], 4)
        self.assertEqual(sample['comparison']['cells']['P1']['kills'], 'timing_sensitive')
        self.assertFalse(sample['can_score_capture'])
        self.run_cli(*args, readings=observed, code=2)
        self.assertEqual(rows, json.loads(output.read_bytes()))
        self.run_cli('--hud-second', '2', '-o', str(self.start), code=2)

    def test_private_unknown_or_duplicate_keys_and_bad_scalars_are_rejected(self):
        output = self.root / 'output.json'
        for readings in ('', '[]', '{"LOCAL_ONLY":{"kills":12}}', '{"P1":{"kills":null}}',
                         '{"P1":{"kills":0,"kills":1}}', '{"P1":{"kills":true}}',
                         '{"P1":{"kills":0},"P1":{"kills":1}}', '{"P1":{"kills":NaN}}',
                         '{"P1":{"kills":0}}' + ' ' * 8192, '[' * 3000 + ']' * 3000):
            self.run_cli('--hud-second', '1', '--hud-stdin', '-o', str(output), readings=readings, code=2)
            self.assertFalse(output.exists())

    def test_arguments_are_bounded_and_never_modify_other_modes(self):
        for args in (('--hud-stdin',), ('--playhead-second', '0'), ('--capture-context', 'post-seek'),
                     ('--hud-second', '1', '--hud-second', '1'),
                     ('--hud-second', '1', '--hud-second', '2', '--playhead-second', '0'),
                     ('--hud-second', '1', '--hud-second', '2', '--hud-stdin'),
                     ('--hud-second', '1', '--record', '4'), ('--hud-second', '1', '--opcode', '0x046f'),
                     ('--hud-second', '1', '--format', 'html', '-o', str(self.root / 'out.html')),
                     ('--hud-second', '1', '--raw', '-o', str(self.root / 'out.json')),
                     ('--hud-second', '1', '--limit', '1'), ('--hud-second', '1', '--boundary-evidence'),
                     ('--hud-second', str(2**32)), ('--hud-second', '1.2'),
                     tuple(part for s in range(129) for part in ('--hud-second', str(s)))):
            with self.subTest(options=args[:4]):
                self.run_cli(*args, code=2)

    def test_roster_sizes_are_local_not_a_guessed_default(self):
        self.source = create_recording(5)[0] + tick(1) + tick(2)
        self.start.write_bytes(self.source)
        report = self.run_cli('--hud-second', '1')
        self.assertEqual(len(report['teams']), 10)
        self.assertEqual(len(report['windows'][0]['fields']), 10)
        self.source += b'?'
        self.start.write_bytes(self.source)
        report = self.run_cli('--hud-second', '1')
        self.assertIsNone(report['teams'])
        self.assertEqual(report['windows'][0]['status'], 'withheld')
        report = self.run_cli('--hud-second', '1', '--hud-stdin', readings='{"P1":{"kills":0}}')
        w = report['windows'][0]
        self.assertEqual(w['status'], 'withheld')
        self.assertIn('framing', w['reasons'])
        self.assertIsNone(w['comparison']['cells'])
        self.assertIsNone(w['comparison']['rules']['nearest_even']['recording'])
