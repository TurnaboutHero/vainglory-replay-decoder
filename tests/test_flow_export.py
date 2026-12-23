"""Whole-recording exports from generated 3v3 and 5v5 inputs only."""

from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest

from tests.test_match_timeline import end
from tests.test_native_inventory import anchor, packet
from tests.test_native_stats import attribute, resource
from tests.test_player_state_actor_evidence import create_recording
from vg.decoder_v2.decode_match import main
from vg.decoder_v2.match_flow import analyze_flow, decode_flow
from vg.decoder_v2.match_timeline import decode_timeline
from vg.decoder_v2.player_state import decode_player_state


def sample(size=3):
    data, ids = create_recording(size)
    data += resource(0, 400, 7, entity=ids[-1])
    for t in range(5, 181, 5):
        if t == 30:
            data += resource(t, 5000, 7, entity=ids[0]) + attribute(t, 32, entity=ids[0])
        elif t == 95:
            data += resource(t, 2100, 7, entity=ids[-1]) + attribute(t, 4, entity=ids[-1])
        else:
            data += packet(t, 0xffff)
    return data, ids


class FlowExportTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.replay = self.root / 'private example.0.vgr'
        self.tail = self.root / 'private example.1.vgr'

    def export(self, fmt='flow-json'):
        inputs = {p: p.read_bytes() for p in self.root.glob('*.vgr')}
        with redirect_stdout(io.StringIO()) as stdout:
            self.assertEqual(main([str(self.root), '--format', fmt]), 0)
        for p, original in inputs.items():
            self.assertEqual(p.read_bytes(), original)
        raw = stdout.getvalue()
        for hidden in ('private example', str(self.root), 'native_actor_id', 'instance_id',
                       'replay_scope', 'payload_hex', '"Same"'):
            self.assertNotIn(hidden, raw)
        return json.loads(raw) if fmt.endswith('-json') else raw

    def test_marker_ticks_match_existing_record_time_queries(self):
        for size in (3, 5):
            data, ids = sample(size)
            self.replay.write_bytes(data + end(180))
            result = self.export()
            self.assertEqual(result, analyze_flow(self.export('timeline-json')))
            self.assertEqual(result, decode_flow(self.replay))
            self.assertEqual(result['status'], 'supported')
            self.assertEqual(result['team_size'], size)
            self.assertEqual(result['schema_version'], 'decoder_v2.match_flow.v1')
            self.assertNotIn('players', result)
            self.assertIsNone(result['winner'])
            self.assertIsNone(result['duration_seconds'])
            for field, metric in result['metrics'].items():
                first, turn = metric['leads']
                self.assertEqual([first['team'], turn['team'], turn['kind']], [2, 1, 'switch'])
                self.assertEqual([turn[k]['record_time'] for k in ('start', 'confirmed')], [30, 50])
                self.assertTrue(metric['swings'] and metric['recoveries'])
                for event in metric['leads'] + metric['swings'] + metric['recoveries']:
                    for key in ('start', 'confirmed', 'end'):
                        if key not in event:
                            continue
                        point = event[key]
                        state = decode_player_state(self.replay, at_record_time=point['record_time'])
                        values = {r.native_actor_id: getattr(r, field) for r in state.players}
                        totals = [sum(values[p] for p in side) for side in (ids[:size], ids[size:])]
                        self.assertEqual(point['values'], totals)
                        self.assertEqual(point['gap'], totals[0] - totals[1])

    def test_unmapped_time_and_unsupported_terminal_never_become_game_time_or_result(self):
        self.replay.write_bytes(sample()[0])
        self.tail.write_bytes(anchor(181, 400, b'*GameMode_HF_Ranked*') + end(182) + packet(182, 0x03f1))
        result = self.export()
        self.assertEqual(result['clock']['status'], 'record_order_only')
        self.assertEqual(result['end_request_status'], 'unsupported_layout')
        self.assertIsNone(result['metrics']['kills']['leads'][1]['confirmed']['projected_game_time'])
        self.assertIsNone(result['winner'])
        self.assertIsNone(result['duration_seconds'])

    def test_late_bad_resource_never_leaks_early_gold_leads(self):
        data, ids = sample()
        self.replay.write_bytes(data + resource(182, float('nan'), 7, entity=ids[0]))
        result = self.export()
        self.assertEqual(result['status'], 'partial')
        self.assertEqual(result['end_request_status'], 'missing')
        self.assertEqual(result['metrics']['net_worth']['status'], 'unavailable')
        self.assertEqual(result['metrics']['net_worth']['leads'], [])
        self.assertTrue(result['metrics']['kills']['leads'])

    def test_mixed_modes_even_of_same_size_and_duplicate_segments_are_withheld(self):
        data, _ = sample()
        self.replay.write_bytes(data)
        for tail in (anchor(181, 181, b'*GameMode_5v5_Ranked*'),
                     anchor(181, 181, b'*GameMode_HF_Casual*'), data):
            self.tail.write_bytes(tail)
            result = self.export()
            self.assertEqual(result['status'], 'unavailable')
            self.assertFalse(result['metrics'])
        self.assertEqual(result['source_status'], 'mixed_segments')

    def test_missing_section_does_not_join_spans(self):
        self.replay.write_bytes(sample()[0])
        (self.root / 'private example.2.vgr').write_bytes(anchor(181, 181, b'*GameMode_HF_Ranked*'))
        self.assertEqual(self.export()['status'], 'unavailable')

    def test_input_and_scope_guards_apply_before_export(self):
        data, _ = sample()
        self.replay.write_bytes(data)
        for fmt in ('flow-json',):
            for extra in (['--at-game-time', '30'], ['--at-record-time', '20'], ['--player-id', '7'],
                          ['--playback-speed', '5'], ['--display-evidence', 'receipt.json'],
                          ['-o', str(self.replay)], ['-o', str(self.tail)]):
                with self.assertRaises(SystemExit) as bad, redirect_stderr(io.StringIO()):
                    main([str(self.replay), '--format', fmt, *extra])
                self.assertEqual(bad.exception.code, 2)
                self.assertEqual(self.replay.read_bytes(), data)
        self.assertEqual(list(self.root.iterdir()), [self.replay])
