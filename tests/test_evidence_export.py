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

from tests.test_match_timeline import end
from tests.test_native_stats import attribute, packet
from tests.test_player_state_actor_evidence import create_recording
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

    def test_opposite_winners_on_one_screen_are_excluded_before_export(self):
        self.first.update(winner_side='blue', winner_basis='documented_screen_side')
        self.first['review'].pop('team_kills')
        _, other = case(self.root, name='other', reason=2)
        other.update(screen_sha256=self.first['screen_sha256'], winner_side='orange',
                     winner_basis='documented_screen_side')
        other['review'].pop('team_kills')
        for row in other['rows']:
            row['side'] = 'blue' if row['side'] == 'orange' else 'orange'
        # Both claims map to local team one. The literal sides still disagree.
        for a, b in ((self.first, other), (other, self.first)):
            manifest(self.root, a, b, self.second)
            self.cli('zip', self.target)
            with ZipFile(self.target) as z:
                data = json.loads(z.read('evidence.json'))
                self.assertEqual([r['reason'] for r in data['inputs'][:2]], ['conflicting_observations'] * 2)
                self.assertEqual([g['id'] for g in data['games']], ['M003'])
                self.assertEqual(data['coverage']['winner_side']['eligible'], 0)
                self.assertEqual(data['agreement']['queued_team']['compared'], 0)
                self.assertIsNone(data['agreement']['queued_team']['agreement'])
                self.assertEqual([n for n in z.namelist() if n.startswith('matches/')], ['matches/M003.html'])
                rows = list(csv.DictReader(io.StringIO(z.read('screens.csv').decode('utf-8-sig'))))
                self.assertEqual([(r['match'], r['documented_team']) for r in rows], [('M003', '')])
        other.update(winner_side=None, winner_basis=None)
        manifest(self.root, other, self.first, self.second)
        data = json.loads(self.cli('json'))
        self.assertEqual(data['counts']['duplicate'], 1)
        self.assertEqual(data['coverage']['winner_side']['observed'], 1)
        self.assertEqual(data['agreement']['queued_team']['compared'], 1)

    def test_mid_review_checks_both_sides_of_gap_before_clipping(self):
        _, mid = case(self.root, 5, name='second', tail=packet(25, 0xffff))
        mid.update(stage='mid', at_game_time=11)
        mid['review'].update(banner='in_play', display_seconds=11)
        manifest(self.root, self.first, mid)
        self.cli('zip', self.target)
        with ZipFile(self.target) as z:
            data = json.loads(z.read('evidence.json'))
            self.assertEqual(data['inputs'][1]['reason'], 'ambiguous_time')
            self.assertEqual([g['id'] for g in data['games']], ['M001'])
            self.assertNotIn('matches/M002.html', z.namelist())
        mid['at_game_time'] = mid['review']['display_seconds'] = 10
        manifest(self.root, self.first, mid)
        game = json.loads(self.cli('json'))['games'][1]
        self.assertEqual(game['at']['record_time'], 10)
        self.assertIsNone(game['request'])

    def test_first_kill_and_death_after_gap_are_baselines_even_after_idle_tick(self):
        _, ids = create_recording(3)
        tail = (packet(16, 0xffff) + attribute(17, entity=ids[0]) + attribute(18, index=42, entity=ids[3])
                + attribute(19, entity=ids[0]) + attribute(19, index=42, entity=ids[3]) + end(20))
        _, obs = case(self.root, name='private-name', tail=tail)
        obs['rows'][0]['kills'] += 2
        obs['rows'][3]['deaths'] += 2
        obs['review']['team_kills'][0] += 2
        obs['review']['display_seconds'] = 20
        manifest(self.root, obs)
        self.cli('zip', self.target)
        with ZipFile(self.target) as z:
            data = json.loads(z.read('evidence.json'))
            game, = data['games']
            self.assertEqual(game['gaps'], 1)
            self.assertEqual([w['record_time'] for w in game['windows']], [4, 9, 19])
            self.assertEqual([(c['field'], c['before'], c['after']) for c in game['windows'][-1]['changes']],
                             [('kills', 2, 3), ('deaths', 3, 4)])
            self.assertEqual(game['status']['kill'], 'not_covered')
            self.assertFalse(game['events'])
            self.assertIsNone(data['event_labels']['kill']['precision'])
            rows = list(csv.DictReader(io.StringIO(z.read('counters.csv').decode('utf-8-sig'))))
            self.assertEqual([float(r['record_seconds']) for r in rows], [4, 4, 9, 19, 19])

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
