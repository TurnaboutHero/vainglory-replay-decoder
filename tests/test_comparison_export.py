"""Offline comparison exports from generated recordings only."""

from contextlib import redirect_stderr, redirect_stdout
import csv
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from zipfile import ZipFile

from tests.test_growth_export import recording
from tests.test_timeline_view import Page
from vg.decoder_v2.compare_matches import main
from vg.decoder_v2.comparison_export import csv_tables
from vg.decoder_v2.comparison_view import render_comparison
from vg.decoder_v2.timeline_view import _digest


def rows(text):
    return list(csv.DictReader(io.StringIO(text.removeprefix('\ufeff'))))


class ComparisonExportTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.start = self.root / 'hidden.0.vgr'
        self.start.write_bytes(recording()[0])

    def run_cli(self, fmt, *args, source=None, fails=False):
        original = {p: p.read_bytes() for p in self.root.iterdir() if p.is_file()}
        with redirect_stdout(io.StringIO()) as stdout, redirect_stderr(io.StringIO()) as stderr:
            cmd = [str(source or self.root), '--format', fmt, *map(str, args)]
            if fails:
                with self.assertRaises(SystemExit) as stopped:
                    main(cmd)
                self.assertEqual(stopped.exception.code, 2)
                self.assertFalse(stdout.getvalue())
                self.assertNotIn(str(self.root), stderr.getvalue())
            else:
                self.assertEqual(main(cmd), 0)
        for path, content in original.items():
            self.assertEqual(path.read_bytes(), content)
        return stdout.getvalue()

    def test_csv_matches_json_with_separate_missingness_and_unknown_wins(self):
        (self.root / 'second.0.vgr').write_bytes(recording(5)[0])
        d = json.loads(self.run_cli('json'))
        self.assertEqual(d['counts']['included'], 2)
        raw = self.run_cli('csv')
        self.assertEqual(raw, csv_tables(d)['summary.csv'])
        metrics = rows(raw)
        self.assertEqual({r['size'] for r in metrics}, {'3', '5'})
        self.assertEqual({r['stage'] for r in metrics}, {'recorded'})
        self.assertEqual({r['win_rate'] for r in metrics}, {''})
        self.assertEqual({r['results_known'] for r in metrics}, {'0'})
        self.assertEqual({r['version'] for r in metrics}, {''})
        self.assertTrue(all(int(r['n']) + int(r['missing']) == int(r['observations']) for r in metrics))
        self.assertTrue(all(r['comparable'] == '0' for r in metrics))
        self.assertTrue(all(r['recordings'] == '1' for r in metrics))

    def test_inert_data_csp_and_offline_markup(self):
        d = json.loads(self.run_cli('json'))
        hostile = '</script><img src="outside" onerror="bad()">\u2028'
        d['games'][0]['players'][0]['hero'] = hostile
        doc = render_comparison(d)
        page = Page(doc)
        data, script = page.scripts
        self.assertEqual(json.loads(data), d)
        self.assertNotIn('innerHTML', script)
        self.assertNotIn('fetch(', script)
        self.assertNotIn('localStorage', script)
        for tag, attrs in page.tags:
            self.assertFalse(set(attrs) & {'src', 'srcset', 'action'})
            self.assertFalse(any(k.startswith('on') for k in attrs))
            if 'href' in attrs:
                self.assertTrue(attrs['href'].startswith('#'))
        policy = next(x['content'] for _, x in page.tags if x.get('http-equiv') == 'Content-Security-Policy')
        self.assertIn("default-src 'none'", policy)
        self.assertIn("script-src 'sha256-" + _digest(script) + "'", policy)
        self.assertIn("style-src 'sha256-" + _digest(doc.split('<style>')[1].split('</style>')[0]) + "'", policy)
        self.assertIn('lang="ko"', doc)
        self.assertEqual(json.loads(Page(self.run_cli('html')).scripts[0]), json.loads(self.run_cli('json')))

    def test_archive_is_self_contained_repeatable_and_does_not_include_sources(self):
        (self.root / 'copied.0.vgr').write_bytes(self.start.read_bytes())
        (self.root / 'missing.1.vgr').write_bytes(b'section')
        p, q = self.root / 'one.zip', self.root / 'two.zip'
        self.run_cli('zip', '-o', p)
        self.run_cli('zip', '-o', q)
        self.assertEqual(p.read_bytes(), q.read_bytes())
        with ZipFile(p) as z:
            self.assertIsNone(z.testzip())
            d = json.loads(z.read('data.json'))
            self.assertEqual(d, json.loads(self.run_cli('json')))
            self.assertEqual(json.loads(Page(z.read('index.html').decode()).scripts[0]), d)
            tables = csv_tables(d)
            self.assertEqual(set(z.namelist()), {
                'index.html', 'matches/M001.html', 'data.json', 'SHA256SUMS.txt', *tables})
            for line in z.read('SHA256SUMS.txt').decode().splitlines():
                h, name = line.split('  ')
                self.assertEqual(hashlib.sha256(z.read(name)).hexdigest(), h)
            for name, text in tables.items():
                self.assertEqual(z.read(name).decode(), text)
                self.assertTrue(text.startswith('\ufeff'))
            self.assertEqual(len(rows(tables['inputs.csv'])), 3)
            self.assertEqual(len(rows(tables['observations.csv'])), 8)
            self.assertEqual(len(rows(tables['changes.csv'])), 3)
            self.assertTrue(rows(tables['builds.csv']))
            self.assertTrue(rows(tables['items.csv']))
            for name in z.namelist():
                text = z.read(name).decode()
                for secret in ('hidden.0.vgr', 'copied.0', str(self.root), 'native_actor_id',
                               'instance_id', 'screen_sha256', 'replay_scope', 'payload_hex', '"Same"'):
                    self.assertNotIn(secret, text)

    def test_formula_guards_and_true_zero_are_preserved(self):
        d = json.loads(self.run_cli('json'))
        d['cohorts'][0]['groups']['hero'][0]['value'] = ' =1+2'
        d['games'][0]['players'][0]['hero'] = '@func'
        t = csv_tables(d)
        self.assertTrue(any(r['value'] == "' =1+2" for r in rows(t['summary.csv'])))
        self.assertEqual(rows(t['observations.csv'])[0]['hero'], "'@func")
        self.assertTrue(any(r['slots'] == '0' for r in rows(t['observations.csv'])))

    def test_output_alias_protection_and_empty_cohorts(self):
        self.run_cli('zip', fails=True)
        for target in (self.start, self.root / 'hidden.2.vgr'):
            self.run_cli('zip', '-o', target, fails=True)
        alias = self.root / 'alias.html'
        alias.hardlink_to(self.start)
        self.run_cli('html', '-o', alias, fails=True)
        self.start.write_bytes(b'')
        d = json.loads(self.run_cli('json'))
        self.assertEqual(d['cohorts'], [])
        self.assertEqual(d['inputs'][0]['reason'], 'replay_empty')
        self.assertEqual(json.loads(Page(self.run_cli('html')).scripts[0]), d)
        self.assertEqual(len(rows(self.run_cli('csv'))), 0)
