"""Tiny synthetic record streams. No client, names, recorded IDs or archived fixtures."""
from types import SimpleNamespace
import struct
import unittest

from vg.core.native_query import AuditedFrames
from vg.decoder_v2.record_ledger import Ledger
from vg.decoder_v2.record_state import FieldHistory
from vg.decoder_v2.record_playback import Playback


def packet(t, code=0xeeee, data=b''):
    return struct.pack('>fIH', t, len(data) + 2, code) + data


def anchor(record, game):
    return packet(record, 0x046f, struct.pack('>64sfB', b'*GameMode_HF_Test*', game, 0))


def fake(*sections):
    b = Ledger(AuditedFrames(tuple(enumerate(sections))))
    profiles = [dict(key=f'P{i + 1}', team=1 + i // 3) for i in range(6)]
    state = SimpleNamespace(fields=FieldHistory(b), labels={74: (0, 'P1')},
                            profiles=profiles, roster_valid=True, xp=SimpleNamespace(players={}))
    return SimpleNamespace(book=b, state=state, levels=SimpleNamespace(columns={}),
                           select=lambda opcodes: (i for i, f in enumerate(b.codes)
                                                   if b.forms[f][0] in opcodes))


class PlaybackTests(unittest.TestCase):
    def test_first_row_equal_time_and_correction(self):
        v = fake(anchor(10, 0) + packet(10.5) + packet(11) * 3 + packet(12))
        h = v.state.fields
        for n, val in [(0, 0), (1, 0), (2, 1), (3, 0)]:
            h.write(n, 'P1', 'kills', val, 'set', 0)
        c = Playback(v, stride=2)
        self.assertEqual(c.state(0, before=True)['players'], {})
        self.assertEqual(c.state(0)['players']['P1']['kills']['value'], 0)
        self.assertEqual(c.state(1)['players']['P1']['kills']['relation'], 'unchanged')
        self.assertTrue(c.state(1)['players']['P1']['kills']['fresh'])
        self.assertEqual(c.state(2)['players']['P1']['kills']['value'], 1)
        self.assertEqual(c.state(3, before=True)['players']['P1']['kills']['source'], 2)
        self.assertFalse(c.state(4)['players']['P1']['kills']['fresh'])
        self.assertEqual(c.state(4)['players']['P1']['kills']['value'], 0)
        self.assertEqual(c.axis.window(1)['runs'], [[2, 3, 2, 5]])
        self.assertIsNone(c.axis.window(1)['carry'])
        self.assertEqual(c.axis.window(1)['prefixes'], 3)
        self.assertEqual(c.axis.window(11, 'record')['runs'], [[2, 3, 2, 5]])
        self.assertEqual(c.verify()['checked'], 6)

    def test_no_invented_history_and_no_late_conflict_backdating(self):
        v = fake(anchor(0, 0) + packet(1) + packet(2) + packet(3))
        f = v.state.fields
        f.write(0, 'P1', 'items', [], 'seed', 1)
        f.link(1, 'P1')
        f.write(0, 'P1', 'assists', 0, 'seed', 0)
        f.first_conflict['P1', 'assists'] = 2
        f.write(3, 'P1', 'assists', 1, 'set', 0)
        v.levels.columns['P1'] = [[0, 2, 'seed'], [2, None, 'drift']]
        c = Playback(v)
        self.assertNotIn('items', c.state(0)['players']['P1'])
        entry = c.state(1)['players']['P1']['items']
        self.assertEqual((entry['value'], entry['visible'], entry['source'], entry['fresh']), ([], 1, 0, False))
        self.assertEqual(c.state(2, before=True)['players']['P1']['assists']['value'], 0)
        self.assertIsNone(c.state(3)['players']['P1']['assists']['value'])
        self.assertIsNone(c.state(2)['players']['P1']['level_candidate']['value'])
        self.assertEqual(c.state(1)['players']['P1']['level_candidate']['value'], 2)
        self.assertEqual(c.verify()['checked'], 4)

    def test_section_reentry_reverse_time_and_step(self):
        v = fake(anchor(0, 0) + packet(1.5) + packet(2.1),
                 anchor(2.1, 1.25) + packet(4))
        c = Playback(v, stride=1)
        self.assertEqual(c.move(2, 'group', 1), 3)
        self.assertEqual(c.move(3, 'section', -1), 0)
        self.assertEqual(c.move(4, 'record', -1), 3)
        self.assertEqual(c.move(4, 'group', 0), 4)
        self.assertEqual(c.locate(section=1, index=1), 4)
        self.assertEqual(c.locate(tick=1), 1)
        self.assertEqual(c.axis.window(1)['runs'], [[1, 2, 1, 2], [3, 4, 3, 4]])
        self.assertIn('projection_reversal', c.axis.window(1)['reasons'])
        self.assertIn('offset_change', c.axis.window(1)['reasons'])
        self.assertIsNone(c.axis.window(1)['prefixes'])
        self.assertEqual(c.axis.window(2, 'record')['groups'], 2)
        for f in [lambda: c.move(0, 'record', -1), lambda: c.move(4, 'group', 1),
                  lambda: c.locate(section=0, index=3), lambda: c.locate(tick=1, tie=1),
                  lambda: c.state(True), lambda: c.axis.window(-1), lambda: c.axis.window(0, 'video'),
                  lambda: Playback(v, stride=0)]:
            with self.assertRaises((ValueError, IndexError)):
                f()

    def test_gap_resets_before_next_input_and_preserves_new_equal_set(self):
        v = fake(anchor(0, 0) + packet(1) + packet(9) + packet(10) + packet(11))
        h = v.state.fields
        for n, op, val in [(1, 'seed', 4), (2, 'add', 5), (3, 'set', 4), (4, 'add', 5)]:
            h.write(n, 'P1', 'kills', val, op, 0)
        c = Playback(v, stride=2)
        self.assertEqual(c.state(2, before=True)['players'], {})
        self.assertEqual(c.state(2)['players'], {})
        self.assertFalse(c.state(2)['registrations'])
        self.assertEqual(c.state(3)['players']['P1']['kills']['relation'], 'baseline')
        self.assertEqual(c.state(4)['players']['P1']['kills']['value'], 5)
        self.assertIn('record_gap', c.axis.window(4)['reasons'])
        self.assertEqual(c.verify()['checked'], 5)

    def test_carry_and_snapshot_isolation(self):
        v = fake(anchor(0, 0) + packet(.5) + packet(1.1) + packet(2))
        v.state.fields.write(0, 'P1', 'items', [dict(name='A', quantity=2)], 'seed', 0)
        c = Playback(v)
        c.state(1)['players']['P1']['items']['value'][0]['name'] = 'X'
        self.assertEqual(c.state(1)['players']['P1']['items']['value'][0]['name'], 'A')
        self.assertEqual(c.axis.window(1)['carry'], 1)
        self.assertEqual(c.axis.window(1)['groups'], 1)
        self.assertEqual(c.axis.window(1)['prefixes'], 2)
        self.assertIn('outside_coverage', c.axis.window(2)['reasons'])

    def test_truncated_order_only_and_no_recovery_in_tail(self):
        v = fake(anchor(0, 0) + packet(1) + b'bad')
        self.assertEqual(len(v.book), 2)
        c = Playback(v)
        self.assertEqual(c.state(1)['players'], {})
        self.assertIn('framing', c.axis.window(1)['reasons'])
        self.assertEqual(c.axis.window(1, 'record')['records'], 1)
        self.assertEqual(c.verify()['checked'], 2)

    def test_checkpoint_error_before_an_immediate_overwrite_is_detected(self):
        v = fake(anchor(0, 0) + packet(1) * 3)
        for n in (0, 2):
            v.state.fields.write(n, 'P1', 'kills', 7, 'set', 0)
        c = Playback(v, stride=2)
        c._checkpoints[1].clear()
        # A repeated set masks a broken prefix if only after-states are compared.
        self.assertEqual(c.state(2)['players']['P1']['kills']['value'], 7)
        self.assertEqual(c.state(2, before=True)['players'], {})
        with self.assertRaisesRegex(ValueError, 'checkpoint divergence before'):
            c.verify()
