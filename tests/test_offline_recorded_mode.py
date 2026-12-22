"""Use native mode bytes, never substring matches in unrelated payloads."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from tests.test_native_inventory import anchor, packet
from tests.test_player_state_actor_evidence import create_recording
from vg.core.vgr_parser import VGRParser
from vg.decoder_v2.batch_decode import decode_replay_batch
from vg.decoder_v2.decode_match import decode_match
from vg.decoder_v2.truth_capture_pack import _capture_track
from vg.decoder_v2.truth_labeling_queue import _score_stub


class RecordedModeTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.path = self.root / 'mode.0.vgr'

    def test_framed_mode_wins_over_earlier_unrelated_tokens(self):
        for size, misleading in ((5, b'Ranked'), (3, b'GameMode_5v5_Ranked'), (5, b'GameMode_HF_Ranked')):
            with self.subTest(size=size, misleading=misleading):
                self.path.write_bytes(packet(0, 0x7777, b'\0' + misleading + b'\0') + create_recording(size)[0])
                mode = 'GameMode_5v5_Ranked' if size == 5 else 'GameMode_HF_Ranked'
                parsed = VGRParser(str(self.path), auto_truth=False).parse()['match_info']
                self.assertEqual((parsed['mode'], parsed['team_size']), (mode, size))
                result = decode_match(str(self.path))
                self.assertEqual((result.game_mode, result.team_size), (mode, size))

    def test_full_mode_is_not_limited_to_player_name_length(self):
        for mode, size in (('GameMode_5v5_PrivateDraft', 5), ('GameMode_HF_PrivateDraft', 3),
                           ('GameMode_5v5_Practice', 5)):
            with self.subTest(mode=mode):
                self.path.write_bytes(anchor(mode=f'*{mode}*'.encode()))
                parsed = VGRParser(str(self.path), auto_truth=False).parse()
                self.assertEqual(parsed['game_mode'], mode)
                self.assertEqual(parsed['match_info']['mode'], mode)
                report = decode_replay_batch(str(self.root))
                entry = report['matches'][0]
                self.assertEqual((entry['game_mode'], entry['team_size']), (mode, size))
                self.assertFalse(entry['definitive_analysis']['eligible'])

    def test_missing_malformed_or_conflicting_modes_do_not_default_to_three(self):
        text_only = packet(0, 0x7777, b'\0GameMode_HF_Ranked\0')
        for data in (text_only, text_only + anchor(mode=b''), anchor(mode=b'*GameMode_\xff*'),
                     anchor() + anchor(), packet(0, 0x046f, b'*GameMode_5v5_Ranked*')):
            with self.subTest(length=len(data)):
                self.path.write_bytes(data)
                result = decode_match(str(self.path))
                self.assertEqual((result.game_mode, result.team_size, result.map_name),
                                 ('Unknown', None, 'Unknown'))
        self.path.write_bytes(anchor())
        (self.root / 'mode.1.vgr').write_bytes(anchor(1, 101, b'*GameMode_HF_Ranked*'))
        result = decode_match(str(self.path))
        self.assertEqual((result.game_mode, result.team_size, result.map_name), ('Unknown', None, 'Unknown'))
        stub = {'match_info': {'team_size': result.team_size, 'game_mode': result.game_mode,
                              'completeness_status': 'complete_confirmed'}}
        self.assertEqual(_capture_track(stub['match_info']), 'general_truth_capture')
        self.assertNotIn('3v3', _score_stub(stub)['tags'])

    def test_safe_cli_and_batch_retain_actual_first_anchor_and_withhold_the_result(self):
        mode = b'*GameMode_5v5_Ranked*'
        self.path.write_bytes(packet(0, 0x7777, b'\0Ranked\0') + anchor(mode=mode))
        (self.root / 'mode.1.vgr').write_bytes(anchor(1, 101, mode))
        for command, args in (('decode_match', [self.path, '--format', 'safe-json']),
                              ('batch_decode', [self.root]), ('index_export', [self.root])):
            result = subprocess.run([sys.executable, '-B', '-m', f'vg.decoder_v2.{command}', *map(str, args)],
                                    capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            report = json.loads(result.stdout)
            match = report if command == 'decode_match' else report['matches'][0]
            self.assertEqual((match['game_mode'], match['team_size']), ('GameMode_5v5_Ranked', 5))
            for field in ('winner', 'gold', 'duration_seconds'):
                self.assertFalse(match['withheld_fields'][field]['accepted_for_index'])

    def test_nominal_map_and_team_size_require_a_recognized_mode_family(self):
        for mode, size, map_name in (
            ('GameMode_Blitz', 3, 'Halcyon Fold'), ('GameMode_ARAL', 3, 'Halcyon Fold'),
            ('GameMode_Aral_Casual', 3, 'Halcyon Fold'),
            ('GameMode_DevOnly_DesignTestingGrounds_5v5', None, 'Unknown'),
            ('GameMode_Experiment_HalcyonFold5v5', None, 'Unknown'),
        ):
            with self.subTest(mode=mode):
                self.path.write_bytes(anchor(mode=f'*{mode}*'.encode()))
                output = decode_match(str(self.path))
                self.assertEqual((output.game_mode, output.team_size, output.map_name),
                                 (mode, size, map_name))
