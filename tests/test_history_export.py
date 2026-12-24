"""Run the history CLI against generated inputs, including malformed and private cases."""

import base64
from contextlib import redirect_stderr, redirect_stdout
import gzip
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from zipfile import ZipFile

from tests.test_history_data import fixture, labels
from tests.test_timeline_view import Page
from vg.decoder_v2.history_export import HistoryExport
from vg.decoder_v2.match_history import main


class HistoryExportTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.hostile = '</script><img src=x onerror=alert(1)>'
        self.a, first = fixture(self.root, 'secret-source', label=self.hostile)
        self.b, second = fixture(self.root, 'second', 5, middle=True)
        self.manifest = labels(self.root, first, second)
        self.args = [self.a, self.b, self.a, '--observations', self.manifest, '--screens', self.root / 'screens']

    def run_ok(self, *args):
        with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
            self.assertEqual(main(list(map(str, args))), 0)
        self.assertEqual(err.getvalue(), '')
        return out.getvalue()

    def reject(self, *args):
        with self.assertRaises(SystemExit) as exc, redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
            main(list(map(str, args)))
        self.assertEqual(exc.exception.code, 2)
        self.assertEqual(out.getvalue(), '')
        self.assertNotIn(self.hostile, err.getvalue())
        self.assertNotIn(str(self.root), err.getvalue())

    def output(self, fmt, private):
        p = self.root / ('report.' + fmt)
        opts = ['--private-names'] if private else []
        self.assertEqual(self.run_ok(*self.args, *opts, '--format', fmt, '-o', p), '')
        return p

    def check_page(self, text):
        page = Page(text)
        data, pages, viewer = page.scripts
        csp = next(a['content'] for t, a in page.tags if a.get('http-equiv') == 'Content-Security-Policy')
        self.assertIn("default-src 'none'", csp)
        self.assertIn("frame-src blob:", csp)
        self.assertIn("script-src 'sha256-" + base64.b64encode(hashlib.sha256(viewer.encode()).digest()).decode() + "'", csp)
        for forbidden in ('unsafe-eval', 'unsafe-inline', 'https:', 'http:'):
            self.assertNotIn(forbidden, csp)
        for forbidden in ('innerHTML', 'document.write', 'eval(', 'localStorage', 'fetch(', 'XMLHttpRequest'):
            self.assertNotIn(forbidden, viewer)
        for tag, attrs in page.tags:
            self.assertNotIn(tag, ('img', 'iframe', 'form', 'base'))
            self.assertNotIn('src', attrs)
            self.assertTrue(attrs.get('href', '#').startswith('#'))
            self.assertFalse(any(k.startswith('on') for k in attrs))
        self.assertNotIn('<', data + pages)
        return json.loads(data), json.loads(pages), viewer

    def test_names_require_a_private_file_and_never_reach_timeline(self):
        plain = self.run_ok(*self.args, '--format', 'json')
        for secret in (self.hostile, 'Same', 'secret-source', str(self.root), 'replay_scope',
                       'native_actor_id', 'instance_id', 'parsed_at', 'screen_sha256'):
            self.assertNotIn(secret, plain)
        data = json.loads(plain)
        self.assertEqual(data['name_mode'], 'aliases')
        self.assertEqual(data['counts']['duplicate'], 1)
        self.assertEqual(self.check_page(self.output('html', False).read_text(encoding='utf-8'))[0], data)
        private = self.output('html', True).read_text(encoding='utf-8')
        report, pack, viewer = self.check_page(private)
        self.assertEqual(report['name_mode'], 'private')
        self.assertEqual(report['games'][0]['players'][0]['display_name'], self.hostile)
        self.assertNotIn(self.hostile, private)
        self.assertEqual(set(pack['pages']), {'M001', 'M002'})
        self.assertNotIn('secret-source', private)
        with ZipFile(self.output('zip', True)) as z:
            self.assertEqual(z.namelist(), ['index.html', 'history.json', 'matches/M001.html', 'matches/M002.html',
                                           'SHA256SUMS.txt'])
            self.assertIsNone(z.testzip())
            for entry in z.read('SHA256SUMS.txt').decode().splitlines():
                digest, name = entry.split('  ')
                self.assertEqual(hashlib.sha256(z.read(name)).hexdigest(), digest)
            self.assertEqual(report, json.loads(z.read('history.json')))
            self.assertEqual(self.check_page(z.read('index.html').decode())[:2], (report, {}))
            for g in report['games']:
                key = g['id']
                body = z.read('matches/' + key + '.html')
                raw = gzip.decompress(base64.b64decode(pack['pages'][key]))
                self.assertEqual(body, pack['shell'][0].encode() + raw + pack['shell'][1].encode())
                self.assertIn(hashlib.sha256(body).hexdigest(), viewer)
                timeline = json.loads(Page(body.decode()).scripts[0])
                self.assertEqual(len(timeline['clock']['ticks']), g['at']['tick'] + 1)
                self.assertNotIn('onerror=alert', body.decode())
                self.assertNotIn('secret-source', body.decode())
                if g['stage'] == 'mid':
                    self.assertEqual(timeline['coverage']['last_game_time'], 70)
                    self.assertIsNone(timeline['end_request']['boundary'])

    def test_read_only_json_replacement_cannot_supply_pages_or_links(self):
        src, dest = self.output('json', True), self.root / 'list.html'
        original = src.read_bytes()
        args = ('--from-index', src, '-o', dest)
        self.reject(*args)
        self.reject(*args, '--private-names', self.a)
        self.reject(*args, '--private-names', '--format', 'zip')
        self.reject('--from-index', src, '--private-names', '-o', src)
        self.assertEqual(self.run_ok(*args, '--private-names'), '')
        self.assertEqual(src.read_bytes(), original)
        html = dest.read_text(encoding='utf-8')
        self.assertIn('data-mode="index"', html)
        self.assertEqual(self.check_page(html)[:2], (json.loads(original), {}))
        src.write_bytes(b'{"schema_version":"fake",' + original[1:])
        self.reject(*args, '--private-names')
        foreign = json.loads(original)
        foreign['games'][0]['link'] = '../foreign.html'
        src.write_text(json.dumps(foreign), encoding='utf-8')
        self.reject(*args, '--private-names')
        self.assertEqual(dest.read_text(encoding='utf-8'), html)

    def test_empty_and_unreviewed_are_separate(self):
        empty = self.root / 'empty.0.vgr'
        empty.write_bytes(b'')
        dest = self.root / 'none.html'
        self.run_ok(empty, '-o', dest)
        result, packed, _ = self.check_page(dest.read_text(encoding='utf-8'))
        self.assertEqual(result['inputs'][0]['reason'], 'replay_empty')
        self.assertFalse(result['games'] or packed['pages'])
        g, = json.loads(self.run_ok(self.a, '--format', 'json'))['games']
        self.assertEqual(g['stage'], 'recorded')
        self.assertFalse(g['players'][0]['screen_fields'])
        self.assertIsNone(g['screen_winner_team'])

    def test_no_incomplete_or_external_links(self):
        data = json.loads(self.run_ok(*self.args, '--format', 'json'))
        for fmt in ('html', 'zip'):
            writer = HistoryExport(fmt)
            with self.assertRaises(ValueError):
                writer.finish(data)
            with self.assertRaises(ValueError):
                writer.add('../M002', {})

    def test_no_stdout_name_leak_or_overwritten_input(self):
        inputs = (self.a, self.b, self.manifest, *self.root.joinpath('screens').iterdir())
        before = [p.read_bytes() for p in inputs]
        for args in ((), ('--format', 'zip'), ('--private-names', '--format', 'json')):
            self.reject(*self.args, *args)
        self.reject('--format', 'json')
        self.reject(self.a, '--observations', self.manifest, '--format', 'json')
        for output in (*inputs, self.root / 'secret-source.8.vgr'):
            self.reject(*self.args, '--format', 'json', '--private-names', '-o', output)
        self.assertEqual(before, [p.read_bytes() for p in inputs])
