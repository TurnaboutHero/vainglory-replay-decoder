"""A later snapshot cannot certify an earlier, unreadable actor lifetime."""
import struct
import unittest

from vg.core.native_gold import read_native_gold
from vg.core.native_query import GameTime, RecordTime
from vg.core.native_stats import read_native_stats


READERS = (read_native_stats, read_native_gold)


def packet(time, code, payload):
    return struct.pack('>fIH', time, len(payload) + 2, code) + payload


def anchor(time=0):
    return packet(time, 0x046f, bytes(64) + struct.pack('>f', time) + b'\0')


def spawn(time, actor, size=746, code=0x03f3):
    data = bytearray(size)
    struct.pack_into('>I', data, 8, actor)
    return packet(time, code, data)


class FirstSpawnBoundaryTests(unittest.TestCase):
    def test_unknown_shape_cannot_be_overwritten_even_at_equal_time(self):
        for read in READERS:
            for code, size in ((0x03f2, 123), (0x03f3, 745), (0x03f3, 751)):
                with self.subTest(reader=read.__name__, code=code, size=size):
                    data = anchor() + spawn(1, 7, size, code) + spawn(1, 7)
                    result = read([(0, data)], [7])
                    self.assertEqual(result.status, 'unsupported_state')
                    self.assertEqual(result.players, ())
                    self.assertIn(f'frame 0 offset {len(anchor())} opcode {code:04x}', result.reason)

    def test_unaddressable_lifetime_blocks_all_actors_across_sections(self):
        for read in READERS:
            for code, size in ((0x03f2, 11), (0x03f3, 11), (0x040b, 3)):
                with self.subTest(reader=read.__name__, code=code):
                    frames = [(0, anchor() + packet(1, code, bytes(size))),
                              (1, anchor(2) + spawn(2, 7) + spawn(3, 8, 750))]
                    result = read(frames, [7, 8], allow_partial=True)
                    self.assertEqual(result.status, 'partial')
                    self.assertEqual(result.players, ())
                    self.assertEqual([(i.entity_id, i.status) for i in result.actor_issues],
                                     [(7, 'unsupported_state'), (8, 'unsupported_state')])

    def test_partial_scope_and_observers_retain_only_independent_actor(self):
        data = anchor() + spawn(1, 7, 123, 0x03f2) + spawn(2, 7) + spawn(2, 8) + spawn(3, 7)
        for read in READERS:
            with self.subTest(reader=read.__name__):
                changes, observed = [], []
                if read is read_native_stats:
                    hooks = dict(on_counter_observation=lambda s, t, a, f, v: observed.append(a))
                else:
                    hooks = dict(on_net_worth=lambda a, t, v: observed.append(a),
                                 on_worth_checkpoint=lambda a, t, v, c: observed.append(a))
                result = read([(0, data)], [7, 8], allow_partial=True,
                              on_change=lambda s, o, player: changes.append(player.entity_id), **hooks)
                self.assertEqual(changes, [8])
                self.assertEqual(set(observed), {8})
                self.assertEqual([i.entity_id for i in result.actor_issues], [7])
                self.assertEqual(result.actor_issues[0].status, 'unsupported_state')
                self.assertEqual(result.players, read([(0, data)], [8]).players)

    def test_valid_zero_is_preserved_before_later_bad_spawn(self):
        data = anchor() + spawn(1, 7, 750) + spawn(2, 7, 12) + spawn(3, 7)
        for read, field in ((read_native_stats, 'kills'), (read_native_gold, 'gold_balance')):
            with self.subTest(reader=read.__name__):
                for at in (GameTime(1), RecordTime(1)):
                    result = read([(0, data)], [7], at)
                    self.assertTrue(result.valid, result.reason)
                    self.assertEqual(getattr(result.players[0], field), 0)
                self.assertEqual(read([(0, data)], [7]).status, 'unsupported_state')
                self.assertEqual(read([(0, data[:-1])], [7], RecordTime(1)).status, 'malformed_records')

    def test_only_lifetime_uncertainty_closes_first_baseline(self):
        for read in READERS:
            with self.subTest(reader=read.__name__):
                for size in (122, 126):
                    data = anchor() + spawn(1, 7, size, 0x03f2) + spawn(2, 7)
                    self.assertEqual(read([(0, data)], [7]).status, 'missing_baseline')
                data = anchor() + packet(1, 0x041d, b'') + spawn(2, 7)
                self.assertTrue(read([(0, data)], [7]).valid)
