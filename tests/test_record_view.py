"""Offline HTML data contract, including opaque rows spanning page edges."""

from base64 import b64decode
import gzip
import json
from pathlib import Path
import re
import struct
import tempfile
import unittest

from tests.test_native_inventory import packet
from tests.test_native_stats import resource
from tests.test_player_state_service import recording
from vg.decoder_v2.record_inspection import Inspection
from vg.decoder_v2.record_view import PAGE, package, render
from vg.decoder_v2.timeline_view import _digest


def unpack(item):
    return json.loads(gzip.decompress(b64decode(item)))


class RecordViewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name, 'hidden.0.vgr')

    def test_compact_pages_can_address_every_exact_record_and_only_opt_in_exposes_bytes(self):
        self.path.write_bytes(recording(actor=7822035) + packet(1, 0xeeee, b'private') * PAGE
                              + resource(1, 4, 6, entity=7822035))
        x = Inspection(self.path)
        for raw in [True, False]:
            data = package(x, raw=raw)
            binary = gzip.decompress(b64decode(data['directory']))
            pages = [unpack(p) for p in data['pages']]
            self.assertEqual(len(pages), 2)
            for n in x.select():
                row = x.row(n)
                variant, bits, a, b = struct.unpack_from('<IIII', binary, 16 * n)
                self.assertEqual((variant, bits), (row['variant'], row['timestamp_bits']))
                value = pages[n // PAGE][n % PAGE]
                values = value[0] if raw else value
                self.assertEqual(values, [f['value'] for f in row['fields']])
                self.assertEqual([data['refs'][i] for i in (a, b) if i],
                                 [v for v in values if type(v) is str])
                if raw:
                    self.assertEqual(bytes.fromhex(value[1]), x.book.wire(n))
            self.assertEqual(unpack(data['columns']), x.state.fields.columns)
            self.assertEqual(unpack(data['spawns']), x.spawns)
            if not raw:
                for hidden in ['7822035', 'private'.encode().hex(), 'hidden.0', x.book.scope]:
                    self.assertNotIn(hidden, json.dumps([data['meta'], pages, data['refs']]))
                self.assertIn('P1', data['refs'])

    def test_render_only_embeds_inert_data_and_hashed_code(self):
        self.path.write_bytes(recording())
        x = Inspection(self.path)
        injected = '</script><script>globalThis.compromised = true</script>'
        x.state.profiles[0]['hero'] = injected
        html = render(x)
        self.assertNotIn(injected, html)
        self.assertIn("default-src 'none'", html)
        self.assertNotIn('unsafe-inline', html)
        self.assertNotIn('.innerHTML', html)
        for tag in ['script', 'style']:
            body, = re.findall('<' + tag + '>(.*?)</' + tag + '>', html, re.DOTALL)
            self.assertIn('sha256-' + _digest(body), html)
        encoded = re.search('<script id="dataset" type="application/json">(.*?)</script>', html)[1]
        self.assertEqual(json.loads(encoded)['meta']['players'][0]['hero'], injected)

    def test_private_tails_big_section_numbers_and_empty_input(self):
        self.path.touch()
        high = 2**64 - 1
        self.path.with_name(f'hidden.{high}.vgr').write_bytes(packet(0, 0) + b'tail')
        x = Inspection(self.path)
        result = package(x)
        self.assertEqual(result['tails'], {})
        self.assertEqual(result['meta']['sections'][1]['number'], str(high))
        self.assertEqual(result['meta']['missing_sections'], [['1', str(high - 1)]])
        self.assertEqual(unpack(package(x, raw=True)['tails'][str(high)]), b'tail'.hex())
        self.assertEqual(x.book.issues[0]['section'], 0)
