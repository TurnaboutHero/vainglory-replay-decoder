from contextlib import redirect_stderr, redirect_stdout
import gzip
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tests.test_native_inventory import anchor, packet
from tests.test_native_stats import attribute
from tests.test_player_state_service import recording
from vg.decoder_v2.inspect_records import main


class InspectorCliTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.path = self.base / 'private.0.vgr'
        self.data = recording() + packet(1, 0xffff, b'OPAQUE') + attribute(2, 2) + attribute(2, 3, mode=1)
        self.path.write_bytes(self.data)

    def run_cli(self, *args, error=False):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            try:
                result = main([str(self.path), *map(str, args)])
            except SystemExit as exc:
                result = exc.code
        self.assertEqual(result, 2 if error else 0, err.getvalue())
        if error:
            self.assertNotIn(str(self.path), err.getvalue())
            self.assertFalse(out.getvalue())
        if out.getvalue():
            return json.loads(out.getvalue())

    def test_positions_and_filters_have_stable_keys(self):
        self.assertEqual(self.run_cli()['coverage']['records'], 6)
        picked = self.run_cli('--record', 4)['rows'][0]
        self.assertEqual(picked, self.run_cli('--section', 0, '--offset', picked['offset'])['rows'][0])
        self.assertEqual(picked['after']['P1']['kills']['value'], 3)
        self.assertEqual(picked['before']['P1']['kills']['value'], 1)
        self.assertEqual([r['seq'] for r in self.run_cli('--tick', 2)['rows']], [4, 5])
        self.assertEqual(self.run_cli('--ref', 'P1', '--group', 'unchanged')['rows'][0]['seq'], 5)
        self.assertEqual(self.run_cli('--limit', 1, '--opcode', '0x041c')['next_record'], 5)
        self.assertEqual([v['seq'] for v in self.run_cli('--index', 41)['rows']], [4, 5])
        self.assertEqual([v['seq'] for v in self.run_cli('--state-field', 'kills', '--ref', 'P1',
                                                         '--group', 'unchanged')['rows']], [5])
        self.assertEqual(self.run_cli('--state-field', 'items', '--group', 'unchanged')['rows'], [])
        name = next(v['reference_family'] for v in self.run_cli()['variants'] if v['opcode'] == 0x041c)
        self.assertEqual([v['seq'] for v in self.run_cli('--family', name)['rows']], [4, 5])
        self.assertEqual(self.run_cli('--group', 'opaque', '--payload-length', 6)['rows'][0]['seq'], 3)
        for arg, n in (('--record-time', 2), ('--projected-time', 102)):
            self.assertEqual(self.run_cli(arg, n)['rows'][0]['seq'], 5)

    def test_zero_delta_is_searchable_without_refreshing_the_prior_assignment(self):
        self.path.write_bytes(self.data + attribute(2, 0))
        self.assertEqual([v['seq'] for v in self.run_cli('--index', 41)['rows']], [4, 5, 6])
        self.assertEqual([v['seq'] for v in self.run_cli('--group', 'unchanged')['rows']], [5])
        row = self.run_cli('--record', 6)['rows'][0]
        self.assertEqual(row['after']['P1']['kills']['source'], 5)
        self.assertFalse(row['after']['P1']['kills']['fresh'])
        self.assertEqual(row['writes'], [])

    def test_partial_time_and_projection_reversals_abstain(self):
        self.path.write_bytes(anchor(0, 0) + packet(2, 1))
        (self.base / 'private.1.vgr').write_bytes(anchor(2, 1.75) + packet(10, 1))
        self.run_cli('--projected-time', 1.8, error=True)
        self.run_cli('--record-time', 6, error=True)
        self.run_cli('--record-time', 'nan', error=True)
        self.assertEqual(self.run_cli('--record-time', 2)['rows'][0]['seq'], 2)
        (self.base / 'private.1.vgr').write_bytes(anchor(2, 20))
        self.run_cli('--projected-time', 2, error=True)
        self.assertIsNone(self.run_cli('--record-time', 2)['rows'][0]['projected_time'])

    def test_complete_stream_roundtrips_sections_including_unframed_tail(self):
        more = packet(3, 0xeeff) + b'broken'
        (self.base / 'private.2.vgr').write_bytes(more)
        target = self.base / 'out.jsonl.gz'
        self.run_cli('--format', 'jsonl', '--raw', '-o', target)
        with gzip.open(target, 'rt') as file:
            head, *rows = map(json.loads, file)
        self.assertEqual(head['missing_sections'], [[1, 1]])
        self.assertEqual(head['coverage']['unframed'], 6)
        self.assertEqual(rows[-1]['type'], 'unframed')
        self.assertEqual(b''.join(bytes.fromhex(r.get('wire_hex') or r['tail_hex']) for r in rows),
                         self.data + more)
        redacted = self.base / 'subset.jsonl'
        self.run_cli('--format', 'jsonl', '--opcode', '0xffff', '-o', redacted)
        text = redacted.read_text()
        self.assertEqual(len(text.splitlines()), 2)
        for hidden in ('wire_hex', 'tail_hex', 'OPAQUE', 'Same', 'private.0', head['recording']):
            self.assertNotIn(hidden, text)
        self.assertEqual(self.path.read_bytes(), self.data)

    def test_invalid_selections_and_publication_preserve_inputs_and_existing_files(self):
        for args in [('--record', -1), ('--record', 999), ('--offset', 0), ('--section', 0, '--offset', 1),
                     ('--record', 0, '--raw'), ('--format', 'jsonl'), ('--limit', 0),
                     ('--opcode', 0x10000), ('--format', 'summary', '--tick', 0)]:
            self.run_cli(*args, error=True)
        kept = self.base / 'keep.json'
        kept.write_bytes(b'KEEP')
        for target in (self.path, self.base / 'private.1.vgr', self.base / 'other.vgr', kept):
            self.run_cli('-o', target, error=True)
        self.assertEqual(kept.read_bytes(), b'KEEP')
        pending = self.base / 'out.jsonl'
        with patch('vg.decoder_v2.inspect_records.os.link', side_effect=OSError):
            self.run_cli('--format', 'jsonl', '-o', pending, error=True)
        self.assertEqual(set(self.base.iterdir()), {kept, self.path})
        self.assertEqual(self.path.read_bytes(), self.data)
