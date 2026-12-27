"""Synthetic map signatures. No kill credit, winner or patch is assumed."""

from pathlib import Path
import struct
import tempfile
import unittest

from tests.test_native_roster import packet
from vg.decoder_v2.record_inspection import Inspection


def marker(t=0, mode=b'5v5_Ranked'):
    return packet(0x046f, struct.pack('>64sfB', b'*GameMode_' + mode + b'*', t, 0), t)


def turret(a, side, definition, t, *, repeat=False, flag=0, resource=10, shift=0):
    p = bytearray(122 if repeat else 126)
    struct.pack_into('>IIIfff', p, 0, definition, 0, a, (-1 if side == 1 else 1) * (a + shift), 0, 1)
    struct.pack_into('>f', p, 36, resource)
    p[118], p[121] = flag, side
    return packet(0x03f2, p, t)


def towers(t=0, *, small=False, repeat=False, last=0, edit=None, omit=None):
    types = [369, 370, 371, 372, 372] if small else [339, 340, 341] * 3
    rows = []
    for actor, k in enumerate(types * 2, 1):
        if actor == omit:
            continue
        kw = dict(a=actor, side=1 + int(actor > len(types)), definition=k, t=t,
                  repeat=repeat, flag=int(last == actor), resource=0 if last == actor else 10)
        if edit and actor == 1:
            kw.update(edit)
        rows.append(turret(**kw))
    return b''.join(rows)


def death(actor, t=1, source=0):
    return packet(0x0430, struct.pack('>II6x', actor, source), t)


class StructureTests(unittest.TestCase):
    def load(self, *parts):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for n, block in enumerate(parts):
            Path(tmp.name, f't.{n}.vgr').write_bytes(block)
        return Inspection(Path(tmp.name, 't.0.vgr'), evidence=True)

    def test_two_sided_prefix_and_corroboration(self):
        x = self.load(marker() + towers() + death(1) + death(99) + packet(0xeeee, time=1),
                      marker(2) + towers(2, repeat=True, last=1) + death(11, 3))
        self.assertEqual(list(x.select(group='turret')), [19, 41])
        row = x.row(19, snapshot=True)
        self.assertEqual(row['turret_before']['candidate_by_team'], [0, 0])
        self.assertEqual(row['turret_after']['candidate_by_team'], [0, 1])
        self.assertEqual(row['turret_action'], dict(spawn=1, victim_team=1))
        self.assertNotIn('turret_action', x.row(20))
        # Every new section needs the complete fingerprint before a total can resume.
        self.assertIsNone(x.row(23, snapshot=True)['turret_after']['candidate_by_team'])
        result = x.summary()['turrets']
        self.assertEqual(result['latest']['candidate_by_team'], [1, 1])
        self.assertEqual(result['checks'], {'flag_zero': 17, 'flag_one': 1})
        self.assertEqual(result['latest']['by_victim_team'], [1, 1])
        self.assertIsNone(x.summary()['winner'])
        self.assertIsNone(result['awarded_team'])
        self.assertIsNone(result['credited_player'])

    def test_three_player_pattern_excludes_crystals_and_nodes(self):
        x = self.load(marker(mode=b'HF_Ranked') + turret(46, 1, 292, 0)
                      + turret(47, 2, 297, 0) + towers(small=True, edit={'resource': 0})
                      + death(46) + death(47) + death(9))
        self.assertEqual(x.summary()['turrets']['latest']['candidate_by_team'], [1, 0])
        self.assertEqual(list(x.select(group='turret')), [15])

    def test_symmetric_and_zero_are_not_interchangeable_with_unknown(self):
        ok = self.load(marker() + towers())
        self.assertEqual(ok.summary()['turrets']['latest']['candidate_by_team'], [0, 0])
        for case in (towers(omit=1), towers(edit={'side': 2}), towers(edit={'a': 0}),
                     towers(edit={'a': 2}), towers(edit={'flag': 1}),
                     towers(edit={'resource': float('nan')}), towers(edit={'definition': 297}),
                     towers(edit={'definition': 341}), towers(small=True)):
            with self.subTest(size=len(case)):
                self.assertIsNone(self.load(marker() + case).summary()['turrets']['latest']['candidate_by_team'])

    def test_zero_operand_can_lead_action_in_same_tick_without_backdating(self):
        first = marker() + towers()
        second = marker(2) + towers(2, repeat=True, edit={'resource': 0})
        # The number of intervening unrelated rows carries no meaning.
        tail = packet(0xaaaa, time=2) * 4
        x = self.load(first, second + tail + death(1, 2))
        last = len(x.book) - 1
        self.assertEqual(list(x.select(group='turret')), [last])
        self.assertIsNone(x.row(last, snapshot=True)['turret_before']['candidate_by_team'])
        self.assertEqual(x.row(last, snapshot=True)['turret_after']['candidate_by_team'], [0, 1])
        self.assertEqual(x.summary()['turrets']['checks']['same_time_action'], 1)
        self.assertEqual(x.row(last - 1, snapshot=True)['turret_after']['status'], 'awaiting_action')
        for extra in (b'', death(2, 2), death(1, 2.001), death(2, 2) + death(1, 3)):
            with self.subTest(size=len(extra)):
                y = self.load(first, second + extra)
                self.assertIsNone(y.summary()['turrets']['latest']['candidate_by_team'])

    def test_conflicts_truncation_and_gaps_withhold_without_rewriting_history(self):
        first = marker() + towers() + death(1)
        for extra in (death(1), packet(0x0430, bytes(15), 1), packet(0x03f2, bytes(125), 1),
                      packet(0x040b, struct.pack('>I2x', 1), 1), death(2, 7)):
            x = self.load(first + extra)
            self.assertIsNone(x.summary()['turrets']['latest']['candidate_by_team'])
            self.assertEqual(x.row(19, snapshot=True)['turret_after']['candidate_by_team'], [0, 1])
        for edit in ({'flag': 0}, {'shift': 1}, {'resource': 1}, {'definition': 340}, {'a': 77}):
            x = self.load(first, marker(2) + towers(2, repeat=True, last=1, edit=edit))
            self.assertIsNone(x.summary()['turrets']['latest']['candidate_by_team'])
        for data in (marker(mode=b'5v5_Practice') + towers(), first + b'\0', first + marker(2)):
            x = self.load(data)
            self.assertIsNone(x.summary()['turrets']['latest']['candidate_by_team'])
            self.assertFalse(list(x.select(group='turret')))
