"""A roster-only section has no implicit phase or map information."""

import struct
from types import SimpleNamespace
import unittest

from vg.analysis.structure_trace import StructureTrace
from vg.core.vgr_records import iter_records
from tests.test_native_inventory import anchor


def enter(tr, section, seq):
    tr.begin(seq, section)
    tr.observe(seq, next(iter_records(anchor(section, section, mode=b'*GameMode_HF_Ranked*'))))


def unit(index, width=126):
    p = bytearray(width)
    side, slot = divmod(index, 5)
    struct.pack_into('>IIIfff', p, 0, [369, 370, 371, 372, 372][slot], 0, 101 + index,
                     (slot + 1) * (1 if side else -1), 0, 1)
    p[121] = side + 1
    struct.pack_into('>f', p, 36, 10)
    return SimpleNamespace(opcode=0x03f2, payload=p, timestamp=7)


class DelayedInitializationTests(unittest.TestCase):
    def test_absent_is_not_zero_or_a_partial_set(self):
        tr = StructureTrace(True)
        for i in range(7):
            enter(tr, i, i)
        for i in range(10):
            tr.observe(7 + i, unit(i))
        self.assertIsNone(tr.seek(15)['candidate_by_team'])
        self.assertEqual(tr.seek(16)['candidate_by_team'], [0, 0])
        enter(tr, 7, 17)
        self.assertIsNone(tr.seek(17)['candidate_by_team'])
        for i in range(10):
            tr.observe(18 + i, unit(i, 122))
        self.assertEqual(tr.seek(27)['candidate_by_team'], [0, 0])
        enter(tr, 8, 28)
        enter(tr, 9, 29)
        self.assertEqual(tr.seek(29)['status'], 'incomplete_section')

    def test_unmatched_creation_or_prior_death_cannot_be_fixed_by_waiting(self):
        for partial in [True, False]:
            tr = StructureTrace(True)
            enter(tr, 0, 0)
            if partial:
                tr.observe(1, unit(1))
            else:
                tr.observe(1, SimpleNamespace(opcode=0x0430, payload=bytes(14), timestamp=0))
            enter(tr, 1, 2)
            for i in range(10):
                tr.observe(3 + i, unit(i))
            self.assertIsNone(tr.seek(12)['candidate_by_team'])
            self.assertTrue(tr.stopped)
