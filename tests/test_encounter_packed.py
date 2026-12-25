"""All inputs invented. The same physical order must survive both storage layouts."""
import hashlib
from pathlib import Path
import struct
import tempfile
import unittest

from tests import test_combat_cli
from tests.test_event_witnesses import action, play, signed, unit
from tests.test_native_roster import packet, roster, spawn
from tests.test_score_evidence import expire, team
from vg.decoder_v2.record_inspection import Inspection


def sample(mode=b'HF_Ranked', *, owner=8, health=135, stop=False):
    actors = range(7, 17 if mode.startswith(b'5v5') else 13)

    def header(t):
        def names(extra):
            return b''.join(roster(i, b'SYNTHETIC_' + bytes([65+i]), definition=300+i, team=team(i),
                                   extra=extra, time=t) for i in actors)

        label = b'*GameMode_' + mode + b'*'
        chunk = names(0) + packet(0x03e9, bytes(101), t) + packet(0x046f, struct.pack('>64sfB', label, t/2, 0), t)
        if not t:
            chunk += packet(0x0470, b'\1', t) + names(6)
        for i in actors:
            p = bytearray(spawn(i, 300+i, extra=0 if t else 4)[10:])
            p[15], p[745] = team(i), i
            struct.pack_into('>2f', p, 42, health, 200)
            struct.pack_into('>I', p, 705, 1)
            chunk += packet(0x03f3, p, t)
        return chunk
    inputs = [signed(7, 8, -150), signed(7, 9, -40), action(7, 8)]
    if not stop:
        inputs += [unit(7, 42), unit(owner, 41), unit(8 if owner == 9 else 9, 11)]
    a = header(0) + expire(2)
    b = header(4) + packet(*play(8, 7), 5) + b''.join(packet(*event, 6) for event in inputs)
    return a, b if stop else b + expire(6.2) + packet(0x03f1, bytes(6), 7)


class PackedEncounterTests(unittest.TestCase):
    call = test_combat_cli.CombatCli.call

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name, 'packed.0.vgr')

    def test_byte_offsets_same_order_distinct_clocks_and_supported_sizes(self):
        for mode in (b'HF_Ranked', b'Aral_Casual', b'5v5_Ranked'):
            with self.subTest(mode=mode):
                a, b = sample(mode)
                self.path.write_bytes(a + b)
                p = self.path.with_name('parts.0.vgr')
                p.write_bytes(a)
                p.with_name('parts.1.vgr').write_bytes(b)
                x = Inspection(self.path, encounters=True, packed=True)
                y = Inspection(p, encounters=True)
                self.assertEqual(x.book.scope, y.book.scope)
                self.assertEqual(x.encounters.summary(), y.encounters.summary())
                self.assertEqual(x.encounters.indices(), y.encounters.indices())
                index, = x.select(group='encounter-multi')
                row = self.call('--packed', '--encounter-evidence', '--group', 'encounter-multi')['rows'][0]
                earlier = y.row(index)
                self.assertEqual(earlier['encounter_evidence'], row['encounter_evidence'])
                self.assertEqual(row['record_time'], 6)
                self.assertEqual(row['projected_time'], 4)
                self.assertEqual(row['file_offset'], len(a) + earlier['offset'])
                self.assertEqual(x.locate_file(row['file_offset']), index)
                self.assertNotIn('SYNTHETIC_', str(row))
                self.assertEqual(x.summary()['packed']['end_requests'], 1)
                self.assertIsNone(x.summary()['winner'])
                self.assertIsNone(x.summary()['duration_seconds'])
                self.assertEqual(hashlib.sha256(a+b).digest(), hashlib.sha256(self.path.read_bytes()).digest())

    def test_same_input_may_fail_k_despite_agreeing_action_reference(self):
        self.path.write_bytes(b''.join(sample(b'5v5_Ranked', owner=9)))
        out = self.call('--packed', '--encounter-evidence', '--group', 'encounter-result')
        result = out['rows'][0]['encounter_evidence']['result']
        self.assertEqual(result['k_test'], 'false')
        self.assertEqual(result['screen_test'], 'unknown')
        opened = self.call('--packed', '--encounter-evidence', '--record', result['opening'])['rows'][0]
        self.assertEqual(opened['encounter_evidence']['opening']['action_test'], 'true')
        self.assertIsNone(result['kill_credit'])

    def test_eof_censors_without_imputing_a_k_and_truncation_rejects(self):
        payload = b''.join(sample(stop=True))
        self.path.write_bytes(payload)
        summary = self.call('--packed', '--encounter-evidence')
        self.assertEqual(summary['packed']['end_requests'], 0)
        self.assertIsNotNone(summary['encounter_evidence']['windows']['pending'])
        self.assertFalse(self.call('--packed', '--encounter-evidence', '--group', 'encounter-result')['rows'])
        self.path.write_bytes(payload[:-1])
        self.call('--packed', '--encounter-evidence', fail=True)
