"""Offline evidence pages retain exact projections without a raw default."""

import json
from pathlib import Path
import struct
import tempfile
import unittest
from base64 import b64decode
from gzip import decompress

from tests.test_native_inventory import packet, anchor
from tests.test_native_roster import roster
from tests.test_record_fields import hero
from vg.decoder_v2.record_inspection import Inspection
from vg.decoder_v2.record_view import package, render


def example(path):
    def profile(t, xp):
        p = bytearray(hero(progress=xp)[10:])
        struct.pack_into('>II', p, 0, 243, 42)
        p[15] = 1
        struct.pack_into('>fff', p, 18, 2.5, -0.0, -5)
        return (anchor(t, t) + roster(7, b'Hidden', time=t)
                + packet(t, 0x03f3, p))

    label = 3141592653
    path.write_bytes(profile(0, 5)
                     + packet(0, 0x043e, struct.pack('>II2xI8s', 7, 7, label, b'NoShare!'))
                     + packet(0, 0x0441, struct.pack('>II6x', 7, label))
                     + packet(0, 0x040e, struct.pack('>I26x', label))
                     + packet(0, 0x0410, struct.pack('>I18x', label)))
    path.with_name(path.name.replace('.0.vgr', '.1.vgr')).write_bytes(profile(1, 6))
    path.with_name(path.name.replace('.0.vgr', '.2.vgr')).write_bytes(profile(2, 6))


class EvidenceViewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name, 'view.0.vgr')
        example(self.path)

    def test_sparse_page_aliases_and_nonraw_data(self):
        x = Inspection(self.path, evidence=True)
        self.assertEqual(list(x.select(reference='B1')), [3, 4])
        self.assertEqual(list(x.select(group='linked')), [4, 6])
        self.assertEqual(list(x.select(group='drift')), [9, 12])
        self.assertEqual(x.row(12)['interval']['equal'], [True] * 3)
        self.assertIsNone(x.row(12, snapshot=True)['level_after']['P1']['candidate'])
        for raw in [False, True]:
            d = package(x, raw=raw)
            dir_bytes = decompress(b64decode(d['directory']))
            self.assertEqual(len(dir_bytes), len(x.book) * 24)
            values = json.loads(decompress(b64decode(d['pages'][0])))
            columns = json.loads(decompress(b64decode(d['research'])))
            self.assertEqual(columns['vectors']['P1'][1], [9, [2.5, 0, -5]])
            self.assertEqual(dict(columns['intervals'])[12]['source'], 9)
            for n, (row, link) in enumerate(values):
                record = x.row(n, raw=raw)
                self.assertEqual(link, record.get('link'))
                self.assertEqual(row[0] if raw else row, x.values(n))
                if raw:
                    self.assertEqual(row[1], record['wire_hex'])
                else:
                    for private in ('Hidden', '3141592653', 'NoShare!', 'view.0.vgr'):
                        self.assertNotIn(private, json.dumps([row, d['meta'], columns, d['refs']]))
                a, b, c, flag = struct.unpack_from('<IIII', dir_bytes, n * 24 + 8)
                self.assertEqual([d['refs'][i] for i in (a, b, c) if i],
                                 [v for v in x.values(n) if isinstance(v, str)])
                self.assertEqual(flag, int(n in (4, 6)))
        self.assertNotIn('research', package(Inspection(self.path)))

    def test_invalid_clock_keeps_wire_fields_but_no_links_or_samples(self):
        self.path.with_name('view.1.vgr').write_bytes(anchor(1, 100))
        self.path.with_name('view.2.vgr').write_bytes(anchor(2, 1))
        x = Inspection(self.path, evidence=True)
        self.assertFalse(x.book.clock.valid)
        self.assertTrue(x.row(4)['fields'])
        self.assertFalse(list(x.select(group='linked')))
        self.assertFalse(x.row(4, snapshot=True)['vector_samples'])
        self.assertNotIn('unsafe-inline', render(x))
