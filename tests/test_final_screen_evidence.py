"""Generated fixtures test joins and validation, without real replay or screen data."""

import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

from tests.test_display_values import float_value, receipt
from tests.test_native_inventory import anchor, packet
from tests.test_native_roster import roster
from tests.test_native_stats import attribute
from tests.test_player_state_service import state_snapshot
from vg.analysis.final_screen_comparison import compare_final_screen
from vg.core.stat_evidence import frame_scope
from vg.decoder_v2.player_state import decode_player_state


def request(team=2, reason=0):
    return packet(2, 0x03f1, struct.pack('>IBB', team, reason, 0))


class FinalScreenEvidenceTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.replay = self.root / 'match.0.vgr'
        self.image = self.root / 'screen.png'
        self.image.write_bytes(b'synthetic image placeholder for hash checks')
        self.observation = self.root / 'screen.json'
        self.report = self.root / 'report.json'
        self.payload = {
            'schema_version': 'vg.final-screen-observation.v1',
            'capture_stage': 'final_screen',
            'screenshot_sha256': hashlib.sha256(self.image.read_bytes()).hexdigest(),
            'provenance': {'transcription_method': 'manual_visual', 'observed_at_utc': '2026-01-01T00:00:00Z'},
            'screen_side_to_team': {'blue': 'left', 'orange': 'right'},
            'winner_screen_side': 'orange', 'duration_display': '1:50',
            'players': [
                {'entity_id_be': 7, 'name': 'Same', 'screen_side': 'blue',
                 'kills': 5, 'deaths': 2, 'assists': 3, 'cs': 4, 'gold_display': '10.8k'},
                {'entity_id_be': 65543, 'name': 'Same', 'screen_side': 'orange',
                 'kills': 2, 'deaths': 5, 'assists': 1, 'cs': 11, 'gold_display': '1.2k'},
            ],
        }
        self.first = roster(7, b'Same') + state_snapshot(
            actor=7, counters=(5, 2, 3, 4), gold=(25.5, 10899.3955078125))
        self.second = roster(65543, b'Same', team=2) + state_snapshot(
            actor=65543, counters=(2, 5, 1, 11), gold=(10, 1200))
        self.data = anchor() + self.first + self.second
        self.bind(self.data + request())

    def bind(self, data, *extra):
        sections = list(enumerate((data, *extra)))
        for number, block in sections:
            (self.root / f'match.{number}.vgr').write_bytes(block)
        self.payload['replay_scope'] = frame_scope(sections)
        self.save()

    def save(self):
        self.observation.write_text(json.dumps(self.payload), encoding='utf-8')

    def compare(self, **kwargs):
        return compare_final_screen(str(self.replay), str(self.observation), str(self.image), **kwargs)

    def cli(self, *args):
        return subprocess.run(
            [sys.executable, '-B', '-m', 'vg.analysis.final_screen_comparison', str(self.replay),
             '--observation', str(self.observation), '--screenshot', str(self.image),
             '-o', str(self.report), *map(str, args)],
            cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True, timeout=45,
        )

    def test_framed_actor_ids_and_duplicate_names_survive_the_real_cli(self):
        self.payload['players'].reverse()
        self.save()
        result = self.cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(self.report.read_bytes())
        self.assertEqual([(p['entity_id_be'], p['fields']['kills']['native'])
                          for p in report['players']], [(65543, 2), (7, 5)])
        self.assertEqual((report['matched_fields'], report['compared_fields']), (8, 8))
        self.assertFalse(report['accepted_for_index'])

    def test_low_bits_cannot_substitute_for_a_framed_actor(self):
        self.payload['players'].pop()
        self.save()
        with self.assertRaisesRegex(ValueError, 'roster'):
            self.compare()
        self.bind(anchor() + self.first + roster(65543, b'Same', team=2) + request())
        with self.assertRaisesRegex(ValueError, 'spawn|roster'):
            self.compare()

    def test_partial_counter_reader_counts_only_available_fields(self):
        bad = state_snapshot(actor=65543, counters=(2.5, 5, 1, 11))
        self.bind(anchor() + self.first + roster(65543, b'Same', team=2) + bad + request())
        result = self.compare()
        self.assertEqual(result['comparison_status'], 'unavailable')
        self.assertEqual((result['matched_fields'], result['compared_fields'],
                          result['unavailable_fields']), (4, 4, 4))
        self.assertEqual(result['players'][0]['fields']['kills']['native'], 5)
        self.assertIsNone(result['players'][1]['fields']['kills']['native'])

    def test_record_order_survives_an_unmappable_clock_jump(self):
        self.bind(self.data, anchor(1, 200) + request())
        report = self.compare()
        self.assertIsNone(report['as_of_game_time'])
        self.assertEqual(report['comparison_status'], 'matched')
        self.assertFalse(report['recording_evidence']['native_clock']['valid'])

    def test_empty_screenshot_cannot_be_evidence_even_if_rehashed(self):
        self.image.write_bytes(b'')
        self.payload['screenshot_sha256'] = hashlib.sha256(b'').hexdigest()
        self.save()
        with self.assertRaisesRegex(ValueError, 'empty'):
            self.compare()

    def test_ambiguous_json_does_not_publish_over_a_previous_report(self):
        original = self.observation.read_text(encoding='utf-8')
        self.report.write_bytes(b'prior')
        for invalid in (original.replace('"kills": 5', '"kills": 99, "kills": 5'),
                        original.replace('"manual_visual"', '"manual_visual", "extra": 1e999'),
                        original.replace('"manual_visual"', '"manual_visual", "extra": NaN')):
            self.observation.write_text(invalid, encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'duplicate|non-finite'):
                self.compare()
        result = self.cli()
        self.assertEqual(result.returncode, 2)
        self.assertNotIn('Traceback', result.stderr)
        self.assertEqual(self.report.read_bytes(), b'prior')

    def test_reserved_actor_ids_and_wrong_team_are_rejected(self):
        for actor in (0, 0xffffffff, 1 << 32, True):
            self.payload['players'][1]['entity_id_be'] = actor
            self.save()
            with self.assertRaises(ValueError):
                self.compare()
        self.payload['players'][1]['entity_id_be'] = 65543
        self.payload['players'][1]['screen_side'] = 'blue'
        self.save()
        with self.assertRaisesRegex(ValueError, 'side'):
            self.compare()

    def test_last_team_byte_cannot_turn_a_conflicting_roster_into_winner_evidence(self):
        self.bind(anchor() + roster(7, b'Same', team=2) + self.first + self.second + request())
        self.report.write_bytes(b'prior')
        with self.assertRaisesRegex(ValueError, 'side|team'):
            self.compare()
        result = self.cli()
        self.assertEqual(result.returncode, 2)
        self.assertNotIn('Traceback', result.stderr)
        self.assertEqual(self.report.read_bytes(), b'prior')

    def test_winner_needs_both_teams_in_the_framed_roster(self):
        self.payload['players'] = self.payload['players'][:1]
        for winner, team in (('blue', 1), ('orange', 2)):
            with self.subTest(winner=winner):
                self.payload['winner_screen_side'] = winner
                self.bind(anchor() + self.first + request(team))
                result = self.compare()
                check = result['result_checks']['winner_request']
                self.assertEqual(check['status'], 'unavailable')
                self.assertIsNone(check['observed_team_id'])
                self.assertEqual(check['queued_team_id'], team)
                self.assertEqual(result['observed_winner']['screen_side'], winner)
                self.assertIsNone(result['observed_winner']['recorded_team'])
                self.assertEqual(result['matched_fields'], 4)
                self.assertFalse(result['accepted_for_index'])

    def test_unsupported_end_layout_does_not_leave_one_apparently_unique_request(self):
        for payload in (b'', bytes(5), bytes(7)):
            unknown = packet(2, 0x03f1, payload)
            for events in (unknown + request(), request() + unknown):
                with self.subTest(payload=payload, first=events.startswith(unknown)):
                    self.bind(self.data + events)
                    result = self.compare()
                    checks = result['result_checks']
                    self.assertEqual(checks['winner_request']['status'], 'unavailable')
                    self.assertIsNone(checks['winner_request']['queued_team_id'])
                    timeline = checks['end_request_timeline']
                    self.assertEqual(timeline['status'], 'unsupported_layout')
                    self.assertEqual(timeline['record_count'], 2)
                    self.assertEqual(timeline['unsupported_layout_count'], 1)
                    self.assertIsNone(timeline['boundary'])
                    self.assertEqual(result['matched_fields'], 8)

    def test_unsupported_end_layout_withholds_refresh_but_keeps_direct_resources(self):
        extra = packet(2, 0x03f1, bytes(5))
        for events in (extra + request(), request() + extra):
            with self.subTest(unsupported_first=events.startswith(extra)):
                self.bind(self.data + events)
                state = decode_player_state(self.replay)
                self.assertEqual(len(state.end_requests), 1)
                rows = state.display_values['gold']
                self.assertEqual(len(rows), 2)
                self.assertTrue(all(row['direct_raw_candidate'] is not None for row in rows))
                self.assertTrue(all(row['recorded_refresh_candidate'] is None for row in rows))
                self.assertEqual(state.query_timing['coverage']['unsupported_end_record_count'], 1)

    def test_unknown_end_layout_is_diagnostic_only_at_recorded_end(self):
        self.bind(self.data + packet(1, 0x03f1), anchor(2, 102) + packet(2, 0x03f1, bytes(7)))
        state = decode_player_state(self.replay)
        self.assertEqual(state.end_requests, ())
        self.assertEqual(state.query_timing['coverage']['unsupported_end_record_count'], 2)
        self.assertFalse(state.definitive_analysis['eligible'])
        early = decode_player_state(self.replay, at_record_time=0)
        self.assertNotIn('unsupported_end_record_count', early.query_timing['coverage'])

    def test_unsupported_end_layout_withholds_screen_gold_comparisons(self):
        self.payload['team_gold_display'] = {'blue': '10.9k', 'orange': '1.2k'}
        self.bind(self.data + request(), anchor(2, 102) + packet(2, 0x03f1))
        result = self.compare()
        checks = result['result_checks']
        self.assertEqual(checks['end_request_timeline']['status'], 'unsupported_layout')
        self.assertEqual(result['matched_fields'], 8)
        for player in result['players']:
            self.assertIsNotNone(player['gold']['direct_eof']['label'])
            self.assertEqual(player['gold']['recorded_refresh']['status'], 'unavailable')
        for side in ('blue', 'orange'):
            self.assertEqual(checks['team_gold'][side]['recorded_sum']['status'], 'unavailable')

    def test_no_boundary_for_missing_multiple_or_unqueued_end_records(self):
        for events, expected in ((b'', 'missing'), (request() + request(), 'multiple'),
                                 (request(1, 5), 'validation_error'), (request(1, 8), 'no_op')):
            with self.subTest(expected=expected):
                self.bind(self.data + events)
                checks = self.compare()['result_checks']
                self.assertEqual(checks['end_request_timeline']['status'], expected)
                self.assertIsNone(checks['end_request_timeline']['boundary'])
                self.assertEqual(checks['winner_request']['status'], 'unavailable')

    def test_request_and_eof_can_differ_even_with_equal_record_times(self):
        self.payload['players'][0]['kills'] = 6
        self.bind(self.data + request() + attribute(2), anchor(2, 103))
        report = self.compare()
        self.assertEqual(report['matched_fields'], 8)
        checks = report['result_checks']
        event = checks['end_request_timeline']['boundary']
        self.assertEqual(event['following_same_time'], 2)
        self.assertEqual(event['following_later_time'], 0)
        self.assertEqual(event['record_seconds_to_eof'], 0)
        self.assertEqual(event['projected_game_seconds'], 102)
        self.assertEqual(event['observed_minus_projected_whole_seconds'], 8)
        self.assertEqual(event['projection_status'], 'mismatch')
        self.assertEqual(checks['duration_projection']['eof_seconds'], 103)
        self.assertIsNone(report['observed_duration']['native_seconds'])

    def test_later_records_keep_their_own_clock_and_counter_updates(self):
        self.payload['duration_display'] = '1:42'
        self.payload['players'][0]['kills'] = 7
        self.bind(self.data + request() + attribute(2) + attribute(3))
        result = self.compare()
        checks = result['result_checks']
        event = checks['end_request_timeline']['boundary']
        self.assertEqual((event['following_same_time'], event['following_later_time']), (1, 1))
        self.assertEqual(event['record_seconds_to_eof'], 1)
        self.assertEqual(event['projection_status'], 'matched')
        self.assertEqual(checks['duration_projection']['status'], 'mismatch')
        self.assertEqual(result['matched_fields'], 8)
        self.assertFalse(checks['server_final_result_certified'])

    def test_no_request_clock_from_a_later_anchor_or_unmapped_recording(self):
        for section in (request() + anchor(2, 102), anchor(1, 200) + request()):
            with self.subTest(anchor_first=section.startswith(anchor(1, 200))):
                self.bind(self.data, section)
                checks = self.compare()['result_checks']
                event = checks['end_request_timeline']['boundary']
                self.assertIsNone(event['projected_game_seconds'])
                self.assertIsNone(event['observed_minus_projected_whole_seconds'])
                self.assertEqual(event['projection_status'], 'unavailable')
                self.assertEqual(event['record_seconds_to_eof'], 0)
                self.assertEqual(checks['winner_request']['status'], 'matched')

    def test_playback_estimate_is_explicit_and_independent_of_the_screen(self):
        plain = self.compare()
        self.assertIsNone(plain['result_checks']['playback_projection'])
        report = self.compare(playback_speed=5.375)
        playback = report['result_checks'].pop('playback_projection')
        self.assertEqual(playback['scope'], 'recorded_end')
        self.assertEqual(playback['status'], 'matched')
        self.assertEqual(playback['observed_minus_estimated_whole_seconds'], 0)
        self.assertEqual(playback['estimate']['seconds'], 110.75)
        self.assertEqual(playback['estimate']['status'], 'estimated')
        plain['result_checks'].pop('playback_projection')
        self.assertEqual(report, plain)
        self.payload['duration_display'] = '1:51'
        self.save()
        updated = self.compare(playback_speed=5.375)['result_checks']['playback_projection']
        self.assertEqual(updated['status'], 'mismatch')
        self.assertEqual(updated['observed_minus_estimated_whole_seconds'], 1)
        self.assertEqual(updated['estimate'], playback['estimate'])

    def test_cli_projects_at_eof_with_the_state_reader_and_keeps_the_request_separate(self):
        self.bind(self.data + request(), anchor(3, 103) + packet(5, 1))
        run = self.cli('--playback-speed', '5')
        self.assertEqual(run.returncode, 0, run.stderr)
        report = json.loads(self.report.read_bytes())
        checks = report['result_checks']
        self.assertEqual(checks['end_request_timeline']['boundary']['projected_game_seconds'], 102)
        self.assertEqual(checks['duration_projection']['eof_seconds'], 105)
        state = decode_player_state(self.replay, playback_speed=5)
        playback = checks['playback_projection']
        self.assertEqual(playback['estimate'], state.display_values['time']['playback_clock_estimate'])
        self.assertEqual(playback['estimate']['seconds'], 113)
        self.assertEqual(playback['status'], 'mismatch')
        self.assertEqual(playback['observed_minus_estimated_whole_seconds'], -3)
        self.assertIsNone(report['observed_duration']['native_seconds'])
        self.assertFalse(report['accepted_for_index'])

    def test_speed_cannot_restore_an_unknown_clock(self):
        self.bind(self.data, anchor(1, 200) + request())
        checks = self.compare(playback_speed=5)['result_checks']
        estimate = checks['playback_projection']
        self.assertEqual(estimate['status'], 'unavailable')
        self.assertIsNone(estimate['estimate'])
        self.assertIsNone(estimate['observed_minus_estimated_whole_seconds'])
        self.assertEqual(checks['duration_projection']['status'], 'unavailable')

    def test_receipt_speed_is_never_selected_automatically(self):
        evidence = self.make_receipt()
        evidence['cases'][0]['clock']['multiplier'] = 5
        path = self.root / 'display.json'
        path.write_text(json.dumps(evidence))
        checks = self.compare(display_evidence_file=path)['result_checks']
        self.assertIsNone(checks['playback_projection'])
        checks = self.compare(display_evidence_file=path, playback_speed=1)['result_checks']
        self.assertEqual(checks['playback_projection']['status'], 'mismatch')
        self.assertEqual(checks['terminal_display']['duration']['status'], 'matched')
        self.assertEqual(checks['playback_projection']['estimate']['seconds'], 102)

    def test_invalid_playback_speed_never_replaces_a_report(self):
        for speed in (True, 0, -1, '5', float('nan'), float('inf'), sys.float_info.max):
            with self.subTest(speed=speed), self.assertRaises(ValueError):
                self.compare(playback_speed=speed)
        self.report.write_bytes(b'original')
        result = self.cli('--playback-speed', 'nan')
        self.assertEqual(result.returncode, 2)
        self.assertNotIn('Traceback', result.stderr)
        self.assertEqual(self.report.read_bytes(), b'original')

    def make_receipt(self):
        receipt_data = receipt(decode_player_state(self.replay))
        case = receipt_data['cases'][0]
        case['screenshot_sha256'] = self.payload['screenshot_sha256']
        case['gold'].insert(0, {
            'actor_id': 65543, 'native7': float_value(1200),
            'format_input': float_value(1200), 'label': '1.2k',
            'last_format_row_seq': 7, 'format_seq': 8, 'label_seq': 9,
            'last_format_previous_cache': 11,
        })
        clock = case['clock']
        clock.update(terminal_clock=float_value(110.875), time_format_input=float_value(110.875))
        return receipt_data

    def test_separate_observed_scores_from_projections_and_queued_team(self):
        self.payload.update(team_kills={'blue': 5, 'orange': 2},
                            team_gold_display={'blue': '10.9k', 'orange': '1.2k'})
        self.save()
        result = self.compare()
        checks = result['result_checks']
        self.assertEqual(checks['winner_request']['status'], 'matched')
        self.assertEqual(checks['winner_request']['queued_team_id'], 2)
        self.assertEqual(result['observed_winner']['screen_side'], 'orange')
        self.assertEqual(checks['duration_projection']['observed_seconds'], 110)
        self.assertEqual(checks['duration_projection']['observed_minus_eof_whole_seconds'], 8)
        self.assertEqual(checks['duration_projection']['status'], 'mismatch')
        self.assertIsNone(result['observed_duration']['native_seconds'])
        self.assertEqual(checks['team_kills']['blue']['recorded_player_sum'], 5)
        self.assertEqual(checks['team_kills']['orange']['status'], 'matched')
        self.assertEqual(checks['team_gold']['blue']['display'], '10.9k')
        self.assertIsNone(checks['team_gold']['blue']['exact_value'])
        self.assertEqual(result['players'][0]['gold']['display'], '10.8k')
        self.assertEqual(result['players'][0]['gold']['direct_eof']['label'], '10.9k')
        self.assertEqual(result['players'][0]['gold']['direct_eof']['status'], 'mismatch')
        self.assertIsNone(result['players'][0]['gold']['exact_value'])
        self.assertIsNone(checks['terminal_display'])
        self.assertFalse(checks['server_final_result_certified'])

    def test_scoreboard_absence_ambiguity_and_mismatch_stay_distinct(self):
        self.payload.update(winner_screen_side=None, result_display='Defeat')
        self.save()
        result = self.compare()
        self.assertIsNone(result['observed_winner']['recorded_team'])
        checks = result['result_checks']
        self.assertEqual(checks['winner_request']['status'], 'not_observed')
        self.assertEqual(checks['team_kills']['blue']['status'], 'not_observed')
        self.assertIsNone(checks['team_gold']['orange']['display'])
        self.payload.update(winner_screen_side='blue', team_kills={'blue': 9, 'orange': 2})
        self.save()
        result = self.cli()
        self.assertEqual(result.returncode, 1, result.stderr)
        report = json.loads(self.report.read_bytes())
        self.assertEqual(report['comparison_status'], 'matched')
        self.assertEqual(report['result_checks']['team_kills']['blue']['status'], 'mismatch')
        self.assertEqual(report['result_checks']['winner_request']['status'], 'mismatch')
        self.assertEqual(report['observed_winner']['screen_side'], 'blue')

    def test_obscured_clock_never_borrows_a_projection_or_receipt_time(self):
        self.payload['duration_display'] = None
        self.save()
        evidence = self.root / 'receipt.json'
        evidence.write_text(json.dumps(self.make_receipt()))
        completed = self.cli('--playback-speed', '5', '--display-evidence', evidence)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        report = json.loads(self.report.read_bytes())
        self.assertEqual(report['observed_duration'],
                         {'display': None, 'native_seconds': None, 'status': 'not_observed'})
        self.assertFalse(report['accepted_for_index'])
        self.assertEqual(report['matched_fields'], 8)
        checks = report['result_checks']
        self.assertFalse(checks['server_final_result_certified'])
        eof = checks['duration_projection']
        self.assertEqual(eof['status'], 'not_observed')
        self.assertIsNone(eof['observed_seconds'])
        self.assertIsNone(eof['observed_minus_eof_whole_seconds'])
        self.assertEqual(eof['eof_seconds'], 102)
        playback = checks['playback_projection']
        self.assertEqual(playback['status'], 'not_observed')
        self.assertEqual(playback['estimate']['seconds'], 110)
        self.assertIsNone(playback['observed_minus_estimated_whole_seconds'])
        boundary = checks['end_request_timeline']['boundary']
        self.assertEqual(boundary['projection_status'], 'not_observed')
        self.assertEqual(boundary['projected_game_seconds'], 102)
        self.assertIsNone(boundary['observed_minus_projected_whole_seconds'])
        receipt_check = checks['terminal_display']
        self.assertEqual(receipt_check['duration']['status'], 'not_observed')
        self.assertEqual(receipt_check['duration']['label'], '1:50')
        self.assertEqual((receipt_check['matched_fields'], receipt_check['compared_fields'],
                          receipt_check['not_observed_fields']), (2, 2, 1))

    def test_obscured_clock_on_unmapped_recording_preserves_record_order_only(self):
        self.payload['duration_display'] = None
        self.bind(self.data, anchor(1, 200) + request())
        report = self.compare(playback_speed=5)
        self.assertEqual(report['matched_fields'], 8)
        self.assertIsNone(report['as_of_game_time'])
        checks = report['result_checks']
        self.assertIsNone(checks['playback_projection']['estimate'])
        self.assertIsNone(checks['duration_projection']['eof_seconds'])
        boundary = checks['end_request_timeline']['boundary']
        self.assertIsNone(boundary['projected_game_seconds'])
        self.assertIsNone(boundary['observed_minus_projected_whole_seconds'])
        self.assertEqual(boundary['projection_status'], 'not_observed')

    def test_receipt_without_any_visible_labels_cannot_pass_vacuously(self):
        self.payload['duration_display'] = None
        for player in self.payload['players']:
            player['gold_display'] = None
        self.save()
        self.assertEqual(self.cli().returncode, 0)
        evidence = self.root / 'receipt.json'
        evidence.write_text(json.dumps(self.make_receipt()))
        completed = self.cli('--display-evidence', evidence)
        self.assertEqual(completed.returncode, 1, completed.stderr)
        report = json.loads(self.report.read_bytes())
        self.assertEqual(report['comparison_status'], 'matched')
        check = report['result_checks']['terminal_display']
        self.assertEqual(check['status'], 'not_observed')
        self.assertEqual((check['matched_fields'], check['compared_fields'],
                          check['not_observed_fields']), (0, 0, 3))

    def test_missing_or_malformed_duration_is_distinct_from_explicit_null(self):
        self.payload.pop('duration_display')
        self.save()
        with self.assertRaisesRegex(ValueError, 'duration_display'):
            self.compare()
        for invalid in ('', '0:1', '0:60', '-1:20', 'unknown', False, 0, []):
            self.payload['duration_display'] = invalid
            self.save()
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, 'duration_display'):
                self.compare()

    def test_visible_zero_duration_remains_an_observation_only(self):
        self.payload['duration_display'] = '0:00'
        self.save()
        report = self.compare()
        self.assertEqual(report['observed_duration']['status'], 'observation_only')
        self.assertIsNone(report['observed_duration']['native_seconds'])
        self.assertEqual(report['result_checks']['duration_projection']['observed_seconds'], 0)
        self.assertEqual(report['result_checks']['duration_projection']['status'], 'mismatch')

    def test_unknown_clocks_never_produce_zero_or_an_offset(self):
        self.bind(self.data, anchor(1, 200) + request())
        result = self.compare()['result_checks']['duration_projection']
        self.assertIsNone(result['eof_seconds'])
        self.assertIsNone(result['observed_minus_eof_whole_seconds'])
        self.assertEqual(result['status'], 'unavailable')

    def test_side_mapping_and_ambiguous_end_requests(self):
        self.payload['screen_side_to_team'] = {'blue': 'right', 'orange': 'left'}
        for row, side in zip(self.payload['players'], ('orange', 'blue')):
            row['screen_side'] = side
        self.payload['winner_screen_side'] = 'blue'
        for event in (b'', request(3), request(2, 5), request(2, 8), request() + request(1)):
            self.bind(self.data + event)
            with self.subTest(length=len(event)):
                result = self.compare()['result_checks']['winner_request']
                self.assertEqual(result['status'], 'unavailable')
        self.bind(self.data + request())
        self.assertEqual(self.compare()['result_checks']['winner_request']['status'], 'matched')

    def test_invalid_team_labels_and_counts_are_input_errors(self):
        for key, values in (('team_kills', [None, {'blue': 1}, {'blue': 2, 'orange': True}]),
                            ('team_gold_display', [[], {'blue': '1.0k', 'orange': 1200}])):
            for invalid in values:
                self.payload[key] = invalid
                self.save()
                with self.subTest(key=key), self.assertRaisesRegex(ValueError, key):
                    self.compare()
            self.payload.pop(key)

    def test_one_hidden_team_gold_keeps_the_other_side_comparable(self):
        self.payload['team_gold_display'] = {'blue': None, 'orange': '1.2k'}
        self.save()
        gold = self.compare()['result_checks']['team_gold']
        self.assertEqual(gold['blue']['status'], 'not_observed')
        self.assertEqual(gold['blue']['recorded_sum']['status'], 'not_observed')
        self.assertEqual(gold['orange']['recorded_sum']['status'], 'matched')
        del self.payload['team_gold_display']['blue']
        self.save()
        with self.assertRaisesRegex(ValueError, 'team_gold_display'):
            self.compare()

    def test_hidden_gold_keeps_independent_comparisons_and_estimates(self):
        self.payload['players'][0]['gold_display'] = None
        self.payload['team_gold_display'] = {'blue': '10.9k', 'orange': '1.2k'}
        self.save()
        completed = self.cli()
        self.assertEqual(completed.returncode, 0, completed.stderr)
        result = json.loads(self.report.read_bytes())
        self.assertEqual((result['matched_fields'], result['compared_fields']), (8, 8))
        first, second = result['players']
        gold = first['gold']
        self.assertIsNone(gold['display'])
        self.assertIsNone(gold['exact_value'])
        self.assertEqual(gold['status'], 'not_observed')
        self.assertIsNone(gold['terminal_display'])
        for key in ('direct_eof', 'recorded_refresh'):
            self.assertEqual(gold[key]['status'], 'not_observed')
            self.assertIsNotNone(gold[key]['label'])
        self.assertEqual(second['gold']['direct_eof']['status'], 'matched')
        team = result['result_checks']['team_gold']['blue']
        self.assertEqual(team['recorded_sum']['status'], 'matched')
        self.assertFalse(result['accepted_for_index'])

    def test_unreadable_gold_must_be_explicit_null(self):
        row = self.payload['players'][0]
        row.pop('gold_display')
        self.save()
        with self.assertRaisesRegex(ValueError, 'gold_display'):
            self.compare()
        for invalid in ('', ' ', 'unknown', False, 0, [], {}):
            row['gold_display'] = invalid
            self.save()
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, 'gold_display'):
                self.compare()

    def test_receipt_counts_only_visible_gold_and_detects_other_mismatches(self):
        evidence = self.root / 'receipt.json'
        evidence.write_text(json.dumps(self.make_receipt()))
        self.payload['players'][0]['gold_display'] = None
        for visible, expected, matched, compared in (
                ('1.2k', 0, 2, 2), ('1.3k', 1, 1, 2), (None, 0, 1, 1)):
            with self.subTest(visible=visible):
                self.payload['players'][1]['gold_display'] = visible
                self.save()
                completed = self.cli('--display-evidence', evidence)
                self.assertEqual(completed.returncode, expected, completed.stderr)
                report = json.loads(self.report.read_bytes())
                hidden = report['players'][0]['gold']
                self.assertIsNone(hidden['display'])
                self.assertEqual(hidden['terminal_display']['status'], 'not_observed')
                check = report['result_checks']['terminal_display']
                self.assertEqual(check['status'], 'mismatch' if expected else 'matched')
                self.assertEqual((check['matched_fields'], check['compared_fields']),
                                 (matched, compared))
                self.assertEqual(check['not_observed_fields'], 3 - compared)

    def test_hidden_gold_does_not_relax_receipt_actor_coverage(self):
        self.payload['players'][0]['gold_display'] = None
        self.save()
        data = self.make_receipt()
        data['cases'][0]['gold'].pop()
        evidence = self.root / 'receipt.json'
        evidence.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, 'actor set'):
            self.compare(display_evidence_file=evidence)

    def test_receipt_uses_same_screen_and_keeps_counter_scope_separate(self):
        data = self.make_receipt()
        evidence = self.root / 'receipt.json'
        evidence.write_text(json.dumps(data))
        completed = self.cli('--display-evidence', evidence)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        result = json.loads(self.report.read_bytes())
        checks = result['result_checks']
        terminal = checks['terminal_display']
        self.assertEqual(terminal['status'], 'matched')
        self.assertEqual((terminal['matched_fields'], terminal['compared_fields']), (3, 3))
        self.assertEqual(terminal['duration']['formatter_seconds'], 110.875)
        self.assertEqual(terminal['duration']['label'], '1:50')
        self.assertEqual(result['players'][0]['gold']['terminal_display']['label'], '10.8k')
        self.assertEqual(result['players'][0]['gold']['direct_eof']['status'], 'mismatch')
        self.assertEqual(terminal['screenshot_sha256'], result['screenshot_sha256'])
        self.assertEqual(result['compared_fields'], 8)
        self.assertFalse(result['accepted_for_index'])
        self.assertFalse(checks['server_final_result_certified'])
        self.payload['players'][0]['gold_display'] = '10.9k'
        self.payload['duration_display'] = '1:51'
        self.save()
        completed = self.cli('--display-evidence', evidence)
        self.assertEqual(completed.returncode, 1, completed.stderr)
        result = json.loads(self.report.read_bytes())
        terminal = result['result_checks']['terminal_display']
        self.assertEqual(terminal['status'], 'mismatch')
        self.assertEqual(terminal['matched_fields'], 1)
        self.assertEqual(terminal['duration']['status'], 'mismatch')
        self.assertEqual(result['players'][0]['gold']['terminal_display']['status'], 'mismatch')
        self.assertEqual(result['observed_duration']['display'], '1:51')
        self.assertEqual(result['comparison_status'], 'matched')

    def test_another_screen_from_the_same_replay_cannot_be_attached(self):
        data = self.make_receipt()
        data['cases'][0]['screenshot_sha256'] = 'c' * 64
        evidence = self.root / 'receipt.json'
        evidence.write_text(json.dumps(data))
        self.report.write_bytes(b'previous')
        with self.assertRaisesRegex(ValueError, 'screenshot'):
            self.compare(display_evidence_file=evidence)
        completed = self.cli('--display-evidence', evidence)
        self.assertEqual(completed.returncode, 2)
        self.assertIn('screenshot', completed.stderr)
        self.assertEqual(self.report.read_bytes(), b'previous')

    def test_replay_estimates_are_independent_of_the_screen_and_receipt(self):
        from tests.test_native_gold import resource
        first = roster(7, b'Same') + state_snapshot(
            actor=7, counters=(5, 2, 3, 4), gold=(0, 980))
        third = roster(8, b'Extra') + state_snapshot(
            actor=8, counters=(0, 0, 0, 0), gold=(0, 1040))
        self.payload['players'][0]['gold_display'] = '1.0k'
        self.payload['players'].append(dict(entity_id_be=8, screen_side='blue',
            kills=0, deaths=0, assists=0, cs=0, gold_display='1.0k'))
        self.payload['team_gold_display'] = {'blue': '2.1k', 'orange': '1.2k'}
        self.bind(anchor() + first + self.second + third
                  + resource(1, 35) + resource(1.5, 75) + request())
        result = self.compare()
        gold = result['players'][0]['gold']
        self.assertEqual(gold['direct_eof']['status'], 'mismatch')
        self.assertEqual(gold['recorded_refresh'], {'label': '1.0k', 'status': 'matched'})
        self.assertIsNone(gold['terminal_display'])
        team = result['result_checks']['team_gold']['blue']
        self.assertEqual(team['recorded_sum'], {'label': '2.1k', 'status': 'matched'})
        self.assertIsNone(team['exact_value'])
        self.payload['players'][0]['gold_display'] = '2.3k'
        self.payload['team_gold_display']['blue'] = '2.0k'
        self.save()
        changed = self.compare()
        self.assertEqual(changed['players'][0]['gold']['recorded_refresh'],
                         {'label': '1.0k', 'status': 'mismatch'})
        self.assertEqual(changed['result_checks']['team_gold']['blue']['recorded_sum'],
                         {'label': '2.1k', 'status': 'mismatch'})
        self.assertEqual(self.cli().returncode, 0)

    def test_diagnostic_report_cannot_overwrite_an_input_after_comparison(self):
        import contextlib
        import io
        from unittest.mock import patch
        from vg.analysis import final_screen_comparison as command

        original = command._compare
        before = self.observation.read_bytes()

        def redirect_output(*args, **kwargs):
            report = original(*args, **kwargs)
            self.assertIn('display_diagnostics', report['result_checks'])
            self.assertIn('deferred_gold', report['result_checks'])
            self.report.hardlink_to(self.observation)
            return report

        with patch.object(command, '_compare', side_effect=redirect_output) as run, \
                contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
            command.main([str(self.replay), '--observation', str(self.observation),
                          '--screenshot', str(self.image), '--output', str(self.report),
                          '--explain-display', '--defer-gold-side', 'blue'])
        run.assert_called_once()
        self.assertEqual(error.exception.code, 2)
        self.assertEqual(self.observation.read_bytes(), before)

    def test_diagnostics_do_not_imply_a_side_or_accept_a_text_boolean(self):
        with self.assertRaisesRegex(ValueError, 'explain_display'):
            self.compare(explain_display='false')
        plain = self.compare(explain_display=True)
        self.assertNotIn('deferred_gold', plain['result_checks'])
        extra = self.compare(explain_display=True, defer_gold_side='orange')
        extra['result_checks'].pop('deferred_gold')
        self.assertEqual(plain, extra)

    def test_explain_display_reports_a_conflicting_checkpoint_without_overwriting_a_credit(self):
        from tests.test_native_gold import resource, snapshot
        start = roster(7, b'Same') + state_snapshot(
            actor=7, counters=(5, 2, 3, 4), gold=(0, 980))
        self.payload['players'][0]['gold_display'] = '1.0k'
        self.payload['team_gold_display'] = {'blue': '1.1k', 'orange': None}
        self.bind(anchor() + start + self.second + resource(1, 10) + resource(1, 25)
                  + snapshot(1, worth=1015) + resource(1.5, 60) + snapshot(1.5, worth=1100)
                  + snapshot(2, worth=float('nan')) + request())
        baseline = self.compare()
        self.assertNotIn('display_diagnostics', baseline['result_checks'])
        run = self.cli('--explain-display')
        self.assertEqual(run.returncode, 0, run.stderr)
        report = json.loads(self.report.read_bytes())
        data = report['result_checks'].pop('display_diagnostics')
        self.assertEqual(report, json.loads(json.dumps(baseline)))
        self.assertEqual(data['team_eof_net_worth'], {'blue': 1075, 'orange': 1200})
        self.assertIsNone(report['result_checks']['team_gold']['orange']['exact_value'])
        row = data['gold'][0]
        self.assertEqual(row['player_index'], 0)
        self.assertEqual(row['eof_net_worth'], 1075)
        self.assertEqual(row['refresh_input'], {'record_time': 1, 'net_worth': 1015})
        self.assertIsNone(row['formatter_input'])
        self.assertEqual(row['checkpoints'], {'status': 'conflict', 'compared': 2,
                         'mismatched': 1, 'unusable': 1, 'first_mismatch_record_time': 1.5})
        self.assertEqual(data['gold'][1]['checkpoints']['status'], 'not_observed')
        self.assertIsNone(data['clock']['formatter_minus_eof'])

    def test_explanations_withhold_unsupported_aggregates_and_partial_actor_data(self):
        from tests.test_native_gold import resource, snapshot
        self.bind(self.data + snapshot(1, entity=65543, worth=1200)
                  + resource(1.5, float('nan')) + request())
        data = self.compare(explain_display=True)['result_checks']['display_diagnostics']
        self.assertEqual(data['team_eof_net_worth'], {'blue': None, 'orange': 1200})
        self.assertEqual(data['gold'][1]['checkpoints']['status'], 'consistent')
        for key in ('checkpoints', 'refresh_input', 'eof_net_worth'):
            self.assertIsNone(data['gold'][0][key])
        self.bind(self.data + snapshot(1, worth=-5))
        data = self.compare(explain_display=True)['result_checks']['display_diagnostics']
        self.assertEqual(data['team_eof_net_worth'], {'blue': None, 'orange': None})
        self.assertIsNone(data['gold'][0]['refresh_input'])
        self.assertEqual(data['gold'][0]['checkpoints']['status'], 'incomplete')

    def test_clock_explanation_distinguishes_a_fractional_crossing_from_a_whole_second(self):
        evidence = self.make_receipt()
        evidence['cases'][0]['clock'].update(
            terminal_clock=float_value(101.96875), time_format_input=float_value(101.96875),
            screenshot_duration_display='1:41')
        path = self.root / 'display.json'
        path.write_text(json.dumps(evidence))
        self.payload['duration_display'] = '1:41'
        self.save()
        report = self.compare(explain_display=True, display_evidence_file=path, playback_speed=.875)
        data = report['result_checks']['display_diagnostics']
        expected = next(row for row in evidence['cases'][0]['gold'] if row['actor_id'] == 7)
        self.assertEqual(data['gold'][0]['formatter_input'], expected['format_input']['value'])
        self.assertNotEqual(data['gold'][0]['formatter_input'], data['gold'][0]['refresh_input']['net_worth'])
        clock = data['clock']
        self.assertTrue(clock['mapping_valid'])
        self.assertEqual(clock['last_anchor_game_seconds'], 100)
        self.assertEqual(clock['record_interval_seconds'], 2)
        self.assertEqual(clock['formatter_minus_eof'], {
            'seconds': -.03125, 'whole_seconds': -1, 'subsecond_boundary_crossed': True})
        self.assertEqual(clock['formatter_minus_playback'], {
            'seconds': .21875, 'whole_seconds': 0, 'subsecond_boundary_crossed': False})
        self.assertIsNone(report['observed_duration']['native_seconds'])
        self.assertEqual(report['result_checks']['duration_projection']['status'], 'mismatch')
        self.assertFalse(report['result_checks']['server_final_result_certified'])

    def test_unmapped_clock_exposes_anchor_and_span_without_a_repaired_duration(self):
        self.bind(self.data, anchor(1, 200) + request())
        evidence = self.make_receipt()
        evidence['cases'][0]['clock']['last_anchor'] = float_value(200)
        path = self.root / 'display.json'
        path.write_text(json.dumps(evidence))
        self.payload['duration_display'] = None
        self.save()
        report = self.compare(explain_display=True, display_evidence_file=path, playback_speed=3)
        checks = report['result_checks']
        clock = checks['display_diagnostics']['clock']
        self.assertFalse(clock['mapping_valid'])
        self.assertEqual(clock['last_anchor_game_seconds'], 200)
        self.assertEqual(clock['record_interval_seconds'], 1)
        self.assertIsNone(clock['formatter_minus_eof'])
        self.assertIsNone(clock['formatter_minus_playback'])
        self.assertIsNone(checks['playback_projection']['estimate'])
        self.assertIsNone(report['observed_duration']['display'])

    def test_deferred_gold_is_opt_in_for_one_screen_side_and_never_replaces_eof(self):
        from tests.test_native_gold import resource
        start = roster(7, b'Same') + state_snapshot(
            actor=7, counters=(5, 2, 3, 4), gold=(0, 980))
        inactive = packet(.25, 0x0430, struct.pack('>I10x', 7))
        self.payload['players'][0]['gold_display'] = '1.1k'
        self.payload['winner_screen_side'] = None
        self.bind(anchor() + start + self.second + inactive + resource(1, 35)
                  + resource(1.5, 65) + request())
        baseline = self.compare()
        self.assertEqual(baseline['players'][0]['gold']['recorded_refresh']['label'], '1.0k')
        self.assertNotIn('deferred_gold', baseline['result_checks'])
        run = self.cli('--defer-gold-side', 'blue')
        self.assertEqual(run.returncode, 0, run.stderr)
        report = json.loads(self.report.read_bytes())
        check = report['result_checks'].pop('deferred_gold')
        self.assertEqual(report, json.loads(json.dumps(baseline)))
        self.assertEqual(check['screen_side'], 'blue')
        self.assertEqual(check['scope'], 'conditional_estimate')
        self.assertEqual(len(check['rows']), 1)
        row = check['rows'][0]
        self.assertEqual((row['player_index'], row['label'], row['status']), (0, '1.1k', 'matched'))
        self.assertTrue(row['open_at_eof'])
        self.assertEqual(row['intervals'], 1)
        self.assertIsNone(report['observed_winner']['recorded_team'])
        self.assertFalse(report['accepted_for_index'])
        self.assertFalse(report['result_checks']['server_final_result_certified'])
        self.payload['players'][0]['gold_display'] = '1.0k'
        self.save()
        changed = self.compare(defer_gold_side='blue')['result_checks']['deferred_gold']['rows'][0]
        self.assertEqual(changed['label'], '1.1k')
        self.assertEqual(changed['status'], 'mismatch')
        self.assertEqual(self.cli('--defer-gold-side', 'blue').returncode, 0)

    def test_deferred_side_is_bound_to_verified_screen_mapping_and_player_order(self):
        self.payload['players'].reverse()
        self.payload['screen_side_to_team'] = {'blue': 'right', 'orange': 'left'}
        self.payload['players'][0].update(screen_side='blue', gold_display=None)
        self.payload['players'][1]['screen_side'] = 'orange'
        self.save()
        row = self.compare(defer_gold_side='blue')['result_checks']['deferred_gold']['rows'][0]
        self.assertEqual((row['player_index'], row['label'], row['status']), (0, '1.2k', 'not_observed'))
        self.assertEqual(row['intervals'], 0)
        self.assertFalse(row['open_at_eof'])
        for unsupported in ('left', 'right', 'auto', '', True, []):
            with self.subTest(side=unsupported), self.assertRaises(ValueError):
                self.compare(defer_gold_side=unsupported)

    def test_a_single_framed_team_cannot_establish_the_deferred_side(self):
        self.payload['players'] = self.payload['players'][:1]
        self.bind(anchor() + self.first + request())
        report = self.compare(defer_gold_side='blue')
        row = report['result_checks']['deferred_gold']['rows'][0]
        self.assertEqual(row['status'], 'unavailable')
        self.assertIsNone(row['label'])

    def test_malformed_transition_withholds_the_scenario_without_changing_counters(self):
        self.bind(self.data + packet(1, 0x0432, struct.pack('>I', 7)) + request())
        report = self.compare(defer_gold_side='blue')
        row = report['result_checks'].pop('deferred_gold')['rows'][0]
        self.assertEqual(row['issue'], 'unsupported_action_layout')
        self.assertIsNone(row['label'])
        self.assertEqual(report, self.compare())

    def test_deferred_scenario_requires_supported_end_and_resource_for_each_label(self):
        from tests.test_native_gold import resource
        for tail in (b'', request() + request(), request(reason=8),
                     request() + packet(2, 0x03f1, bytes(7)),
                     resource(1, float('nan')) + request()):
            self.bind(self.data + tail)
            check = self.compare(defer_gold_side='blue')['result_checks']['deferred_gold']
            row = check['rows'][0]
            self.assertIsNone(row['label'])
            self.assertEqual(row['status'], 'unavailable')
            self.assertTrue(row['issue'])
            self.assertIsNone(row['open_at_eof'])
            self.assertIsNone(row['intervals'])

    def test_receipt_cannot_be_overwritten_or_replace_unavailable_gold(self):
        evidence = self.root / 'receipt.json'
        self.bind(anchor() + self.first + roster(65543, b'Same', team=2)
                  + state_snapshot(actor=65543, counters=(2, 5, 1, 11), gold=(0, -1)) + request())
        evidence.write_text(json.dumps(self.make_receipt()))
        before = evidence.read_bytes()
        report = self.compare()
        self.assertEqual(report['comparison_status'], 'matched')
        self.assertEqual(report['players'][1]['gold']['direct_eof']['status'], 'unavailable')
        self.assertEqual(report['players'][1]['gold']['recorded_refresh']['status'], 'unavailable')
        self.assertIsNone(report['result_checks']['team_gold']['orange']['recorded_sum']['label'])
        with self.assertRaisesRegex(ValueError, 'gold'):
            self.compare(display_evidence_file=evidence)
        completed = self.cli('--display-evidence', evidence, '-o', evidence)
        self.assertEqual(completed.returncode, 2)
        self.assertIn('aliases', completed.stderr)
        self.assertEqual(evidence.read_bytes(), before)


if __name__ == '__main__':
    unittest.main()
