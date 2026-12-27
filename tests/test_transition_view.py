"""Cross-check browser search bits, page payloads and old opt-in profiles."""
from base64 import b64decode
import gzip
import json
from pathlib import Path
import struct
import tempfile
import unittest

from tests.test_record_view import unpack
from tests.test_transition_cli import transition_sample
from vg.decoder_v2.record_inspection import Inspection, COMBAT_GROUPS, STATUS_GROUPS, TRANSITION_GROUPS
from vg.decoder_v2.record_view import package, render


class TransitionView(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name, 'synthetic.0.vgr')
        a, b = transition_sample(True)
        self.path.write_bytes(a)
        self.path.with_name('synthetic.1.vgr').write_bytes(b)

    def test_all_32_flags_and_exact_transitions_share_the_cli_selector(self):
        x = Inspection(self.path, transitions=True)
        for raw in (False, True):
            doc = package(x, raw=raw)
            directory = gzip.decompress(b64decode(doc['directory']))
            status = unpack(doc['status'])
            rows = unpack(doc['pages'][0])
            self.assertEqual(len(directory), len(rows) * 32)
            for group in TRANSITION_GROUPS:
                self.assertEqual(status['first'][group], len(rows) - 1)
                self.assertEqual(dict(status['counts'])[group], 1)
            for n, item in enumerate(rows):
                word, = struct.unpack_from('<I', directory, n * 32 + 28)
                for bit, g in enumerate((*COMBAT_GROUPS, *STATUS_GROUPS, *TRANSITION_GROUPS), 1):
                    self.assertEqual(bool(word & (1 << bit)), n in x.select(group=g), g)
                self.assertEqual(item[6] if len(item) > 6 else None,
                                 x.row(n, raw=raw).get('transition_evidence'))
            self.assertTrue(word & (1 << 31))
            if not raw:
                self.assertNotIn('HIDDEN_LABEL', json.dumps(rows))

    def test_render_omits_extension_in_v5_and_embeds_no_external_scripts(self):
        prior = render(Inspection(self.path, status=True))
        new = render(Inspection(self.path, transitions=True))
        for part in ('showTransition(', 'timer-peer', 'transition_evidence', 'transition-comparison'):
            self.assertNotIn(part, prior)
            self.assertIn(part, new)
        for part in (self.path.name, 'HIDDEN_LABEL', 'fetch(', 'innerHTML', '<script src'):
            self.assertNotIn(part, new)
