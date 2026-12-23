"""The offline HTML embeds exactly the same local report as timeline-json."""

from contextlib import redirect_stderr, redirect_stdout
import base64
import hashlib
from html.parser import HTMLParser
import io
import json
from pathlib import Path
import tempfile
import unittest

from tests.test_native_inventory import anchor, grant
from tests.test_native_roster import roster
from tests.test_player_state_service import state_snapshot
from vg.decoder_v2.decode_match import main
from vg.decoder_v2.match_timeline import decode_timeline


class Page(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.tags = []
        self.scripts = []
        self.current = None
        self.feed(html)
        self.close()

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))
        if tag == 'script':
            self.current = ''

    def handle_data(self, data):
        if self.current is not None:
            self.current += data

    def handle_endtag(self, tag):
        if tag == 'script':
            self.scripts.append(self.current)
            self.current = None


class TimelinePageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.replay = self.base / 'hidden source.0.vgr'
        self.data = anchor() + roster(7, b'PRIVATE') + state_snapshot() + grant()
        self.replay.write_bytes(self.data)
        self.args = [str(self.replay), '--format', 'timeline-html']

    def test_offline_file_round_trips_and_has_no_external_dependencies(self):
        output = self.base / 'new view.html'
        with redirect_stdout(io.StringIO()):
            self.assertEqual(main([*self.args, '-o', str(output)]), 0)
        html = output.read_bytes().decode('utf-8')
        page = Page(html)
        self.assertNotIn('hidden source', html)
        self.assertNotIn('PRIVATE', html)
        self.assertEqual(len(page.scripts), 2)
        data, script = page.scripts
        self.assertEqual(json.loads(data), decode_timeline(self.replay))
        self.assertNotIn('innerHTML', script)
        for tag, attrs in page.tags:
            self.assertFalse(set(attrs) & {'src', 'href', 'action', 'srcset'})
            self.assertFalse(any(key.startswith('on') for key in attrs))
        csp = next(a['content'] for t, a in page.tags if a.get('http-equiv') == 'Content-Security-Policy')
        digest = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
        self.assertIn("default-src 'none'", csp)
        self.assertIn(f"script-src 'sha256-{digest}'", csp)
        self.assertTrue(any(a.get('type') == 'range' for t, a in page.tags))
        self.assertTrue(any(t == 'noscript' for t, a in page.tags))
        self.assertEqual(self.replay.read_bytes(), self.data)

    def test_markup_in_catalog_text_remains_inert_json(self):
        from vg.decoder_v2.timeline_view import render_timeline

        report = decode_timeline(self.replay)
        hostile = '</script><img src=x onerror="bad()"> & <script>\u2028'
        report['players'][0]['hero'] = hostile
        report['changes'][-1]['values']['items'][0]['name'] = hostile
        page = Page(render_timeline(report))
        self.assertFalse(any(t == 'img' for t, a in page.tags))
        self.assertEqual(len(page.scripts), 2)
        self.assertNotIn('<', page.scripts[0])
        self.assertEqual(json.loads(page.scripts[0]), report)

    def test_invalid_input_gives_an_empty_diagnostic_report(self):
        (self.base / 'hidden source.1.vgr').write_bytes(self.data)
        with redirect_stdout(io.StringIO()) as stdout:
            self.assertEqual(main(self.args), 0)
        report = json.loads(Page(stdout.getvalue()).scripts[0])
        self.assertEqual(report['support_status'], 'mixed_segments')
        self.assertEqual(report['changes'], [])

    def test_no_timed_or_destructive_exports(self):
        for args in (['--at-game-time', '100'], ['--at-record-time', '1'], ['-o', str(self.replay)],
                     ['-o', str(self.base / 'hidden source.8.vgr')], ['--player-id', '7']):
            with self.assertRaises(SystemExit) as bad, redirect_stderr(io.StringIO()):
                main([*self.args, *args])
            self.assertEqual(bad.exception.code, 2)
        self.assertEqual(self.replay.read_bytes(), self.data)
        self.assertEqual(list(self.base.iterdir()), [self.replay])
