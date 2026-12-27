"""Exercise the opt-in entry point and private file export path."""

import contextlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from tests.test_packed_sections import block
from tests.test_wire_candidates import move, status, update
from tests.test_wire_links import unit
from vg.decoder_v2.inspect_records import main


class EvidenceCLI(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name, 'private.0.vgr')
        self.a = (block() + unit(0, 59, 32) + move(1, 32, 1, 9) + status(2, 59, 7, 90123456)
                  + update(3, 59, 90123456))
        self.b = block(4) + unit(4, 59, 32, repeat=True) + move(4, 32, 1, 9, False)
        self.path.write_bytes(self.a + self.b)

    def run_entry(self, *args):
        return subprocess.run([sys.executable, '-B', '-m', 'vg.decoder_v2.inspect_records',
                               str(self.path), *map(str, args)], capture_output=True)

    def test_versioned_combined_view_stable_coordinates_and_filter(self):
        args = ['--packed', '--field-evidence']
        p = self.run_entry(*args, '--group', 'linked', '--snapshot')
        self.assertEqual(p.returncode, 0, p.stderr)
        result = json.loads(p.stdout)
        self.assertEqual(result['schema_version'], 'decoder_v2.record_inspection.v2')
        rows = result['rows']
        self.assertEqual([v['link']['status'] for v in rows], ['unique_tag', 'status_prefix', 'echo_pair'])
        self.assertEqual(rows[2]['link']['comparison'], rows[0]['seq'])
        self.assertEqual(rows[2]['file_offset'], len(self.a + self.b) - 19)
        dest = self.path.with_name('selected.jsonl')
        out = self.run_entry(*args, '--format', 'jsonl', '--group', 'linked', '--snapshot', '-o', dest)
        self.assertEqual(out.returncode, 0, out.stderr)
        head, *body = map(json.loads, dest.read_bytes().splitlines())
        self.assertEqual(body, rows)
        self.assertEqual(head['packed']['section_offsets'], [0, len(self.a)])
        for secret in (b'private.0.vgr', b'Example', b'90123456', b'secret', b'wire_hex'):
            self.assertNotIn(secret, dest.read_bytes())
        self.assertEqual(self.path.read_bytes(), self.a + self.b)

    def test_explicit_mode_invalid_combinations_and_malformed_tail(self):
        for args in (['--group', 'turret'], ['--group', 'linked'], ['--file-offset', '0'],
                     ['--packed', '--section', '0', '--file-offset', '0']):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                main([str(self.path), *args])
        self.path.write_bytes(self.a + self.b + b'bad')
        p = self.run_entry('--packed')
        self.assertEqual(p.returncode, 2)
        self.assertNotIn(b'private', p.stderr)
        result = json.loads(self.run_entry('--field-evidence').stdout)
        self.assertEqual(result['framing_issues'][0]['length'], 3)
        self.assertIsNone(result['wire_checks'])
