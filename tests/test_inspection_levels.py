"""Use the existing XP recurrence as a diagnostic, including its abstentions."""

from pathlib import Path
import struct
import tempfile
import unittest

from tests.test_native_inventory import anchor, packet
from tests.test_native_roster import roster
from tests.test_record_fields import hero, delta
from vg.decoder_v2.record_inspection import Inspection


def sample(level=1, progress=10, width=746):
    data = bytearray(hero(level, progress, width=width))
    struct.pack_into('>II', data, 10, 243, 42)
    return data


class LevelTests(unittest.TestCase):
    def load(self, data):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name, 'r.0.vgr')
        path.write_bytes(anchor() + roster(7) + data)
        return Inspection(path, evidence=True)

    def test_same_tick_prefix_never_uses_a_later_check(self):
        x = self.load(sample(width=750) + delta() + sample(2, 0))
        row = x.row(3, snapshot=True)
        self.assertEqual(row['level_before']['P1']['candidate'], 1)
        self.assertEqual(row['level_after']['P1'], {'candidate': 2, 'source': 3, 'basis': 'delta_one'})
        self.assertEqual(x.row(4, snapshot=True)['level_after']['P1']['basis'], 'check')
        self.assertNotIn('level', row['after']['P1'])
        self.assertNotIn('level_after', x.row(3))

    def test_unexplained_drift_and_gap_withhold_the_display_candidate(self):
        for data, reason in ((sample(1, 8), 'drift'), (packet(6, 0x1234), 'record_gap')):
            x = self.load(sample(width=750) + data)
            value = x.summary()['base_levels']['latest']['P1']
            self.assertIsNone(value['candidate'])
            self.assertEqual(value['basis'], reason)
            self.assertEqual(x.row(2, snapshot=True)['level_after']['P1']['candidate'], 1)
