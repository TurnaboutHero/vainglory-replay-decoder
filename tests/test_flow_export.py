"""Whole-recording exports from generated 3v3 and 5v5 inputs only."""

from contextlib import redirect_stderr, redirect_stdout
import base64
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest

from tests.test_match_timeline import end
from tests.test_native_inventory import anchor, packet
from tests.test_native_stats import attribute, resource
from tests.test_player_state_actor_evidence import create_recording
from tests.test_timeline_view import Page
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
        for fmt in ('flow-json', 'flow-html'):
            for extra in (['--at-game-time', '30'], ['--at-record-time', '20'], ['--player-id', '7'],
                          ['--playback-speed', '5'], ['--display-evidence', 'receipt.json'],
                          ['-o', str(self.replay)], ['-o', str(self.tail)]):
                with self.assertRaises(SystemExit) as bad, redirect_stderr(io.StringIO()):
                    main([str(self.replay), '--format', fmt, *extra])
                self.assertEqual(bad.exception.code, 2)
                self.assertEqual(self.replay.read_bytes(), data)
        self.assertEqual(list(self.root.iterdir()), [self.replay])

    def test_standalone_flow_html_keeps_timeline_and_analysis_inert_and_separate(self):
        self.replay.write_bytes(sample()[0])
        output = self.root / 'flow report.html'
        with redirect_stdout(io.StringIO()):
            main([str(self.replay), '--format', 'flow-html', '-o', str(output)])
        html = self.export('flow-html')
        self.assertEqual(html.rstrip(), output.read_text(encoding='utf-8').rstrip())
        page = Page(html)
        data, flow, script = page.scripts
        self.assertEqual(json.loads(data), self.export('timeline-json'))
        self.assertEqual(json.loads(flow), self.export())
        self.assertEqual([a.get('type') for t, a in page.tags if t == 'script'],
                         ['application/json', 'application/json', None])
        self.assertTrue(any(a.get('id') == 'flow-title' for t, a in page.tags))
        for tag, attrs in page.tags:
            self.assertFalse(set(attrs) & {'src', 'href', 'action', 'srcset'})
            self.assertFalse(any(key.startswith('on') for key in attrs))
        self.assertNotIn('innerHTML', script)
        self.assertNotIn('fetch(', script)
        self.assertNotIn('@flow:', script)
        csp = next(a['content'] for t, a in page.tags if a.get('http-equiv') == 'Content-Security-Policy')
        style = html.split('<style>', 1)[1].split('</style>', 1)[0]
        for kind, content in [('script', script), ('style', style)]:
            digest = base64.b64encode(hashlib.sha256(content.encode()).digest()).decode()
            self.assertIn(f"{kind}-src 'sha256-{digest}'", csp)
        original = self.export('timeline-html')
        self.assertEqual(len(Page(original).scripts), 2)
        self.assertNotIn('flow-title', original)
        self.assertNotIn('updateFlow', original)

    def test_markup_is_inert_in_both_data_blocks(self):
        from vg.decoder_v2.timeline_view import render_timeline

        self.replay.write_bytes(sample()[0])
        d = decode_timeline(self.replay)
        text = '</script><img src=x onerror="bad()"><script>'
        d['players'][0]['hero'] = text
        d['end_request']['status'] = text
        page = Page(render_timeline(d, include_flow=True))
        self.assertFalse(any(t == 'img' for t, a in page.tags))
        a, b, _ = page.scripts
        self.assertNotIn('<', a + b)
        self.assertEqual(json.loads(a), d)
        self.assertEqual(json.loads(b), analyze_flow(d))

    def test_unavailable_flow_html_does_not_invent_an_event(self):
        self.replay.write_bytes(sample()[0])
        self.tail.write_bytes(self.replay.read_bytes())
        timeline, flow, _ = Page(self.export('flow-html')).scripts
        self.assertEqual(json.loads(timeline)['support_status'], 'mixed_segments')
        self.assertFalse(json.loads(flow)['metrics'])
        self.assertEqual(json.loads(flow)['status'], 'unavailable')
