"""Exercise the offline evidence CLI on synthetic inputs only."""

import base64
from contextlib import redirect_stderr, redirect_stdout
import csv
import hashlib
import io
import json
from pathlib import Path
import re
import tempfile
import unittest
from zipfile import ZipFile

from tests.test_screen_evidence import add_clip, case, manifest
from vg.decoder_v2.evidence_export import render_review
from vg.decoder_v2.review_evidence import main


class ReviewExportTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.a, self.first = case(self.root, name='private-name')
        self.b, self.second = case(self.root, 5, stage='mid', name='second')
        self.target = self.root / 'result.zip'
        self.screens = self.root / 'screens'
        self.form = manifest(self.root, self.first, self.second)

    def cli(self, fmt, dest=None):
        options = [str(self.root), '--screens', str(self.screens),
                   '--observations', str(self.form), '--format', fmt]
        if dest is not None:
            options += ['-o', str(dest)]
        with redirect_stdout(io.StringIO()) as stdout, redirect_stderr(io.StringIO()) as stderr:
            try:
                self.assertEqual(main(options), 0)
                return stdout.getvalue()
            finally:
                self.stderr = stderr.getvalue()

    def test_round_trip_inert_markup_csp_csv_and_repeatable_package(self):
        add_clip(self.root, self.second)
        self.form = manifest(self.root, self.first, self.second)
        as_json = self.cli('json')
        obj = json.loads(as_json)
        html = self.cli('html')
        self.assertEqual(json.loads(re.search('<script type="application/json" id="evidence">(.*?)</script>', html)[1]), obj)
        self.assertNotIn('src=', html)
        self.assertNotIn('data-linked="yes"', html)
        for tag in ('style', 'script'):
            code, = re.findall(f'<{tag}>(.*?)</{tag}>', html, re.S)
            digest = base64.b64encode(hashlib.sha256(code.encode()).digest()).decode()
            self.assertIn(f"'sha256-{digest}'", html)
        as_csv = self.cli('csv')
        rows = list(csv.DictReader(io.StringIO(as_csv.lstrip('\ufeff'))))
        self.assertEqual([r['match'] for r in rows], ['M001', 'M002'])
        self.assertEqual(rows[1]['request_team'], '')
        self.cli('zip', self.target)
        prior = self.target.read_bytes()
        self.cli('zip', self.target)
        self.assertEqual(prior, self.target.read_bytes())
        with ZipFile(self.target) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(z.read('evidence.json').decode(), as_json)
            self.assertEqual(z.read('screens.csv').decode(), as_csv)
            self.assertIn('data-linked="yes"', z.read('index.html').decode())
            sheet = z.read('labels.html').decode()
            self.assertIn('독립 장면 기록지', sheet)
            self.assertNotIn('M001', sheet)
            self.assertNotIn('application/json', sheet)
            self.assertNotIn('localStorage', sheet)
            self.assertNotIn('fetch(', sheet)
            self.assertIn('P1,P6', z.read('labels.csv').decode())
            self.assertEqual(len(z.read('counters.csv').splitlines()), 6)
            sums = z.read('SHA256SUMS.txt').decode().splitlines()
            self.assertEqual(len(sums) + 1, len(z.namelist()))
            for line in sums:
                sha, name = line.split('  ')
                raw = z.read(name)
                self.assertEqual(hashlib.sha256(raw).hexdigest(), sha)
                for private in (str(self.root), 'private-name', 'private screen', 'replay_scope',
                                self.first['screen_sha256'], self.second['review']['events'][0]['frames'][1]):
                    self.assertNotIn(private.encode(), raw)
            page = z.read('matches/M002.html').decode()
            doc = json.loads(re.search('<script id="timeline" type="application/json">(.*?)</script>', page)[1])
            self.assertEqual((doc['coverage']['last_game_time'], doc['clock']['ticks'][-1][2]), (7, 7))
            self.assertEqual(doc['end_request']['status'], 'unavailable')
            self.assertTrue(all(r['tick'] <= 7 and r.get('kind') != 'end_request'
                                for r in doc['changes'] + doc['team_series']))

    def test_protected_inputs_and_hard_links(self):
        add_clip(self.root, self.first)
        self.form = manifest(self.root, self.first, self.second)
        link = self.root / 'out.json'
        link.hardlink_to(self.form)
        for p in (self.a, self.form, link, self.screens / '1.jpg', self.screens / 'second.png'):
            before = p.read_bytes()
            with self.assertRaises(SystemExit):
                self.cli('json', p)
            self.assertEqual(before, p.read_bytes())
            self.assertNotIn(str(p), self.stderr)
        with self.assertRaises(SystemExit):
            self.cli('zip')

    def test_empty_report_and_unrecognized_values_are_safe(self):
        self.first['review']['events'].append(dict(kind='</script>', status='observed'))
        self.form = manifest(self.root, self.first)
        html = self.cli('html')
        self.assertEqual(html.count('</script>'), 2)
        with self.assertRaises(ValueError):
            render_review(json.loads(self.cli('json')), 'zip', {})
        self.form = manifest(self.root)
        data = json.loads(self.cli('json'))
        self.assertEqual(data['counts']['included'], 0)
        self.assertIsNone(data['event_labels']['kill']['precision'])
        self.assertIsNone(data['agreement']['queued_team']['agreement'])
        self.cli('zip', self.target)
        with ZipFile(self.target) as z:
            self.assertFalse(any(n.startswith('matches/') for n in z.namelist()))

    def test_duplicate_json_key_fails_without_leaking_paths(self):
        self.form.write_text('{"observations":1,"observations":[]}', encoding='utf-8')
        with self.assertRaises(SystemExit):
            self.cli('json')
        self.assertNotIn(str(self.root), self.stderr)
