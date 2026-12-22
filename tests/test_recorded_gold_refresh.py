"""Synthetic recorded gold changes and visible label estimates."""

import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

from tests.test_final_screen_evidence import request
from tests.test_native_gold import resource
from tests.test_native_inventory import anchor
from tests.test_native_roster import roster
from tests.test_player_state_service import recording, state_snapshot
from vg.core.native_gold import read_native_gold
from vg.decoder_v2.player_state import decode_player_state


class RecordedGoldRefreshTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.replay = Path(directory.name) / 'match.0.vgr'
        self.start = recording(gold=(0, 980))

    def row(self, data, **kwargs):
        self.replay.write_bytes(data)
        return decode_player_state(self.replay, **kwargs).display_values['gold'][0]

    def label(self, data, **kwargs):
        return self.row(data, **kwargs)['recorded_refresh_candidate']['label']

    def test_real_cli_keeps_the_estimate_separate(self):
        data = self.start + resource(1, 35) + resource(1.5, 75) + request()
        self.replay.write_bytes(data)
        process = subprocess.run(
            [sys.executable, '-B', '-m', 'vg.decoder_v2.decode_match', str(self.replay)],
            cwd=Path(__file__).resolve().parents[1], capture_output=True, timeout=40, check=True)
        result = json.loads(process.stdout)
        row = result['display_values']['gold'][0]
        self.assertEqual(row['recorded_refresh_candidate']['label'], '1.0k')
        self.assertEqual(row['recorded_refresh_candidate']['status'], 'estimated')
        self.assertEqual(row['direct_raw_candidate']['label'], '1.1k')
        self.assertEqual(result['players'][0]['net_worth'], 1090)
        self.assertEqual(result['players'][0]['gold_balance'], 110)
        self.assertIsNone(row['observed'])
        self.assertIsNone(row['reconstructed'])
        self.assertFalse(row['accepted_for_definitive_analysis'])
        self.assertFalse(result['definitive_analysis']['eligible'])
        self.assertFalse(result['display_values']['server_final_result_certified'])

    def test_only_committed_worth_changes_are_reported(self):
        events = []
        data = (self.start + resource(1, 35) + resource(1, -10)
                + resource(1.5, 400, mode=1) + resource(1.75, 5, index=7))
        result = read_native_gold([(0, data)], [7], on_net_worth=lambda *args: events.append(args))
        self.assertEqual(events, [(7, 0., 980.), (7, 1., 1015.), (7, 1.75, 1020.)])
        self.assertEqual(result, read_native_gold([(0, data)], [7]))

    def test_consumer_error_is_not_reported_as_bad_recording(self):
        def fail(*args):
            raise ValueError('consumer failed')

        with self.assertRaisesRegex(ValueError, 'consumer failed'):
            read_native_gold([(0, self.start)], [7], on_net_worth=fail)

    def test_equal_times_coalesce_even_across_sections(self):
        (self.replay.parent / 'match.1.vgr').write_bytes(
            anchor(1, 101) + resource(1, 75) + request())
        self.assertEqual(self.label(self.start + resource(1, 35)), '1.1k')

    def test_distinct_adjacent_float32_times_stay_separate(self):
        next_time, = struct.unpack('>f', bytes.fromhex('3f800001'))
        diff = self.start + resource(1, 35) + resource(next_time, 75) + request()
        same = self.start + resource(1, 35) + resource(1, 75) + request()
        self.assertEqual(self.label(diff), '1.0k')
        self.assertEqual(self.label(same), '1.1k')

    def test_a_large_credit_can_round_up(self):
        self.assertEqual(self.label(self.start + resource(1, 295) + request()), '1.3k')

    def test_set_and_debit_of_spendable_balance_do_not_create_credit(self):
        data = self.start + resource(1, 800, mode=1) + resource(1.5, -500) + request()
        row = self.row(data)
        self.assertEqual(row['raw']['value'], 980)
        self.assertEqual(row['recorded_refresh_candidate']['label'], '1.0k')

    def test_direct_changes_use_the_highest_completed_bucket(self):
        data = (self.start + resource(0.5, 1270, index=7, mode=1)
                + resource(1, 1150, index=7, mode=1) + resource(1.5, 60) + request())
        self.assertEqual(self.label(data), '1.3k')

    def test_same_time_transient_high_is_not_a_refresh(self):
        data = (self.start + resource(1, 1270, index=7, mode=1)
                + resource(1, 1030, index=7, mode=1) + request())
        self.assertEqual(self.label(data), '1.0k')

    def test_zero_repeated_snapshot_and_unknown_clock(self):
        (self.replay.parent / 'match.1.vgr').write_bytes(
            anchor(1, 200) + state_snapshot(time=1, gold=(999, 999)) + request())
        self.assertEqual(self.label(recording(gold=(0, 0))), '0.0k')
        state = decode_player_state(self.replay)
        self.assertIsNone(state.display_values['time']['raw']['seconds'])

    def test_require_one_queued_end_and_an_untimed_query(self):
        for tail in (b'', request(reason=5), request(reason=8), request() + request()):
            with self.subTest(length=len(tail)):
                self.assertIsNone(self.row(self.start + tail)['recorded_refresh_candidate'])
        for kwargs in ({'at_record_time': 2}, {'at_game_time': 102}):
            row = self.row(self.start + request(), **kwargs)
            self.assertIsNone(row['recorded_refresh_candidate'])
            self.assertIsNotNone(row['direct_raw_candidate'])

    def test_independent_actors_partial_support_and_selection(self):
        data = (self.start + roster(65543, b'Same', team=2)
                + state_snapshot(actor=65543, gold=(0, 2050)) + resource(1, 35)
                + resource(1, 60, entity=65543) + resource(1.5, 75))
        self.replay.write_bytes(data + request())
        state = decode_player_state(self.replay)
        self.assertEqual([r['recorded_refresh_candidate']['label']
                          for r in state.display_values['gold']], ['1.0k', '2.1k'])
        self.assertEqual(self.label(data + request(), player_ids=[65543]), '2.1k')
        self.replay.write_bytes(data + resource(1.75, float('nan'), entity=65543) + request())
        good, bad = decode_player_state(self.replay).display_values['gold']
        self.assertEqual(good['recorded_refresh_candidate']['label'], '1.0k')
        self.assertIsNone(bad['recorded_refresh_candidate'])


if __name__ == '__main__':
    unittest.main()
