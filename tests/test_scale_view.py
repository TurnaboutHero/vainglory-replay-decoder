"""The packaged index is the CLI projection; private bytes stay opt-in."""
import base64
import gzip
import json
from pathlib import Path
import tempfile
import unittest

from tests.test_scale_evidence import illustration
from tests import test_combat_cli
from vg.analysis.scale_evidence import SCALE_GROUPS
from vg.decoder_v2.record_inspection import Inspection
from vg.decoder_v2.record_view import package, render


class ScaleView(unittest.TestCase):
    call = test_combat_cli.CombatCli.call

    def setUp(self):
        box = tempfile.TemporaryDirectory()
        self.addCleanup(box.cleanup)
        self.path = Path(box.name, 'sample.0.vgr')
        self.path.write_bytes(illustration())

    def test_sparse_groups_and_browser_rows_are_the_cli_rows(self):
        x = Inspection(self.path, scales=True)
        payload = package(x)
        self.assertIn('scales', payload.keys())
        data = json.loads(gzip.decompress(base64.b64decode(payload['scales'])))
        self.assertEqual(set(data['groups']), set(SCALE_GROUPS))
        for key, entries in data['groups'].items():
            self.assertEqual(entries, list(x.select(group=key)))
        stream = dict(data['rows'])
        self.assertEqual(stream, x.scales.rows)
        for n, v in stream.items():
            self.assertEqual(v, x.row(n)['scale_evidence'])

    def test_local_html_keeps_private_projection_and_prior_ui_separate(self):
        old = Inspection(self.path, encounters=True)
        self.assertNotIn('scales', package(old))
        self.assertNotIn('scalePanel', render(old))
        out = self.path.with_name('new.html')
        self.call('--scale-evidence', '--format', 'html', '-o', out)
        html = out.read_text(encoding='utf8')
        for phrase in ('입력 비교', 'scalePanel', '수신 불일치', '시점 진단', '다른 수신자'):
            self.assertIn(phrase, html)
        for phrase in ('LOCAL_ONLY_', str(self.path), 'src="https://', 'eval('):
            self.assertNotIn(phrase, html)
        self.assertEqual(html, render(Inspection(self.path, scales=True)))
