"""Directory bits, lazy pages and optional navigation are kept separate."""
from base64 import b64decode
import gzip
import json
from pathlib import Path
import struct
import tempfile
import unittest

from tests.test_record_view import unpack
from tests.test_status_cli import status_sample
from vg.decoder_v2.record_inspection import Inspection, COMBAT_GROUPS, STATUS_GROUPS
from vg.decoder_v2.record_view import package, render


class StatusPackage(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name, 'synthetic.0.vgr')
        first, second = status_sample()
        self.path.write_bytes(first)
        self.path.with_name('synthetic.1.vgr').write_bytes(second)

    def test_flags_match_the_cli_and_links_never_enter_a_record_export(self):
        view = Inspection(self.path, status=True)
        for private in (False, True):
            data = package(view, raw=private)
            directory = gzip.decompress(b64decode(data['directory']))
            page = unpack(data['pages'][0])
            status = unpack(data['status'])
            self.assertEqual(status['first']['status-renewal'], 21)
            self.assertEqual(len(directory), len(page)*32)
            for i, item in enumerate(page):
                row = view.row(i, raw=private)
                self.assertEqual(item[4], row.get('status_evidence'))
                self.assertNotIn('close', row.get('status_evidence', {}))
                flags = struct.unpack_from('<I', directory, i*32+28)[0]
                for bit, group in enumerate((*COMBAT_GROUPS, *STATUS_GROUPS), 1):
                    self.assertEqual(bool(flags & (1 << bit)), i in view.select(group=group))
            self.assertEqual(page[5][5]['close'], [21, 0])
            self.assertEqual(page[19][5]['prior'], [21, 0])
            self.assertEqual(page[5][5]['signal'], 9)
            self.assertEqual(page[6][5]['next'], 7)
            self.assertEqual(page[12][5]['later'], 13)
            self.assertEqual(page[7][5]['close'], [21, 1])
            self.assertEqual([k for k, _ in status['counts']], list(STATUS_GROUPS))
            for key, value in status['counts']:
                self.assertEqual(value, len(list(view.select(group=key))))
            if not private:
                self.assertNotIn('HIDDEN_LABEL', json.dumps(page))

    def test_only_v5_embeds_the_new_ui(self):
        old = Inspection(self.path, combat=True)
        self.assertNotIn('status', package(old))
        earlier = render(old)
        self.assertNotIn("el('button', '상태·출처')", earlier)
        self.assertNotIn('meta.status_evidence', earlier)
        self.assertNotIn('loadStatus(', earlier)
        body = render(Inspection(self.path, status=True))
        self.assertIn("el('button', '상태·출처')", body)
        self.assertNotIn('HIDDEN_LABEL', body)
        self.assertNotIn(self.path.name, body)
        self.assertNotIn('fetch(', body)
        self.assertNotIn('innerHTML', body)
