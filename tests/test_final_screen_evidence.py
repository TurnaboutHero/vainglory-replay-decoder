"""Generated fixtures test joins and validation, without real replay or screen data."""

import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

from tests.test_native_inventory import anchor, packet
from tests.test_native_roster import roster
from tests.test_player_state_service import state_snapshot
from vg.analysis.final_screen_comparison import compare_final_screen
from vg.core.stat_evidence import frame_scope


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
