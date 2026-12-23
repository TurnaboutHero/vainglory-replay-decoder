"""Public timeline contract, exercised with synthetic replay sections only."""

from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
import json
from pathlib import Path
import struct
import tempfile
import unittest

from tests.test_native_inventory import anchor, consume, grant, packet, stack
from tests.test_native_roster import roster
from tests.test_native_stats import attribute, resource
from tests.test_player_state_actor_evidence import create_recording
from tests.test_player_state_service import recording, state_snapshot
from vg.decoder_v2.decode_match import main
from vg.decoder_v2.player_state import decode_player_state


def end(t):
    return packet(t, 0x03f1, struct.pack('>IBB', 2, 2, 0))


def at_record(report, second):
    players = {p['key']: {} for p in report['players']}
    for event in report['changes']:
        if report['clock']['ticks'][event['tick']][1] > second:
            break
        if 'player' in event:
            players[event['player']].update(event['values'])
    return players


class TimelineTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.start = self.base / 'private recording.0.vgr'

    def export(self, data, *tail, fmt='timeline-json'):
        self.start.write_bytes(data)
        for section, block in enumerate(tail, 1):
            (self.base / f'private recording.{section}.vgr').write_bytes(block)
        target = self.base / 'new report.txt'

        def sources():
            return {p.name: hashlib.sha256(p.read_bytes()).digest() for p in self.base.glob('*.vgr')}

        before = sources()
        with redirect_stdout(io.StringIO()):
            self.assertEqual(main([str(self.base), '--format', fmt, '-o', str(target)]), 0)
        self.assertEqual(sources(), before)
        raw = target.read_text(encoding='utf-8')
        for hidden in ('private recording', str(self.base), 'SENSITIVE', 'native_actor_id',
                       'replay_scope', 'instance_id', 'payload_hex'):
            self.assertNotIn(hidden, raw)
        return json.loads(raw) if fmt == 'timeline-json' else raw

    def test_same_time_corrections_items_and_end_request_keep_order(self):
        data, ids = create_recording(3)
        a = ids[0]
        data += (attribute(1, 2, entity=a) + attribute(1, 1, mode=1, entity=a)
                 + attribute(1, 0, entity=a) + packet(1, 0x0431, struct.pack('>IH', a, 0))
                 + resource(2, 40, index=6, entity=a) + resource(3, -10, index=6, entity=a)
                 + grant(4, actor=a) + stack(5, quantity=0, actor=a) + consume(6, actor=a)
                 + end(7) + resource(7, 1, index=14, entity=a))
        report = self.export(data)
        self.assertEqual(report['schema_version'], 'decoder_v2.match_timeline.v1')
        self.assertEqual(report['clock']['ticks'][1], [0, 1, 1])
        self.assertEqual(report['team_status'], 'supported')
        self.assertFalse(report['definitive_analysis']['eligible'])
        self.assertIsNone(report['winner'])
        self.assertIsNone(report['duration_seconds'])
        self.assertEqual(report['end_request']['boundary']['following_same_time'], 1)
        changes = report['changes']
        self.assertEqual([x['kind'] for x in changes], ['baseline'] * 6 +
                         ['counters', 'counters', 'gold', 'gold', 'items', 'items', 'items',
                          'end_request', 'counters'])
        self.assertEqual([x['values'] for x in changes[6:8]], [{'kills': 2}, {'kills': 1}])
        self.assertEqual(changes[9]['values'], {'gold_balance': 30})
        self.assertEqual(changes[11]['values']['items'][0]['quantity'], 0)
        self.assertEqual(changes[12]['values']['items'], [])
        self.assertEqual(report['team_series'][-1]['kills'], [4, 12])
        self.assertEqual(report['team_series'][-1]['net_worth'], [190, 600])
        self.assertEqual(report['team_series'][-1]['gold_balance'], [30, 0])
        self.assertEqual(len({x['tick'] for x in report['team_series']}), len(report['team_series']))

    def test_prefix_states_match_existing_inclusive_queries(self):
        data, ids = create_recording(5, extended=True)
        data += (attribute(1, entity=ids[0]) + resource(1, 3, index=11, entity=ids[1])
                 + grant(2, actor=ids[8]) + resource(2, 17.25, index=6, entity=ids[7]))
        tail = (anchor(2, 1.5, b'*GameMode_5v5_Ranked*') + attribute(2, 2, entity=ids[0])
                + resource(5, index=14, entity=ids[2]) + packet(6, 0xffff))
        report = self.export(data, tail)
        self.assertEqual(report['clock']['ticks'][2:4], [[0, 2, 2], [1, 2, 1.5]])
        self.assertEqual(report['clock']['projection_reversals'], 1)
        self.assertEqual(decode_player_state(self.start, at_game_time=1.75).support_status,
                         'ambiguous_game_time')
        for second in (0, 1, 1.5, 2, 4, 6):
            actual = at_record(report, second)
            expected = decode_player_state(self.start, at_record_time=second)
            for row, profile in zip(expected.players, report['players'], strict=True):
                seen = actual[profile['key']]
                for field in ('kills', 'deaths', 'assists', 'minion_kills', 'net_worth', 'gold_balance'):
                    self.assertEqual(seen[field], getattr(row, field))
                self.assertEqual(seen['items'], [
                    dict(definition_id=i.definition_id, name=i.name, quantity=i.quantity) for i in row.items])

    def test_late_invalid_field_never_leaks_provisional_values(self):
        data, ids = create_recording(3)
        data += (resource(1, 999, index=6, entity=ids[0])
                 + resource(2, float('nan'), index=6, entity=ids[0])
                 + attribute(3, layer=3, entity=ids[1])
                 + grant(4, definition=99999, actor=ids[4]))
        report = self.export(data)
        self.assertEqual(report['support_status'], 'partial')
        self.assertEqual(report['players'][0]['support']['gold'], 'unsupported_state')
        self.assertEqual(report['players'][1]['support']['counters'], 'unsupported_state')
        self.assertEqual(report['players'][4]['support']['items'], 'unsupported_state')
        observed = at_record(report, 1)
        self.assertNotIn('gold_balance', observed['P1'])
        self.assertNotIn('kills', observed['P2'])
        self.assertNotIn('items', observed['P5'])
        self.assertEqual(observed['P1']['kills'], 0)
        self.assertEqual(observed['P2']['items'], [])
        self.assertEqual(report['team_series'][-1]['kills'], [None, 12])
        self.assertEqual(report['team_series'][-1]['net_worth'], [None, 600])

    def test_conflicting_or_unsupported_team_blocks_totals(self):
        for byte in (2, 17):
            data, ids = create_recording(3)
            report = self.export(data + roster(ids[0], b'SENSITIVE', team=byte))
            self.assertIsNone(report['players'][0]['team'])
            self.assertEqual(report['team_status'], 'unresolved_roster')
            self.assertEqual(report['team_series'], [])
            self.assertEqual(at_record(report, 0)['P1']['kills'], 0)

    def test_late_roster_cannot_assign_earlier_events_to_player(self):
        data = (anchor(0, 0) + state_snapshot() + attribute(1)
                + roster(7, b'SENSITIVE', time=2) + attribute(3))
        report = self.export(data)
        self.assertEqual(at_record(report, 1)['P1'], {})
        self.assertEqual(at_record(report, 2)['P1']['kills'], 2)
        self.assertEqual([e['kind'] for e in report['changes']], ['baseline', 'counters'])
        self.assertEqual(report['team_series'], [])

    def test_hidden_grants_and_duplicate_instances_remain_distinct(self):
        data = recording(items=((457, 1, 1), (458, 2, 1), (458, 3, 1)))
        report = self.export(data + consume(1, instance=1) + consume(2, instance=2))
        self.assertEqual(len(at_record(report, 0)['P1']['items']), 2)
        self.assertEqual([x['kind'] for x in report['changes']], ['baseline', 'items'])
        self.assertEqual(at_record(report, 2)['P1']['items'][0]['name'], 'Weapon Blade')

    def test_record_order_only_and_unsupported_terminal_sibling(self):
        report = self.export(recording(), anchor(1, 120) + end(2) + packet(2, 0x03f1))
        self.assertEqual(report['clock']['status'], 'record_order_only')
        self.assertTrue(all(t[2] is None for t in report['clock']['ticks']))
        self.assertEqual(report['end_request']['status'], 'unsupported_layout')
        self.assertFalse(any(e['kind'] == 'end_request' for e in report['changes']))
        self.assertEqual(at_record(report, 2)['P1']['kills'], 1)

    def test_no_roster_and_mixed_frames_have_no_evidence(self):
        missing = self.export(anchor())
        self.assertEqual(missing['players'], [])
        self.assertEqual(missing['changes'], [])
        self.assertEqual(missing['end_request']['status'], 'missing')
        mixed = self.export(recording(), recording())
        self.assertEqual(mixed['support_status'], 'mixed_segments')
        self.assertEqual(mixed['clock']['ticks'], [])
        self.assertEqual(mixed['players'], [])
        self.assertEqual(mixed['changes'], [])
        self.assertEqual(mixed['end_request']['status'], 'unavailable')

    def test_conflicting_definition_with_a_valid_latest_join_is_withheld(self):
        data, ids = create_recording(3)
        data += (roster(ids[0], b'SENSITIVE', definition=999, time=1)
                 + roster(ids[0], b'SENSITIVE', time=2))
        report = self.export(data)
        self.assertEqual(report['support_status'], 'partial')
        self.assertEqual(report['players'][0]['support']['counters'], 'identity_unproved')
        self.assertEqual(at_record(report, 2)['P1'], {})
        self.assertEqual(report['team_series'], [])
        self.assertEqual(at_record(report, 2)['P2']['kills'], 1)

    def test_unsupported_inventory_keeps_counters_and_duplicate_terminal_actions_unmarked(self):
        data = anchor(mode=b'*Unknown*') + roster(7) + state_snapshot() + end(2) + end(2)
        report = self.export(data)
        self.assertEqual(report['players'][0]['support']['items'], 'unsupported_configuration')
        self.assertEqual(report['end_request']['status'], 'multiple')
        self.assertEqual([e['kind'] for e in report['changes']], ['baseline'])
        self.assertEqual(at_record(report, 2)['P1']['kills'], 1)
        self.assertNotIn('items', at_record(report, 2)['P1'])

    def test_missing_section_cannot_yield_a_partial_chart(self):
        self.start.write_bytes(recording())
        (self.base / 'private recording.2.vgr').write_bytes(anchor(1, 1))
        with redirect_stdout(io.StringIO()) as stdout:
            main([str(self.start), '--format', 'timeline-json'])
        report = json.loads(stdout.getvalue())
        self.assertEqual(report['coverage']['missing_section_ranges'], [[1, 1]])
        self.assertEqual(report['team_series'], [])
        self.assertIsNone(report['clock']['projection_reversals'])

    def test_changed_reader_boundary_cannot_publish_even_valid_prior_writes(self):
        from dataclasses import replace
        from unittest.mock import patch
        from vg.core.native_gold import read_native_gold

        with patch('vg.decoder_v2.player_state.read_native_gold',
                   side_effect=lambda *a, **kw: replace(read_native_gold(*a, **kw), record_boundary=None)):
            report = self.export(recording())
        self.assertEqual(report['players'][0]['support']['gold'], 'boundary_mismatch')
        self.assertNotIn('net_worth', at_record(report, 0)['P1'])

    def test_cli_rejects_cutoffs_and_cannot_write_into_sources(self):
        data = recording()
        self.start.write_bytes(data)
        for extra in (['--at-game-time', '100'], ['--at-record-time', '0'], ['--player-id', '7'],
                      ['--playback-speed', '2'], ['--display-evidence', 'receipt.json'],
                      ['-o', str(self.start)], ['-o', str(self.base / 'private recording.4.vgr')]):
            with self.assertRaises(SystemExit) as bad, redirect_stderr(io.StringIO()):
                main([str(self.start), '--format', 'timeline-json', *extra])
            self.assertEqual(bad.exception.code, 2)
            self.assertEqual(self.start.read_bytes(), data)
        self.assertEqual(list(self.base.iterdir()), [self.start])
