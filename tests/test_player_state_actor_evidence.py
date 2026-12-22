"""Test per-actor evidence without making recordings eligible for final results."""

from dataclasses import replace
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from tests.test_native_inventory import anchor, packet
from tests.test_native_roster import roster
from tests.test_native_stats import attribute, resource
from tests.test_player_state_service import state_snapshot
from vg.core.native_gold import read_native_gold
from vg.core.native_stats import read_native_stats
from vg.decoder_v2 import player_state
from vg.decoder_v2.batch_decode import decode_state_batch


def create_recording(size, *, extended=False):
    mode = b'*GameMode_HF_Ranked*' if size == 3 else b'*GameMode_5v5_Ranked*'
    data = anchor(0, 0, mode)
    ids = [70000 + i for i in range(2 * size)]
    for i, actor in enumerate(ids):
        data += roster(actor, b'Same', team=1 + i // size, extra=6 if extended else 0)
        payload = state_snapshot(actor=actor, counters=(i, 1, 0, 0), gold=(0, i * 50))[10:]
        data += packet(0, 0x03f3, payload + bytes(4 if extended else 0))
    return data, ids


class ActorEvidenceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.start = self.root / 'case.0.vgr'
        self.data, self.ids = create_recording(5)

    def decode(self, data, **kwargs):
        self.start.write_bytes(data)
        return player_state.decode_player_state(self.start, **kwargs)

    def test_isolated_bad_gold_and_stat_only_withhold_affected_actor_and_group(self):
        for size in (3, 5):
            for extended in (False, True):
                with self.subTest(size=size, extended=extended):
                    data, ids = create_recording(size, extended=extended)
                    data += resource(600, 25, 6, entity=ids[1]) + attribute(600, entity=ids[1])
                    data += resource(601, float('nan'), 6, entity=ids[0])
                    data += attribute(602, layer=1, entity=ids[-1])
                    earlier = self.decode(data, at_game_time=600)
                    self.assertEqual(earlier.support_status, 'supported', earlier.support_reason)
                    self.assertEqual(earlier.players[0].gold_balance, 0)
                    result = self.decode(data)
                    self.assertEqual(result.support_status, 'partial')
                    self.assertFalse(result.definitive_analysis['eligible'])
                    self.assertEqual(result.field_status['kda'].status, 'unsupported_state')
                    self.assertEqual(result.field_status['net_worth'].status, 'unsupported_state')
                    self.assertEqual(len(result.players), len(ids))
                    for i, player in enumerate(result.players):
                        self.assertEqual(player.native_actor_id, ids[i])
                        self.assertEqual(player.kills, None if i == len(ids) - 1 else i + (i == 1))
                        self.assertEqual(player.gold_balance, None if i == 0 else 25 if i == 1 else 0)
                        self.assertEqual(player.net_worth, None if i == 0 else 50*i + 25*(i == 1))
                        self.assertEqual(player.items, ())
                        for name in ('kda', 'gold_balance', 'net_worth'):
                            provenance = player.field_status[name].provenance
                            self.assertEqual(provenance.record_boundary, result.record_boundary)
                            self.assertEqual(provenance.replay_scope, result.replay_scope)
                    self.assertIsNone(result.display_values['gold'][0]['direct_raw_candidate'])
                    self.assertIsNotNone(result.display_values['gold'][1]['direct_raw_candidate'])
                    self.assertTrue(all(row['observed'] is None for row in result.display_values['gold']))
                    report = decode_state_batch(str(self.root))
                    self.assertEqual(report['support_summary'], {'partial': 1})
                    for name in ('kda', 'net_worth'):
                        self.assertEqual(report['player_field_summary'][name],
                                         {'supported': len(ids) - 1, 'unsupported_state': 1})

    def test_selected_healthy_player_cannot_promote_partial_state(self):
        data = self.data + resource(10, float('inf'), 6, entity=self.ids[2])
        state = self.decode(data, player_ids=[self.ids[0]])
        self.assertEqual(state.support_status, 'partial')
        self.assertEqual(state.players[0].net_worth, 0)
        self.assertEqual(state.players[0].field_status['net_worth'].status, 'supported')
        self.assertEqual(state.field_status['net_worth'].status, 'unsupported_state')
        self.assertFalse(state.definitive_analysis['eligible'])

    def test_independent_failures_preserve_reason_and_never_make_zero_baselines(self):
        data = bytearray(self.data)
        # Disable the first snapshot baseline without removing the actor's spawn.
        first_payload = len(anchor()) + len(roster()) + 10
        struct.pack_into('>I', data, first_payload + 326, 1)
        data += resource(1, 123, 6, entity=self.ids[0])
        data += packet(2, 0x040b, struct.pack('>I', self.ids[-1]))
        result = self.decode(data)
        self.assertEqual(result.support_status, 'partial')
        for name in ('net_worth', 'kills'):
            self.assertIsNone(getattr(result.players[0], name))
            self.assertIsNone(getattr(result.players[-1], name))
            self.assertIsNotNone(getattr(result.players[1], name))
            self.assertEqual(result.players[0].field_status[name].status, 'missing_baseline')
            self.assertEqual(result.players[-1].field_status[name].status, 'unsupported_state')

    def test_malformed_unattributed_record_blocks_every_actor_in_affected_reader(self):
        data = self.data + packet(1, 0x041d, b'bad')
        state = self.decode(data)
        for player in state.players:
            self.assertIsNone(player.net_worth)
            self.assertIsNone(player.kills)
            self.assertIsNone(player.minion_kills)
            self.assertEqual(player.items, ())
        self.assertEqual(len(state.players), 10)
        self.assertFalse(state.definitive_analysis['eligible'])

    def test_full_input_framing_audit_still_blocks_an_early_capture(self):
        tail = self.root / 'case.1.vgr'
        tail.write_bytes(anchor(3, 3) + b'bad')
        result = self.decode(self.data + packet(2, 1), at_record_time=1)
        self.assertEqual(result.support_status, 'malformed_records')
        self.assertEqual(result.players, ())

    def test_original_low_level_readers_still_require_the_entire_requested_roster(self):
        data = self.data + resource(1, float('nan'), 6, entity=self.ids[0])
        data += attribute(2, layer=1, entity=self.ids[-1])
        for reader in (read_native_gold, read_native_stats):
            strict = reader([(0, data)], self.ids)
            self.assertFalse(strict.valid)
            self.assertEqual(strict.players, ())
            self.assertEqual(strict.status, 'unsupported_state')
            single = reader([(0, data)], [self.ids[1]])
            self.assertTrue(single.valid)
            self.assertEqual(len(single.players), 1)

    def test_partial_data_with_wrong_boundary_or_incomplete_actor_set_is_withheld(self):
        data = self.data + resource(1, float('nan'), 6, entity=self.ids[0])
        for changes, code in (({'record_boundary': (0, 9999)}, 'boundary_mismatch'),
                              ({'players': ()}, 'identity_mismatch')):
            with self.subTest(code=code), patch.object(
                player_state, 'read_native_gold',
                side_effect=lambda *a, **k: replace(read_native_gold(*a, **k), **changes)
            ):
                state = self.decode(data)
                for row in state.players:
                    self.assertIsNone(row.net_worth)
                    self.assertEqual(row.field_status['net_worth'].status, code)
