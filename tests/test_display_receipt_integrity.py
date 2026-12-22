"""Exercise receipt validation through the same CLI and API as recorded state."""

from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
import io
import json
from pathlib import Path
import tempfile
import unittest

from tests.test_display_values import float_value, receipt
from tests.test_native_inventory import anchor, packet
from tests.test_native_roster import roster
from tests.test_player_state_service import recording, state_snapshot
from vg.core.display_values import DisplayEvidenceError
from vg.decoder_v2.decode_match import main
from vg.decoder_v2.player_state import decode_player_state


class DisplayReceiptIntegrityTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.replay = self.root / 'case.0.vgr'
        self.replay.write_bytes(recording(gold=(25.5, 10899.3955078125)) + packet(2, 1))
        self.receipt = receipt(decode_player_state(self.replay))
        self.path = self.root / 'evidence.json'
        self.output = self.root / 'current.json'
        self.output.write_bytes(b'previous')

    def reject(self, evidence):
        with self.assertRaises(DisplayEvidenceError):
            decode_player_state(self.replay, runtime_evidence=evidence)

    def reject_cli(self, *args):
        stderr = io.StringIO()
        originals = self.replay.read_bytes(), self.output.read_bytes()
        with redirect_stderr(stderr), redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as exit_info:
            main([str(self.replay), *args, '-o', str(self.output)])
        self.assertEqual(exit_info.exception.code, 2)
        self.assertNotIn('Traceback', stderr.getvalue())
        self.assertEqual((self.replay.read_bytes(), self.output.read_bytes()), originals)

    def test_counts_require_integers_not_truthy_or_float_values(self):
        for key in ('source_sections_rehashed', 'terminal', 'final'):
            for value in (True, 1.0):
                evidence = deepcopy(self.receipt)
                case = evidence['cases'][0]
                target = case if key == 'source_sections_rehashed' else case['event_counts']
                target[key] = value
                with self.subTest(key=key, value=value):
                    self.reject(evidence)

    def test_one_trace_event_cannot_be_both_a_gold_label_and_terminal_call(self):
        self.receipt['cases'][0]['clock']['terminal_seq'] = 3
        self.reject(self.receipt)

    def test_formatter_events_cannot_be_shared_by_different_players(self):
        self.replay.write_bytes(recording(gold=(25.5, 10899.3955078125))
            + roster(8, b'Other') + state_snapshot(actor=8, gold=(25.5, 10899.3955078125)))
        evidence = receipt(decode_player_state(self.replay))
        rows = evidence['cases'][0]['gold']
        rows.append(dict(rows[0], actor_id=8))
        self.reject(evidence)
        rows[1].update(last_format_row_seq=7, format_seq=8, label_seq=9)
        result = decode_player_state(self.replay, runtime_evidence=evidence)
        self.assertEqual(len(result.display_values['gold']), 2)
        self.assertFalse(result.definitive_analysis['eligible'])

    def test_explicit_screen_disagreements_cannot_be_reported_as_observed_labels(self):
        for key in ('screen_label_matches', 'retained_label_matches'):
            for bad in (False, 1, None):
                evidence = deepcopy(self.receipt)
                evidence['cases'][0]['gold'][0][key] = bad
                with self.subTest(key=key, bad=bad):
                    self.reject(evidence)

    def test_unavailable_clock_requires_explicit_null_and_zero_is_not_false(self):
        (self.root / 'case.1.vgr').write_bytes(anchor(3, 200))
        evidence = receipt(decode_player_state(self.replay))
        clock = evidence['cases'][0]['clock']
        clock.update(last_anchor=float_value(200))
        self.assertIsNone(clock['decoder_eof_seconds'])
        decode_player_state(self.replay, runtime_evidence=evidence)
        del clock['decoder_eof_seconds']
        self.reject(evidence)
        (self.root / 'case.1.vgr').unlink()
        self.replay.write_bytes(anchor(0, 0) + roster(7, b'Other') +
                                state_snapshot(gold=(25.5, 10899.3955078125)))
        evidence = receipt(decode_player_state(self.replay))
        evidence['cases'][0]['clock'].update(last_anchor=float_value(0), decoder_eof_seconds=False)
        self.reject(evidence)

    def test_an_empty_actor_set_cannot_validate_a_terminal_result(self):
        self.replay.write_bytes(anchor())
        evidence = receipt(decode_player_state(self.replay))
        evidence['cases'][0]['gold'] = []
        self.reject(evidence)

    def test_cli_rejects_malformed_or_ambiguous_json_and_preserves_previous_report(self):
        data = json.dumps(self.receipt).encode()
        for label, payload in (
            ('null', b'null'),
            ('invalid UTF-8', bytes([255])),
            ('repeated field', data.replace(b'"terminal": 1', b'"terminal": 0, "terminal": 1')),
            ('non-finite', data.replace(b'"bits":', b'"unused": NaN, "bits":')),
            ('float overflow', data.replace(b'"bits":', b'"unused": 1e500, "bits":')),
            ('oversized integer', b'{"x":' + b'7' * 5000 + b'}'),
        ):
            with self.subTest(label=label):
                self.path.write_bytes(payload)
                self.reject_cli('--display-evidence', str(self.path))
                self.assertEqual(self.path.read_bytes(), payload)

    def test_out_of_range_numbers_cannot_escape_as_tracebacks_or_infinite_json(self):
        self.receipt['cases'][0]['gold'][0]['format_input']['value'] = 10**400
        self.reject(self.receipt)
        self.path.write_text(json.dumps(self.receipt))
        self.reject_cli('--display-evidence', str(self.path))
        for speed in (10**400, 1e308):
            with self.subTest(speed=speed), self.assertRaises(DisplayEvidenceError):
                decode_player_state(self.replay, playback_speed=speed)
        self.reject_cli('--playback-speed', '1e308')

    def test_observed_float_only_exports_validated_fields_and_is_detached(self):
        supplied = self.receipt['cases'][0]['gold'][0]['format_input']
        original = supplied.copy()
        supplied['extra'] = 'unrelated metadata'
        state = decode_player_state(self.replay, runtime_evidence=self.receipt)
        supplied['value'] = 0
        observed = state.display_values['gold'][0]['observed']
        self.assertEqual(observed['formatter_input'], original)
        self.assertNotIn('unrelated metadata', json.dumps(state.to_dict(), allow_nan=False))

    def test_receipt_shows_raw_label_and_whole_second_disagreements_without_certification(self):
        case = self.receipt['cases'][0]
        case['clock'].update(terminal_clock=float_value(110.75), time_format_input=float_value(110.75))
        state = decode_player_state(self.replay, runtime_evidence=self.receipt)
        display = state.display_values
        self.assertFalse(display['gold'][0]['observed']['matches_direct_raw_label'])
        self.assertEqual(display['time']['observed']['display_minus_projected_whole_seconds'], 8)
        self.assertFalse(display['server_final_result_certified'])
        self.assertFalse(state.definitive_analysis['eligible'])
        case['gold'][0].update(format_input=float_value(10899.3955078125), label='10.9k')
        case['clock'].update(terminal_clock=float_value(101.75), time_format_input=float_value(101.75),
                             screenshot_duration_display='1:41')
        self.path.write_text(json.dumps(self.receipt))
        with redirect_stdout(io.StringIO()):
            self.assertEqual(main([str(self.replay), '--display-evidence', str(self.path),
                                   '-o', str(self.output)]), 0)
        output = json.loads(self.output.read_text())['display_values']
        self.assertTrue(output['gold'][0]['observed']['matches_direct_raw_label'])
        self.assertEqual(output['time']['observed']['display_minus_projected_whole_seconds'], -1)
        self.assertFalse(output['server_final_result_certified'])

    def test_missing_projection_stays_unknown_when_display_is_observed(self):
        (self.root / 'case.1.vgr').write_bytes(anchor(3, 200))
        evidence = receipt(decode_player_state(self.replay))
        evidence['cases'][0]['clock'].update(last_anchor=float_value(200))
        state = decode_player_state(self.replay, runtime_evidence=evidence)
        time = state.display_values['time']
        self.assertIsNone(time['raw']['seconds'])
        self.assertIsNone(time['observed']['display_minus_projected_whole_seconds'])
        self.assertIsNone(decode_player_state(self.replay).display_values['time']['observed'])
