"""Offline, owner-only exports. No raw review metadata or paths in the UI."""

from contextlib import redirect_stderr, redirect_stdout
import base64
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
from vg.decoder_v2.history_db import main
from vg.decoder_v2.history_ingest import ingest


class HeroExportTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.db = self.root / 'owner.db'
        self.hostile = '</script><img src=x onerror=alert(7)>'
        a, self.obs = fixture(self.root, 'private-recording', label=self.hostile)
        self.obs['version'] = dict(value='2.9', source='explicit_label')
        ingest(self.db, [a], private_names=True, observations=labels(self.root, self.obs),
               screens=self.root / 'screens')

    def report(self, path, *args, expected=0):
        original = self.db.read_bytes()
        with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
            code = main(['heroes', '--db', str(self.db), '--format', path.suffix[1:], '-o', str(path), *args])
        self.assertEqual(code, expected, err.getvalue())
        for secret in (str(self.root), self.hostile, self.obs['replay_scope']):
            self.assertNotIn(secret, out.getvalue() + err.getvalue())
        self.assertEqual(original, self.db.read_bytes())
        return json.loads(out.getvalue() if not code else err.getvalue())

    def test_alias_default_and_no_clobber(self):
        dest = self.root / 'view.json'
        self.assertEqual(self.report(dest)['name_mode'], 'aliases')
        data = json.loads(dest.read_bytes())
        self.assertEqual(data['schema_version'], 'decoder_v2.hero_observations.v1')
        for secret in (self.hostile, 'private-recording', self.obs['screen_sha256'], self.obs['replay_scope']):
            self.assertNotIn(secret, dest.read_text(encoding='utf8'))
        self.assertEqual(self.report(dest, '--private-names', expected=2)['error'], 'new_output_required')
        self.assertEqual(json.loads(dest.read_bytes()), data)

    def test_bound_label_is_opt_in_and_does_not_leave_a_scope_or_hash(self):
        proof = {k: self.obs[k] for k in ('replay_scope', 'screen_sha256')}
        proof.update(patch='2.9', source='visible_patch_on_paired_screen')
        path = self.root / 'proof.json'
        path.write_text(json.dumps(dict(schema_version='vg.history-patches.v1', patches=[proof])))
        dest = self.root / 'view.json'
        self.report(dest, '--private-names', '--patch-evidence', str(path))
        data = json.loads(dest.read_bytes())
        self.assertEqual(data['cohorts'][0]['patch'], '2.9')
        self.assertEqual(data['history']['games'][0]['players'][0]['display_name'], self.hostile)
        self.assertNotIn(proof['screen_sha256'], dest.read_text(encoding='utf8'))
        self.assertNotIn(proof['replay_scope'], dest.read_text(encoding='utf8'))

    def test_bad_proof_refused_before_publication(self):
        path = self.root / 'bad.json'
        dest = self.root / 'view.json'
        for body in ('[]', '{"schema_version":1,"schema_version":1}', 'not-json',
                     '{"schema_version":"vg.history-patches.v1","patches":[42]}'):
            path.write_text(body)
            self.report(dest, '--patch-evidence', str(path), expected=2)
            self.assertFalse(dest.exists())

    def check_view(self, raw, expected):
        self.assertNotIn(self.hostile, raw)
        page = Page(raw)
        heroes, history, pages, script = page.scripts
        obj = json.loads(heroes)
        if isinstance(obj, str):
            obj = json.loads(gzip.decompress(base64.b64decode(obj)))
        self.assertEqual(dict(obj, history=json.loads(history)), expected)
        self.assertNotIn('<', heroes + history + pages)
        for bad in ('innerHTML', 'document.write', 'eval(', 'fetch(', 'localStorage', 'XMLHttpRequest'):
            self.assertNotIn(bad, script)
        for tag, attrs in page.tags:
            self.assertNotIn('src', attrs)
            self.assertNotIn(tag, ('base', 'img', 'form', 'iframe'))
            self.assertTrue(attrs.get('href', '#').startswith('#'))
            self.assertFalse(any(k.startswith('on') for k in attrs))
        csp = next(a['content'] for t, a in page.tags if a.get('http-equiv') == 'Content-Security-Policy')
        self.assertIn("default-src 'none'", csp)
        self.assertIn("script-src 'sha256-" + base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
                      + "'", csp)
        self.assertNotIn('unsafe-', csp)

    def test_three_exports_one_contract_and_only_eligible_timelines(self):
        for fmt in ('json', 'html', 'zip'):
            self.report(self.root / ('proof.' + fmt), '--private-names')
        data = json.loads((self.root / 'proof.json').read_bytes())
        self.check_view((self.root / 'proof.html').read_text(encoding='utf8'), data)
        with ZipFile(self.root / 'proof.zip') as z:
            self.assertEqual(z.namelist(), ['index.html', 'history.json', 'heroes.json', 'matches/M001.html',
                                            'SHA256SUMS.txt'])
            self.assertEqual(json.loads(z.read('heroes.json')), data)
            self.assertEqual(json.loads(z.read('history.json')), data['history'])
            self.check_view(z.read('index.html').decode(), data)
            self.assertNotIn(self.hostile, z.read('matches/M001.html').decode())
            checks = z.read('SHA256SUMS.txt').decode().splitlines()
            self.assertEqual(len(checks), len(z.namelist()) - 1)
            for line in checks:
                digest, key = line.split('  ')
                self.assertEqual(hashlib.sha256(z.read(key)).hexdigest(), digest)
