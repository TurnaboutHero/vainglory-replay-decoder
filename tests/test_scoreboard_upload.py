"""The upload transport carries one memory-only family, never server paths."""
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from tests.test_scoreboard_summary import end, section
from vg.scoreboard import upload
from vg.scoreboard.summary import MAX_BYTES, MAX_FILES, Refusal


def envelope(manifest, raw=b''):
    info = json.dumps(manifest, ensure_ascii=True).encode('ascii')
    return struct.pack('>I', len(info)) + info + raw


def pack(files, seconds=None, names=False):
    return envelope([seconds, names, [[name, len(data)] for name, data in files]],
                    b''.join(data for _, data in files))


class UploadTests(unittest.TestCase):
    def rejected(self, body, reason='input'):
        with self.assertRaises(Refusal) as raised:
            upload.unpack(body)
        self.assertEqual(str(raised.exception), reason)

    def test_numeric_order_opaque_bytes_unicode_and_single_file(self):
        parts = [bytes([i, 0, 10, 13, 255]) for i in range(12)]
        files = [(f'별과 달.경기.{i}.VGR', data) for i, data in enumerate(parts)]
        self.assertEqual(upload.unpack(pack(files[::-1], 123, True)), (parts, 123, True, True))
        self.assertEqual(upload.unpack(pack([('one.vgr', b'x')])), ([b'x'], None, False, False))
        self.assertEqual(upload.unpack(pack([('one.0.vgr', b'x')])), ([b'x'], None, False, True))

    def test_invalid_json_shapes_and_lengths_never_select_a_recording(self):
        deep = b'[' * 4096
        for body in (b'', b'\0\0\0\0', b'\0\0\0\1\xff', b'\0\0\0\1{', b'\0\0\0\2[]',
                     struct.pack('>I', len(deep)) + deep, b'\0\0\0\3NaN',
                     struct.pack('>I', upload.MAX_MANIFEST + 1)):
            self.rejected(body)
        for f in (None, 'a.vgr', {}, [[]], [1], [['a.vgr']], [[1, 1]], [['a.vgr', True]],
                  [['a.vgr', -1]], [['a.vgr', 1.0]], [['a.vgr', 2]], [['a.vgr', 1, 2]]):
            self.rejected(envelope([None, False, f], b'a'))
        self.rejected(envelope([None, 1, [['a.vgr', 1]]], b'a'))
        self.rejected(pack([('a.vgr', b'a')]) + b'!')
        self.rejected(pack([('a.vgr', b'a')], True), 'time')
        self.rejected(pack([('a.vgr', b'a')], 60000), 'time')

    def test_bytes_and_count_caps_are_inclusive(self):
        self.rejected(pack([]), 'limit')
        self.rejected(pack([('a.vgr', b'')]), 'malformed')
        self.rejected(envelope([None, False, [['a.vgr', MAX_BYTES + 1]]]), 'limit')
        fs = [(f'a.{i}.vgr', b'x') for i in range(MAX_FILES + 1)]
        self.assertEqual(len(upload.unpack(pack(fs[:-1]))[0]), MAX_FILES)
        self.rejected(pack(fs), 'limit')
        with patch.object(upload, 'MAX_BYTES', 2):
            self.assertEqual(upload.unpack(pack([('test.vgr', b'12')]))[0], [b'12'])
            self.rejected(pack(fs[:3]), 'limit')

    def test_basenames_only_no_normalized_path_or_suffix_confusion(self):
        for name in ('../x.vgr', 'x/y.vgr', r'C:\x.vgr', r'\\local\share\x.vgr',
                     '/a.0.vgr', '.hidden.vgr', 'NUL.1.vgr', 'aux.vgr', 'COM1.0.vgr',
                     'a.00.vgr', 'a.٢.vgr', 'a.１２.vgr', 'a.000.vgr', 'a..vgr',
                     'a/.vgr', '\ud800.vgr', 'a／b.vgr', 'b\nc.vgr', 'a\u202eb.vgr',
                     'a.1.vgr.exe', ' x.vgr', 'a\x00.vgr', 'a:<b>.vgr', '가' * 88 + '.vgr',
                     'evil?.vgr', 'a.0.VGℛ', 'a.0.vgr '):
            with self.subTest(ascii=ascii(name)):
                self.rejected(pack([(name, b'a')]), 'filename')

    def test_one_family_starting_at_zero(self):
        for reason, names in [
            ('mixed', ['A.0.vgr', 'a.1.vgr']),
            ('mixed', ['x.vgr', 'x.0.vgr']),
            ('mixed', ['x.vgr', 'y.vgr']),
            ('duplicate', ['x.0.vgr', 'x.0.VGR']),
            ('sequence', ['x.1.vgr']),
            ('sequence', ['x.0.vgr', 'x.2.vgr']),
        ]:
            self.rejected(pack([(n, bytes([i])) for i, n in enumerate(names)]), reason)

    def test_installed_worker_protocol_does_not_store_files_or_leak_names(self):
        first = section(name=b'Private Alias')
        last = section(1, name=b'Private Alias') + end()
        with tempfile.TemporaryDirectory() as directory, patch.dict('os.environ', {
                'TMPDIR': directory, 'TEMP': directory, 'TMP': directory}):
            result = upload.decode(pack([('source.1.vgr', last), ('source.0.vgr', first)]))
            self.assertTrue(result['numbered'])
            self.assertEqual(result['ending'], 'request')
            self.assertNotIn('Private Alias', json.dumps(result))
            self.assertNotIn('source', json.dumps(result))
            display = upload.decode(pack([('one.vgr', first)], names=True))
            self.assertEqual(display['teams'][0]['players'][0]['name'], 'Private Alias')
            self.assertFalse(display['numbered'])
            self.assertEqual(list(Path(directory).iterdir()), [])
        with self.assertRaisesRegex(Refusal, '^malformed$'):
            upload.decode(pack([('private.vgr', b'Private Alias')]))

    def test_worker_limits_and_failures_are_public_reason_codes(self):
        from subprocess import CompletedProcess, TimeoutExpired
        with patch('subprocess.run', side_effect=TimeoutExpired('local', 1)):
            with self.assertRaisesRegex(Refusal, '^timeout$'):
                upload.decode(b'x')
        for failure in (CompletedProcess([], 1, b'private crash'),
                        CompletedProcess([], 0, b'bad output'),
                        CompletedProcess([], 0, b'{"error":"private path"}')):
            with patch('subprocess.run', return_value=failure):
                with self.assertRaisesRegex(Refusal, '^worker$'):
                    upload.decode(b'x')
