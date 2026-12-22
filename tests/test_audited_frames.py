"""The state service can share parsed records only for the exact input and cutoff."""

from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from tests.test_native_inventory import anchor, packet
from tests.test_native_stats import attribute
from tests.test_player_state_service import recording
from vg.core import native_query
from vg.core.native_gold import read_native_gold
from vg.core.native_inventory import read_native_inventory
from vg.core.native_query import AuditedFrames, GameTime, RecordTime, select_native_query
from vg.core.native_roster import read_native_roster
from vg.core.native_stats import read_native_stats
from vg.core.stat_evidence import end_match_requests, frame_scope
from vg.decoder_v2.player_state import decode_player_state


class AuditedFrameTests(unittest.TestCase):
    def setUp(self):
        end = packet(10, 0x03f1, struct.pack('>IBB', 2, 2, 0))
        self.frames = [(0, recording() + attribute(1)),
                       (1, anchor(5, 105) + attribute(6) + end)]

    def test_readers_agree_with_independent_queries_and_raw_requests_are_unfiltered(self):
        for cutoff in (None, GameTime(100), RecordTime(5), RecordTime(10), GameTime(500)):
            with self.subTest(cutoff=cutoff):
                shared = AuditedFrames(tuple(self.frames), cutoff)
                self.assertEqual(frame_scope(shared), frame_scope(self.frames))
                self.assertEqual(end_match_requests(shared), end_match_requests(self.frames))
                self.assertEqual(read_native_roster(self.frames, cutoff), read_native_roster(shared, cutoff))
                for reader in (read_native_gold, read_native_inventory, read_native_stats):
                    self.assertEqual(reader(self.frames, [7], cutoff), reader(shared, [7], cutoff))

    def test_cannot_reuse_cutoff_for_another_clock_or_eof(self):
        cutoff = GameTime(100)
        shared = AuditedFrames(tuple(self.frames), cutoff)
        self.assertIs(select_native_query(shared, cutoff), shared.query)
        self.assertEqual(read_native_stats(shared, [7], cutoff).players[0].kills, 1)
        self.assertEqual(read_native_stats(shared, [7], RecordTime(1)).players[0].kills, 2)
        self.assertEqual(read_native_stats(shared, [7]).players[0].kills, 3)
        self.assertFalse(select_native_query(shared, RecordTime(100)).valid)

    def test_source_change_cannot_mutate_audited_view(self):
        data = bytearray(self.frames[0][1])
        shared = AuditedFrames(((0, data),))
        data.clear()
        self.assertIsInstance(shared[0][1], bytes)
        self.assertEqual(shared[0], self.frames[0])
        self.assertEqual(read_native_stats(shared, [7]).players[0].kills, 2)
        self.assertFalse(select_native_query([(0, data)]).valid)

    def test_fresh_single_scan_each_decode_and_no_future_terminal_leak(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for n, data in self.frames:
                (root / f'match.{n}.vgr').write_bytes(data)
            with patch.object(native_query, '_scan_clock', wraps=native_query._scan_clock) as scan:
                early = decode_player_state(root, at_game_time=100)
                self.assertEqual(scan.call_count, 1)
                self.assertEqual(early.end_requests, ())
                late = decode_player_state(root)
                self.assertEqual(scan.call_count, 2)
                self.assertEqual(len(late.end_requests), 1)
                (root / 'match.1.vgr').write_bytes(anchor(5, 105) + b'bad')
                damaged = decode_player_state(root, at_game_time=100)
                self.assertEqual(scan.call_count, 3)
                self.assertEqual(damaged.support_status, 'malformed_records')
                self.assertNotEqual(early.replay_scope, damaged.replay_scope)
                self.assertEqual(damaged.players, ())

    def test_non_numeric_boolean_and_unrepresentable_cutoffs_are_rejected(self):
        for value in ('1', True, 10**400, float('nan'), float('inf')):
            for clock in (GameTime, RecordTime):
                with self.subTest(value=type(value), clock=clock):
                    result = select_native_query(self.frames, clock(value))
                    self.assertEqual(result.status, 'invalid_query')
                    self.assertIsNone(result.record_boundary)
                    self.assertIsNone(result.requested_game_time)
            for option in ('at_game_time', 'at_record_time'):
                with self.subTest(option=option), self.assertRaisesRegex(ValueError, 'finite'):
                    decode_player_state('unused.0.vgr', **{option: value})
