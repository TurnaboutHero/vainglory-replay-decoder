"""The v11 panel, group filters and exports share exact CLI rows."""
import base64
import gzip
import json
from pathlib import Path
import tempfile
import unittest

from tests import test_combat_cli
from tests.test_boundary_cli import layers
from tests.test_scale_evidence import base, expire, launch, reply, signal
from vg.analysis.boundary_evidence import BOUNDARY_GROUPS
from vg.decoder_v2.record_inspection import Inspection
from vg.decoder_v2.record_view import package, render


class BoundaryView(unittest.TestCase):
    call = test_combat_cli.CombatCli.call

    def setUp(self):
        box = tempfile.TemporaryDirectory()
        self.addCleanup(box.cleanup)
        self.path = Path(box.name, 'toy.0.vgr')
        for n, chunk in enumerate(layers()):
            self.path.with_name(f'toy.{n}.vgr').write_bytes(chunk)

    def test_new_panel_requires_explicit_flag(self):
        prior = Inspection(self.path, scales=True)
        self.assertNotIn('boundaries', package(prior))
        self.assertNotIn('boundaryPanel', render(prior))
        result = self.path.with_name('private.html')
        self.call('--boundary-evidence', '--format', 'html', '-o', result)
        body = result.read_text(encoding='utf-8')
        for term in ('boundaryPanel', '변화 근거', '발신 전', '고정 시점', '기록 초', '처치'):
            self.assertIn(term, body)
        for term in ('LOCAL_ONLY_', 'src="https://', 'eval(', str(self.path)):
            self.assertNotIn(term, body)

    def test_serialized_rows_and_filters_are_the_cli_projection(self):
        x = Inspection(self.path, boundaries=True)
        s = package(x)
        boundary = json.loads(gzip.decompress(base64.b64decode(s['boundaries'])))
        self.assertEqual(set(boundary['groups']), set(BOUNDARY_GROUPS))
        for k in BOUNDARY_GROUPS:
            self.assertEqual(boundary['groups'][k], list(x.select(group=k)))
        self.assertEqual(dict(boundary['rows']), x.boundaries.rows)
        for n, fields in boundary['rows']:
            self.assertEqual(x.row(n)['boundary_evidence'], fields)
        self.assertEqual(list(x.select(group='boundary-gain', opcodes=[0x041c])), [])
        self.assertTrue(list(x.select(group='boundary-pair', opcodes=[0x041c])))

    def test_stream_has_checkpoint_only_at_issuance(self):
        self.path = self.path.with_name('other.0.vgr')
        self.path.write_bytes(base() + launch(2.) + signal(2.1) + expire(2.25) + reply(2.5))
        dst = self.path.with_name('checked.jsonl.gz')
        self.call('--boundary-evidence', '--group', 'boundary-clock', '--format', 'jsonl', '-o', dst)
        text = gzip.decompress(dst.read_bytes()).decode('utf8')
        self.assertNotIn('LOCAL_ONLY_', text)
        self.assertIn('checkpoints', text)
        x = Inspection(self.path, boundaries=True)
        n, = x.select(group='boundary-clock')
        self.assertEqual(x.row(n)['boundary_evidence']['checkpoints'][0]['expected'], 30.)
        self.assertNotIn('result', x.row(n)['boundary_evidence'])
