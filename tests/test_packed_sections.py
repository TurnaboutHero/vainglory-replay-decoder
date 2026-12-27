"""The two views address the same bytes. All sources here are synthetic."""

import contextlib
import io
import json
from pathlib import Path
import struct
import tempfile
import unittest

from tests.test_native_roster import packet, roster, spawn
from vg.decoder_v2.inspect_records import main
from vg.decoder_v2.record_inspection import Inspection


def block(time=0, *, players=6, mode=b'HF_Ranked', name=b'Example', game=None, side=1,
          missing=False, actor=77, initial=None):
    first = time == 0 if initial is None else initial
    actors = [actor] + list(range(1, players))
    label = b'*GameMode_' + mode + b'*'
    anchor = packet(0x046f, struct.pack('>64sfB', label, time if game is None else game, 0), time)

    def player(a, extra=0):
        return roster(a, name, team=side if a == actor else 1 + int(a > players // 2 - 1),
                      extra=extra, time=time)

    data = b''.join(map(player, actors)) + packet(0x03e9, bytes(101), time) + anchor
    if first:
        data += packet(0x0470, b'\1', time) + b''.join(player(a, 6) for a in actors)
    data += b''.join(spawn(a, extra=4 if first else 0, time=time)
                     for a in (actors[:-1] if missing else actors))
    return data


class PackedTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name, 'local.0.vgr')
        self.parts = (block() + packet(0xeeee, b'abc', 4), block(4) + packet(0x03f1, bytes(6), 5))
        self.path.write_bytes(b''.join(self.parts))

    def call(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = main([str(self.path), '--packed', *args])
        self.assertEqual(err.getvalue(), '')
        self.assertEqual(status, 0)
        return json.loads(out.getvalue())

    def test_real_file_coordinates_roundtrip_and_numbered_equivalence(self):
        self.assertFalse(Inspection(self.path).book.clock.valid)
        x = Inspection(self.path, packed=True)
        archive = self.path.read_bytes()
        second = len(self.parts[0])
        self.assertEqual(x.summary()['packed']['section_offsets'], [0, second])
        self.assertEqual(x.summary()['packed']['end_requests'], 1)
        self.assertIsNone(x.summary()['duration_seconds'])
        self.assertTrue(x.book.clock.valid)
        self.assertEqual(len(x.state.profiles), 6)
        other = self.path.with_name('numbered.0.vgr')
        other.write_bytes(self.parts[0])
        other.with_name('numbered.1.vgr').write_bytes(self.parts[1])
        y = Inspection(other)
        self.assertEqual(x.book.scope, y.book.scope)
        self.assertEqual(x.summary()['coverage'], y.summary()['coverage'])
        for seq in range(len(x.book)):
            row = x.row(seq, snapshot=True)
            pos = row.pop('file_offset')
            self.assertEqual(row, y.row(seq, snapshot=True))
            self.assertEqual(x.locate_file(pos), seq)
            self.assertEqual(x.book.wire(seq), archive[pos:pos + row['length']])
        for offset in (-1, second - 1, second + 1, len(archive)):
            with self.assertRaises(KeyError):
                x.locate_file(offset)
        row = self.call('--file-offset', str(second))['rows'][0]
        self.assertEqual((row['section'], row['index'], row['offset'], row['file_offset']), (1, 0, 0, second))
        self.assertEqual(row['tick'], x.book.position(row['seq'] - 1).tick + 1)
        self.assertEqual(self.path.read_bytes(), archive)

    def test_no_sibling_join_or_multiple_initializations(self):
        self.path.with_name('local.1.vgr').write_bytes(block(5))
        with self.assertRaisesRegex(ValueError, 'single'):
            Inspection(self.path, packed=True)

    def test_incomplete_or_mixed_headers_never_supply_state(self):
        first, second = self.parts
        for i, data in enumerate((
                b'', block(), first + block(3), first + block(10), first + block(4, game=10),
                first + block(4, initial=True), first + block(4, mode=b'HF_Other'),
                first + block(4, name=b'Changed'), first + block(4, side=2),
                first + block(4, actor=88), first + block(4, actor=1),
                first + block(4, players=4), first + block(4, missing=True),
                first + block(4, mode=b'5v5_Practice'), first + second[:-1],
                first + second + packet(0x03f1, bytes(6), 5),
                first + second + packet(0x1234, b'', 6), first + second + block(5),
                first + block(4) + packet(0x03f1, bytes(7), 4),
                first + block(4) + packet(0x046f, bytes(69), 4),
                first + block(4) + packet(0x03ee, bytes(216), 5),
                first + packet(0x1234, block(4), 4))):
            self.path.write_bytes(data)
            with self.subTest(index=i), self.assertRaises(ValueError):
                Inspection(self.path, packed=True)

    def test_initial_blank_name_can_be_confirmed_and_other_markers_stay_in_body(self):
        initial = block().replace(b'Example', bytes(7), 6)
        self.path.write_bytes(initial + packet(0x0470, bytes(6), 1) + block(4) + packet(0x0470, bytes(1), 5))
        self.assertEqual(len(Inspection(self.path, packed=True).book.sections), 2)
        self.path.write_bytes(block().replace(b'Example', b'Changed', 1) + block(4))
        with self.assertRaises(ValueError):
            Inspection(self.path, packed=True)

    def test_missing_end_is_explicit_and_post_request_ties_are_kept(self):
        self.path.write_bytes(self.parts[0] + block(9))
        self.assertEqual(self.call()['packed']['end_requests'], 0)
        self.path.write_bytes(b''.join(self.parts) + packet(0xaaaa, time=5))
        x = Inspection(self.path, packed=True)
        self.assertEqual(x.row(len(x.book) - 1)['opcode'], 0xaaaa)
        self.assertIsNone(x.summary()['winner'])
        self.assertIsNone(x.summary()['packed']['match_complete'])
