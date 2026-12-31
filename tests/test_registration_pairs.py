"""Synthetic packets only. No replay, screen, or application of game effects."""
import struct
import unittest

from vg.analysis.registration_pairs import pair_rows
from vg.core.native_query import AuditedFrames, GameTime, RecordTime

KEY = 0x01020304
WORDS = (0x3f800000, 0x80000000)


def row(op, payload, t=1):
    return struct.pack('>fIH', t, len(payload) + 2, op) + payload


def anchor(t=0, clock=0, mode='5v5_test'):
    p = bytearray(69)
    name = ('*GameMode_' + mode + '*').encode()
    p[:len(name)] = name
    struct.pack_into('>f', p, 64, clock)
    return row(0x046f, p, t)


def spawn(key=KEY, *, t=1, kind=433, size=126):
    p = bytearray(size)
    struct.pack_into('>6I', p, 0, kind, 0, key, WORDS[0], 0x40e00000, WORDS[1])
    return row(0x03f2, p, t)


def pair(tag=7, *, key=KEY, new=WORDS, prior=(8, 9), t=1.25, size=30):
    p = struct.pack('>6I', tag, key, *prior, *new) + bytes(6)
    return row(0x0422, p[:size], t)


def end(key=KEY, t=1.5):
    return row(0x040b, struct.pack('>IH', key, 0), t)


def recording(*rows, cutoff=None):
    return AuditedFrames(((0, anchor() + b''.join(rows)),), cutoff)


class RegistrationPairsTests(unittest.TestCase):
    def test_two_matches_at_one_time_survive_in_physical_order(self):
        frames = recording(spawn(), pair(), row(0x7fff, b'', 1.25),
                           pair(5, prior=(10, 11)), end())
        result = pair_rows(frames, 1)
        self.assertEqual(result['status'], 'observed')
        self.assertEqual(result['stop'], 'remove_request')
        self.assertEqual([p['seq'] for p in result['rows']], [2, 4])
        self.assertTrue(all(p['new_words_match'] for p in result['rows']))
        self.assertIsNone(result['rows'][1]['same_key_as'])
        self.assertIsNone(result['rows'][1]['same_prior_words_as'])
        self.assertEqual([p['lag'] for p in result['rows']], [.25, .25])

    def test_even_identical_rows_are_observations_not_unique_events(self):
        result = pair_rows(recording(spawn(), pair(), pair(), pair(11)), 1)
        self.assertEqual([x['same_key_as'] for x in result['rows']], [None, 2, None])
        self.assertEqual([x['same_prior_words_as'] for x in result['rows']], [None, 2, 2])
        self.assertNotIn(str(KEY), str(result))

    def test_exact_offsets_full_width_and_signed_zero(self):
        data = recording(spawn(), pair(key=0x04030201), pair(key=0xff020304),
                         pair(new=(WORDS[0], 0)), pair(prior=WORDS, new=(8, 9)), pair())
        self.assertEqual([(x['seq'], x['new_words_match']) for x in pair_rows(data, 1)['rows']],
                         [(4, False), (5, False), (6, True)])

    def test_short_header_is_not_a_new_row_and_markers_do_not_end_registration(self):
        rows = [row(op, struct.pack('>I', KEY) + bytes(n - 4), 1.25)
                for op, n in ((0x0445, 14), (0x0423, 6))]
        data = recording(pair(t=0, size=24), spawn(), *rows, pair(), pair(size=24),
                         end(KEY+1), pair(t=3))
        self.assertEqual([(x['seq'], x['lag']) for x in pair_rows(data, 2)['rows']],
                         [(5, .25), (8, 2.)])

    def test_physical_prefix_never_uses_the_rest_of_the_tick(self):
        data = recording(spawn(), pair(), pair(8), end(), cutoff=RecordTime(1.25))
        self.assertEqual(pair_rows(data, 1, through=1)['status'], 'unobserved')
        self.assertEqual([x['seq'] for x in pair_rows(data, 1, through=2)['rows']], [2])
        self.assertEqual(len(pair_rows(data, 1)['rows']), 2)
        self.assertEqual(pair_rows(data, 1)['stop'], 'selection_end')
        clipped = recording(spawn(), pair(), cutoff=GameTime(1))
        self.assertEqual(pair_rows(clipped, 1)['status'], 'unobserved')
        self.assertEqual(pair_rows(clipped, 2)['status'], 'withheld')

    def test_retirement_and_reuse_cut_both_directions(self):
        data = recording(spawn(), pair(), end(t=1.25), spawn(t=1.25), pair())
        self.assertEqual([x['seq'] for x in pair_rows(data, 1)['rows']], [2])
        self.assertEqual(pair_rows(data, 4)['status'], 'withheld')
        self.assertEqual(pair_rows(data, 4)['reason'], 'ambiguous_registration')
        data = recording(spawn(), spawn(), pair())
        self.assertEqual(pair_rows(data, 1)['stop'], 'redeclaration')
        self.assertEqual(pair_rows(data, 2)['status'], 'withheld')

    def test_disallow_backfill_across_boundaries(self):
        prefix = anchor() + spawn()
        data = AuditedFrames(((0, prefix), (1, anchor(1, 1) + pair())))
        self.assertEqual(pair_rows(data, 1)['stop'], 'section_end')
        self.assertEqual(pair_rows(data, 1)['rows'], [])
        data = recording(spawn(), row(0x0452, bytes(6)), pair())
        self.assertEqual(pair_rows(data, 1)['stop'], 'boundary')
        self.assertEqual(pair_rows(data, 3)['status'], 'withheld')

    def test_ambiguity_and_incomplete_input_withhold_without_partial_rows(self):
        for data in (recording(spawn(), pair(), pair(size=25)), recording(spawn(), pair(t=7)),
                     recording(spawn(), pair(), b'x'), recording(spawn(), pair(t=.5)),
                     recording(spawn(), row(0x040b, bytes(5))), recording(spawn(kind=432)),
                     recording(spawn(size=122)), recording(spawn(0)), recording(spawn(0xffffffff)),
                     AuditedFrames(((1, anchor()+spawn()),)),
                     AuditedFrames(((0, anchor()+spawn()), (2, anchor(1, 1))))):
            with self.subTest(reason=data.query.status):
                result = pair_rows(data, 1)
                self.assertEqual(result['status'], 'withheld')
                self.assertIsNone(result['rows'])

    def test_order_only_clock_and_cross_mode_conflict(self):
        first = (0, anchor()+spawn()+pair())
        jumped = AuditedFrames((first, (1, anchor(2, 20))))
        self.assertFalse(jumped.query.audit.game_time_mapping_valid)
        self.assertEqual([r['lag'] for r in pair_rows(jumped, 1)['rows']], [.25])
        mixed = AuditedFrames((first, (1, anchor(2, 2, 'HF_test'))))
        self.assertEqual(pair_rows(mixed, 1)['status'], 'withheld')

    def test_repeated_leading_word_does_not_overwrite_distinct_pairs(self):
        data = recording(spawn(), pair(), pair(prior=(9, 8)), pair(5), pair(6))
        rows = pair_rows(data, 1)['rows']
        self.assertEqual([x['same_key_as'] for x in rows], [None, 2, None, None])
        self.assertEqual([x['same_prior_words_as'] for x in rows], [None, None, 2, 2])
        self.assertEqual(len({x['offset'] for x in rows}), 4)

    def test_no_backfill_and_no_matching_on_the_first_word(self):
        data = recording(pair(t=.5), spawn(), pair(tag=KEY, key=12), pair(2),
                         row(0x0423, struct.pack('>IH', 2, 0), 1.25), pair(3))
        rows = pair_rows(data, 2)['rows']
        self.assertEqual([x['seq'] for x in rows], [4, 6])

    def test_prefix_rejects_a_later_bad_width_only_when_reached(self):
        data = recording(spawn(), pair(), pair(size=25))
        prefix = pair_rows(data, 1, through=2)
        self.assertEqual(prefix['status'], 'observed')
        self.assertEqual(len(prefix['rows']), 1)
        self.assertEqual(pair_rows(data, 1)['reason'], 'unsupported_width')
        # Whole-input framing remains mandatory even with a local prefix.
        malformed = recording(spawn(), pair(), b'x')
        self.assertEqual(pair_rows(malformed, 1, through=2)['reason'], 'malformed_records')

    def test_earlier_section_does_not_supply_identity(self):
        data = AuditedFrames(((0, anchor()+spawn()+pair()),
                              (1, anchor(2, 2)+spawn(t=2)+pair(t=2))))
        self.assertEqual([x['seq'] for x in pair_rows(data, 1)['rows']], [2])
        rows = pair_rows(data, 4)['rows']
        self.assertEqual([x['seq'] for x in rows], [5])
        self.assertIsNone(rows[0]['same_key_as'])
        self.assertEqual(rows[0]['lag'], 0)

    def test_indices_must_be_explicit_record_addresses(self):
        data = recording(spawn(), pair())
        for index in (-1, True, 1.0):
            with self.assertRaises(ValueError):
                pair_rows(data, index)
        for limit in (0, False, 1.5):
            with self.assertRaises(ValueError):
                pair_rows(data, 1, through=limit)
