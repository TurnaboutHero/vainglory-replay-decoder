"""Capture joins must use the complete framed roster, never display-name uniqueness."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from tests.test_native_inventory import anchor, packet
from tests.test_native_roster import roster
from tests.test_player_state_service import state_snapshot
from vg.decoder_v2.decode_match import decode_match
from vg.decoder_v2.kda import decode_kda_from_replay
from vg.decoder_v2.player_state import decode_player_state


def entry(actor, name, kills, *, team=1, at=0, definition=243, extended=False):
    block = roster(actor, name.encode('utf8'), team=team, time=at, extra=6 if extended else 0)
    spawn = state_snapshot(time=at, actor=actor, counters=(kills, 2, 3, 4), definition=definition)
    if extended:
        spawn = packet(at, 0x03f3, spawn[10:] + bytes(4))
    return block + spawn


class ExportRosterTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.start = self.directory / 'sample.0.vgr'

    def test_repeated_names_full_width_actors_and_utf8_survive_both_capture_apis(self):
        for first, second, left, right in (
            (7, 8, 'Same', 'Same'), (65543, 7, 'Same', 'Same'),
            (65543, 7, 'First', 'Second'), (65543, 65544, 'First', 'Second'),
            (7, 8, '테스트', 'Other'), (0xabcdef01, 0xfffffffe, '가', '나'),
        ):
            for extended in (False, True):
                with self.subTest(first=first, second=second, extended=extended):
                    self.start.write_bytes(anchor() + entry(first, left, 1, extended=extended)
                        + entry(second, right, 9, team=2, extended=extended))
                    path = str(self.start)
                    expected = {first: (left, 1), second: (right, 9)}
                    state = decode_player_state(path, at_game_time=100)
                    self.assertEqual({p.native_actor_id: (p.name, p.kills) for p in state.players}, expected)
                    direct = decode_kda_from_replay(path, at_game_time=100)
                    self.assertTrue(direct.accepted, direct.reason)
                    safe = decode_match(path, at_game_time=100)
                    for result in (direct, safe):
                        self.assertEqual(len(result.players), 2)
                        self.assertEqual({p.entity_id_be: (p.player_name if result is direct else p.name, p.kills)
                                          for p in result.players}, expected)
                        self.assertEqual({p.replay_scope for p in result.players}, {state.replay_scope})
                    self.assertFalse(safe.accepted_fields['kills'].accepted_for_index)
                    for p in safe.players:
                        expected_le = int.from_bytes(p.entity_id_be.to_bytes(2, 'big'), 'little') \
                            if p.entity_id_be <= 65535 else None
                        self.assertEqual(p.entity_id, expected_le)
                    if max(expected) > 65535:
                        self.assertFalse(safe.withheld_fields['entity_id'].accepted_for_index)
                    final = decode_match(path)
                    self.assertEqual({p.entity_id_be for p in final.players}, set(expected))
                    self.assertTrue(all(p.kills is None for p in final.players))

    def test_conflicting_team_history_withholds_only_the_grouping_at_that_boundary(self):
        # A later valid byte cannot erase an earlier contradictory assignment.
        for first in (2, 0, 0x11):
            with self.subTest(first=first):
                self.start.write_bytes(anchor() + entry(7, 'Same', 3, team=first)
                    + entry(8, 'Same', 5, team=2) + roster(7, b'Same', team=1, time=4))
                path = str(self.start)
                early = decode_match(path, at_game_time=100)
                if first == 2:
                    self.assertEqual(early.players[0].team, 'right')
                    self.assertIn('team_grouping', early.accepted_fields)
                for late in (decode_match(path, at_game_time=104), decode_match(path)):
                    self.assertEqual([p.team for p in late.players], ['unknown', 'right'])
                    self.assertNotIn('team_grouping', late.accepted_fields)
                    self.assertFalse(late.withheld_fields['team_grouping'].accepted_for_index)
                    self.assertIn('entity_id', late.accepted_fields)
                capture = decode_kda_from_replay(path, at_game_time=104)
                self.assertTrue(capture.accepted)
                self.assertEqual([(p.team, p.kills) for p in capture.players],
                                 [('unknown', 3), ('right', 5)])

    def test_repeated_consistent_team_bytes_support_safe_grouping(self):
        self.start.write_bytes(anchor() + entry(7, 'Earlier', 3)
            + roster(7, b'Later', team=1, time=4))
        match = decode_match(str(self.start))
        self.assertEqual(match.players[0].team, 'left')
        self.assertTrue(match.accepted_fields['team_grouping'].accepted_for_index)

    def test_captures_never_include_future_names_or_future_actors(self):
        self.start.write_bytes(anchor() + entry(7, 'Earlier', 3)
            + roster(7, b'Later', time=4) + entry(8, 'Joining', 5, team=2, at=4))
        early = decode_match(str(self.start), at_game_time=100)
        late = decode_match(str(self.start), at_game_time=104)
        self.assertEqual([(p.name, p.kills) for p in early.players], [('Earlier', 3)])
        self.assertEqual({p.name: p.kills for p in late.players}, {'Later': 3, 'Joining': 5})
        self.start.write_bytes(anchor() + entry(7, 'Joining', 3, at=4))
        early = decode_match(str(self.start), at_game_time=100)
        self.assertEqual(early.players, ())
        self.assertIn('kills', early.withheld_fields)

    def test_framed_actor_with_colliding_substitute_spawn_never_accepts_low_bits(self):
        self.start.write_bytes(anchor() + roster(65543, b'High')
            + state_snapshot(actor=7, counters=(99, 0, 0, 0)))
        result = decode_match(str(self.start), at_game_time=100)
        self.assertFalse(decode_kda_from_replay(str(self.start), at_game_time=100).accepted)
        self.assertEqual([p.entity_id_be for p in result.players], [65543])
        self.assertTrue(all(p.kills is None and p.identity_status == 'invalid' for p in result.players))
        self.assertIn('kills', result.withheld_fields)
        self.assertIn('entity_id', result.withheld_fields)

    def test_incomplete_framed_metadata_never_falls_back_to_string_or_position(self):
        for invalid_row in (roster(0xffffffff, b'Reserved'), roster(0, b'Zero'),
                            packet(0, 0x03ee, b'bad'), entry(8, 'Conflict', 7, definition=242)):
            with self.subTest(size=len(invalid_row)):
                self.start.write_bytes(anchor() + entry(7, 'First', 3) + invalid_row)
                result = decode_match(str(self.start), at_game_time=100)
                self.assertIn('kills', result.withheld_fields)
                self.assertNotIn('entity_id', result.accepted_fields)
                self.assertFalse(decode_kda_from_replay(str(self.start), at_game_time=100).accepted)
        self.start.write_bytes(anchor() + entry(7, 'First', 3, team=0x1d))
        result = decode_match(str(self.start), at_game_time=100)
        self.assertEqual(result.players[0].team, 'unknown')
        self.assertNotIn('team_grouping', result.accepted_fields)

    def test_cli_safe_batch_and_index_retain_two_distinct_actors_without_final_claims(self):
        self.start.write_bytes(anchor() + entry(7, 'Same', 5) + entry(65543, 'Same', 9, team=2))
        for module, args in [('decode_match', [self.start, '--format', 'safe-json', '--at-game-time', '100']),
                             ('batch_decode', [self.directory]), ('index_export', [self.directory])]:
            with self.subTest(module=module):
                proc = subprocess.run([sys.executable, '-B', '-m', 'vg.decoder_v2.' + module, *map(str, args)],
                                      timeout=45, text=True, capture_output=True)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                data = json.loads(proc.stdout)
                match = data if module == 'decode_match' else data['matches'][0]
                self.assertEqual({p['entity_id_be'] for p in match['players']}, {7, 65543})
                self.assertFalse(match['definitive_analysis']['eligible'])
                for field in ('winner', 'duration_seconds', 'gold'):
                    self.assertFalse(match['withheld_fields'][field]['accepted_for_index'])

    def test_invalid_time_keeps_redacted_diagnostics_and_specific_cause(self):
        self.start.write_bytes(anchor() + entry(65543, 'NotObserved', 7, at=4))
        for seconds in (95, 9999):
            with self.subTest(seconds=seconds):
                safe = decode_match(str(self.start), at_game_time=seconds)
                direct = decode_kda_from_replay(str(self.start), at_game_time=seconds)
                self.assertIn('out_of_coverage', direct.reason)
                self.assertEqual(safe.withheld_fields['kills'].reason, direct.reason)
                self.assertNotIn('NotObserved', json.dumps(safe.to_dict()))
                self.assertTrue(safe.players)
                for player in safe.players:
                    self.assertIsNone(player.entity_id_be)
                    self.assertEqual(player.identity_status, 'invalid')
                    self.assertIsNone(player.kills)
