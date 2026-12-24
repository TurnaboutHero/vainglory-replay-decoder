"""Exercise the public entry point with generated recordings only."""

from contextlib import redirect_stderr, redirect_stdout
import base64
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest

from tests.test_flow_export import sample
from tests.test_match_timeline import end
from tests.test_native_inventory import anchor, consume, grant, packet, stack
from tests.test_native_stats import resource
from tests.test_timeline_view import Page
from vg.decoder_v2.decode_match import main
from vg.decoder_v2.match_timeline import decode_timeline
from vg.decoder_v2.player_growth import analyze_growth, decode_growth
from vg.decoder_v2.player_state import decode_player_state
from vg.decoder_v2.timeline_view import render_timeline


def recording(size=3):
    data, ids = sample(size)
    a = ids[0]
    return (data + grant(181, actor=a) + grant(181, actor=a, instance=2001)
            + packet(183, 0xffff) + stack(184, actor=a, quantity=0)
            + packet(186, 0xffff) + consume(187, actor=a) + end(189)), ids


class GrowthExportTests(unittest.TestCase):
    formats = ('growth-json', 'growth-html')

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.replay = self.root / 'private input.0.vgr'
        self.tail = self.root / 'private input.1.vgr'

    def export(self, fmt='growth-json'):
        before = {p: p.read_bytes() for p in self.root.glob('*.vgr')}
        with redirect_stdout(io.StringIO()) as stdout:
            self.assertEqual(main([str(self.root), '--format', fmt]), 0)
        for p, body in before.items():
            self.assertEqual(p.read_bytes(), body)
        raw = stdout.getvalue()
        for secret in ('private input', str(self.root), 'native_actor_id', 'instance_id',
                       'replay_scope', 'payload_hex', '"Same"'):
            self.assertNotIn(secret, raw)
        return json.loads(raw) if fmt.endswith('-json') else raw

    def test_json_and_public_state_queries_agree_at_jump_ticks(self):
        for size in (3, 5):
            data, ids = recording(size)
            self.replay.write_bytes(data)
            result = self.export()
            self.assertEqual(result, decode_growth(self.replay))
            self.assertEqual(result, analyze_growth(decode_timeline(self.replay)))
            self.assertEqual(result['schema_version'], 'decoder_v2.player_growth.v1')
            self.assertEqual(result['team_size'], size)
            self.assertEqual(result['status'], 'supported')
            p = result['players'][0]
            peak = p['series']['net_worth']['largest_gain']
            for key in ('start', 'end'):
                point = peak[key]
                state = decode_player_state(self.replay, at_record_time=point['record_time'])
                self.assertEqual(state.players[0].net_worth, point['value'])
            states = p['builds']['states']
            self.assertEqual([s['kind'] for s in states], ['baseline', 'change', 'change', 'change'])
            for row in states:
                for edge in ('start', 'held_by', 'through'):
                    at = row[edge]['record_time']
                    state = decode_player_state(self.replay, at_record_time=at)
                    actor = next(v for v in state.players if v.native_actor_id == ids[0])
                    self.assertEqual(sorted((i.definition_id, i.quantity) for i in actor.items),
                                     [(x['definition_id'], q) for x in row['items'] for q in x['quantities']])
            self.assertIsNone(result['winner'])
            self.assertIsNone(result['duration_seconds'])

    def test_late_failure_withholds_earlier_affected_curve_only(self):
        data, ids = sample()
        self.replay.write_bytes(data + resource(181, float('nan'), 7, entity=ids[0]))
        result = self.export()
        self.assertEqual(result['status'], 'partial')
        self.assertEqual(result['end_request_status'], 'missing')
        a, b = result['players'][:2]
        self.assertFalse(a['series']['net_worth']['spans'])
        self.assertTrue(b['series']['net_worth']['spans'])
        self.assertTrue(a['series']['kills']['spans'])

    def test_whole_recording_guards_and_sibling_protection(self):
        data, _ = recording()
        self.replay.write_bytes(data)
        for fmt in self.formats:
            for args in (['--at-game-time', '7'], ['--at-record-time', '0'], ['--player-id', '10'],
                         ['--playback-speed', '5'], ['--display-evidence', 'sample.json'],
                         ['-o', str(self.replay)], ['-o', str(self.tail)]):
                with self.assertRaises(SystemExit) as raised, redirect_stderr(io.StringIO()):
                    main([str(self.replay), '--format', fmt, *args])
                self.assertEqual(raised.exception.code, 2)
                self.assertEqual(self.replay.read_bytes(), data)
        self.assertEqual(list(self.root.iterdir()), [self.replay])

    def test_mixed_duplicate_and_missing_segments_have_no_comparisons(self):
        data, _ = sample()
        self.replay.write_bytes(data)
        for tail in (anchor(181, 181, b'*GameMode_HF_Casual*'), data):
            self.tail.write_bytes(tail)
            self.assertEqual(self.export()['status'], 'unavailable')
            self.assertFalse(self.export()['players'])
        self.tail.rename(self.root / 'private input.2.vgr')
        self.assertFalse(self.export()['players'])

    def test_local_html_embeds_exact_json_and_preserves_previous_modes(self):
        self.replay.write_bytes(recording()[0])
        target = self.root / 'comparison.html'
        with redirect_stdout(io.StringIO()):
            main([str(self.replay), '--format', 'growth-html', '-o', str(target)])
        html = self.export('growth-html')
        self.assertEqual(target.read_text(encoding='utf-8').rstrip(), html.rstrip())
        page = Page(html)
        timeline, flow, growth, script = page.scripts
        for raw, fmt in zip((timeline, flow, growth), ('timeline-json', 'flow-json', 'growth-json')):
            self.assertEqual(json.loads(raw), self.export(fmt))
        self.assertEqual([a.get('type') for t, a in page.tags if t == 'script'],
                         ['application/json'] * 3 + [None])
        ids = [a['id'] for _, a in page.tags if 'id' in a]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertIn('g-title', ids)
        self.assertIn('flow-title', ids)
        for _, attrs in page.tags:
            self.assertFalse(set(attrs) & {'src', 'href', 'action', 'srcset'})
            self.assertFalse(any(key.startswith('on') for key in attrs))
        for hidden in ('innerHTML', 'fetch(', 'localStorage', 'XMLHttpRequest', 'eval('):
            self.assertNotIn(hidden, script)
        csp = next(a['content'] for t, a in page.tags if a.get('http-equiv') == 'Content-Security-Policy')
        style = html.split('<style>', 1)[1].split('</style>', 1)[0]
        for kind, content in [('script', script), ('style', style)]:
            stamp = base64.b64encode(hashlib.sha256(content.encode()).digest()).decode()
            self.assertIn(f"{kind}-src 'sha256-{stamp}'", csp)
        for fmt in ('timeline-html', 'flow-html'):
            original = self.export(fmt)
            self.assertNotIn('g-title', original)
            self.assertNotIn('updateGrowth', original)
            self.assertNotIn('growth-data', original)

    def test_dynamic_text_remains_inert_and_unavailable_view_never_adds_players(self):
        self.replay.write_bytes(recording()[0])
        timeline = decode_timeline(self.replay)
        text = '</script><img src=x>'
        timeline['players'][0]['hero'] = text
        html = render_timeline(timeline, include_growth=True)
        self.assertNotIn(text, html)
        self.assertEqual(json.loads(Page(html).scripts[2])['players'][0]['hero'], text)
        self.tail.write_bytes(self.replay.read_bytes())
        blocked = json.loads(Page(self.export('growth-html')).scripts[2])
        self.assertEqual(blocked['status'], 'unavailable')
        self.assertEqual(blocked['players'], [])
