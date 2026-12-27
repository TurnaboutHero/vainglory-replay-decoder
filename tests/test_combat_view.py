"""Offline v4 package agreement, including five disjoint aliases."""
from base64 import b64decode
import gzip
import json
from pathlib import Path
import struct
import tempfile
import unittest

from tests.test_combat_cli import sample
from tests.test_combat_evidence import player, signed, close
from tests.test_native_roster import anchor
from tests.test_record_view import unpack
from vg.decoder_v2.record_inspection import COMBAT_GROUPS, Inspection
from vg.decoder_v2.record_view import package, render


class CombatPackage(unittest.TestCase):
    def inspect(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        a, b = sample()
        path = Path(folder.name, 'synthetic.0.vgr')
        path.write_bytes(a)
        path.with_name('synthetic.1.vgr').write_bytes(b[:-(len(close(2.5)))] + signed(2, -1) + close(2.5))
        path.with_name('synthetic.2.vgr').write_bytes(anchor(3, 103) + player(3, hp=2) + close(3.5))
        return Inspection(path, combat=True)

    def test_wire_pages_flags_references_and_timing_equal_cli(self):
        x = self.inspect()
        for raw in (False, True):
            data = package(x, raw=raw)
            directory = gzip.decompress(b64decode(data['directory']))
            values = unpack(data['pages'][0])
            extra = unpack(data['combat'])
            self.assertEqual(extra['first'], 10)
            self.assertEqual(extra['checks'], {'9': 10})
            self.assertEqual(len(list(x.select(group='timing-distinct'))), 1)
            for i in x.select():
                row = x.row(i, snapshot=True, raw=raw)
                val, link, combat, phase = values[i]
                self.assertEqual(combat, row.get('combat'))
                self.assertEqual(phase, row.get('pool_timing'))
                code, bits, *refs, flags = struct.unpack_from('<8I', directory, 32*i)
                self.assertEqual(code, row['variant'])
                self.assertEqual(bits, row['timestamp_bits'])
                self.assertEqual([data['refs'][j] for j in refs if j],
                                 [f['value'] for f in row['fields'] if isinstance(f['value'], str)])
                self.assertEqual(bool(flags & 1), i in x.select(group='linked'))
                for bit, key in enumerate(COMBAT_GROUPS, 1):
                    self.assertEqual(bool(flags & (1 << bit)), i in x.select(group=key))
            self.assertNotIn('HIDDEN_LABEL', json.dumps(extra))
            for key, count in extra['counts']:
                self.assertEqual(count, len(list(x.select(group=key))))

    def test_no_remote_sources_or_sensitive_data(self):
        x = self.inspect()
        html = render(x)
        for token in ['HIDDEN_LABEL', x.book.scope, 'unsafe-inline', '.innerHTML', 'fetch(']:
            self.assertNotIn(token, html)
        self.assertIn("default-src 'none'", html)
        self.assertIn('전투 검증', html)
        self.assertIn('킬 귀속', html)
