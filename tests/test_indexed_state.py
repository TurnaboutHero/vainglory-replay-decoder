"""Synthetic ordered 042b updates. No recording files or client dependencies."""
import json
import struct

from tests.test_impact_totals import S, T, header
from tests.test_native_inventory import packet
from tests.test_playback_export import call
from tests.test_playback_links import Fragments
from tests.test_playback_tags import PEER, full, marker
from tests.test_spawn_links import START, UNIT, destroy, signal, spawn
from vg.core.vgr_records import iter_records
from vg.decoder_v2.record_playback import Playback
from vg.decoder_v2.record_playback.indexed_state import indexed_report


def write(t=2, key=UNIT, i=1, values=(3, 1, 2)):
    return packet(t, 0x042b, struct.pack('>IBBBB6s', key, i, *values, b'hidden'))


def replace(data, key, bank):
    raw = bytearray(data)
    for row in iter_records(data):
        if row.opcode in (0x03f2, 0x03f3) and struct.unpack_from('>I', row.payload, 8)[0] == key:
            offset = row.offset + 10 + (88 if row.opcode == 0x03f2 else 713)
            raw[offset:offset+24] = bank
            return bytes(raw)
    raise ValueError('test registration missing')


class IndexedState(Fragments):
    def audit(self, *parts, **selection):
        return indexed_report(Playback(self.view(*parts), compact=True), selection)

    def test_eight_distinct_triples_for_both_forms_and_repeated_writes(self):
        bank = bytes(range(1, 25))
        first = header() + spawn()
        second = header(3) + spawn(3, width=122)
        for key in (T, UNIT):
            for i in reversed(range(8)):
                first += write(key=key, i=i) + write(key=key, i=i, values=bank[i::8])
            second = replace(second, key, bank)
        out = self.audit(first, second + write(3), registration=START)
        c = out['retrospective']
        self.assertEqual((c['compared'], c['initial_equal'], c['fold_equal'], c['gained']), (7, 5, 7, 2))
        self.assertEqual((c['042b.written'], c['written_slots']), (33, 16))
        self.assertEqual(out['trace']['updates'], list(range(START+17, START+33)))
        self.assertEqual(out['trace']['last_sources'], list(range(START+32, START+16, -2)))
        self.assertNotIn('hidden', json.dumps(out))

    def test_selected_seed_uses_only_its_own_prefix(self):
        raw = header() + spawn() + write()
        for seq, key, start in [(START, UNIT, 88), (START-6, S, 713)]:
            data = replace(raw, key, bytes([1] * 8 + [0, 1] * 4 + [0] * 8))
            result = self.audit(data, record=seq)['point']
            self.assertEqual(result['offset'], start)
            self.assertEqual(result['initial_tests'], [False, True] * 4)

    def test_order_at_equal_time_and_unchanged_write_source(self):
        n = START + 1
        data = header() + spawn() + write(values=(3, 1, 0)) + write() + write()
        point = self.audit(data, record=n+1)['point']
        self.assertEqual((point['before'], point['after'], point['previous_source']), (False, True, n))
        out = self.audit(data, record=n+2)
        self.assertFalse(out['point']['changed'])
        self.assertEqual(out['point']['previous_source'], n+1)
        self.assertEqual(out['retrospective']['equal_writes'], 1)
        self.assertEqual(self.audit(data + destroy(3), record=n+1)['point'], point)

    def test_all_bytes_count_and_an_incorrect_write_is_not_repaired(self):
        base = header() + spawn() + write()
        next_part = header(3) + spawn(3, width=122)
        bad = self.audit(base, next_part + write(3), registration=START)
        self.assertTrue(bad['trace']['initial_equal'])
        self.assertFalse(bad['trace']['fold_equal'])
        self.assertEqual(bad['retrospective']['lost'], 1)
        extra = bytearray(24)
        extra[1::8] = b'\x03\x01\x02'
        extra[23] = 1
        neither = self.audit(base, replace(next_part, UNIT, extra), registration=START)
        self.assertFalse(neither['trace']['fold_equal'])
        self.assertFalse(neither['trace']['initial_equal'])
        self.assertEqual(neither['trace']['differing_indices'], [7])

    def test_retirement_reuse_full_word_and_section_reset(self):
        data = (header() + write(1) + spawn() + signal(2, op=0x0430, width=14)
                + write() + destroy() + write() + spawn(3) + write(3) + write(3, S))
        out = self.audit(data, header(4) + write(4), registration=START+1)
        self.assertEqual(out['trace']['updates'], [START+3])
        self.assertEqual(out['trace']['status'], 'remove_request')
        c = out['retrospective']
        self.assertEqual([c['042b.' + x] for x in ('written', 'missing', 'after_remove', 'reused')], [2, 2, 1, 1])
        self.assertIsNone(self.audit(data, record=START+5)['point']['registration'])

    def test_adjacency_signature_and_unique_header(self):
        first = header() + spawn()
        for data, why in [(b'', 'missing_header'), (spawn(3, width=122, tag=54), 'conflict'),
                          (spawn(3, width=122, definition=91), 'conflict'),
                          (spawn(3, width=122, side=2), 'conflict'),
                          (spawn(3, width=122) + spawn(3), 'conflict')]:
            report = self.audit(first, header(3) + data, header(4) + spawn(4, width=122), registration=START)
            self.assertEqual(report['trace']['status'], why)
        self.assertEqual(self.audit(first, registration=START)['trace']['status'], 'open_end')

    def test_pair_uses_first_side_and_second_bank_without_seeking_agreement(self):
        data = header() + spawn() + spawn(unit=PEER, tag=67, side=2)
        data += write(key=PEER, values=(3, 1, 0)) + marker() + full() * 2 + write(key=PEER) + full()
        n = START + 3
        cursor = Playback(self.view(data), compact=True)
        original = cursor.frame(n)
        for seq in (n, n+1, n+2):
            d = indexed_report(cursor, dict(record=seq))['point']
            self.assertEqual((d['index'], d['source'], d['result']), (1, n-1, False))
        self.assertTrue(indexed_report(cursor, dict(record=n+4))['point']['result'])
        self.assertEqual(cursor.checks[n+4], [(n, 'multiple', None)])
        self.assertEqual(original, cursor.frame(n))

    def test_reverse_operands_keep_wire_order_without_inferring_a_hit(self):
        head = header() + spawn() + spawn(unit=PEER, tag=67, side=2)
        old = head + write(key=PEER) + full() + write(key=PEER, values=(3, 1, 0))
        end = signal(3, UNIT, unit=PEER, op=0x041e)
        data = old + end + full(3)
        before = self.audit(data, record=START+3)['point']
        after = self.audit(data, record=START+5)
        point = after['point']
        self.assertEqual((point['first'], point['second']), (START+1, START))
        self.assertEqual(point['tested_registration'], before['tested_registration'])
        self.assertEqual((point['source'], point['index']), (START+4, 1))
        self.assertTrue(before['result'])
        self.assertFalse(point['result'])
        self.assertIsNone(after['hit'])
        self.assertEqual(after['retrospective']['041e.opposing'], 1)
        self.assertEqual(after['retrospective']['041e.test_true'], 0)
        self.assertEqual(self.audit(old + end[:-14] + bytes(range(14)), record=START+5)['point'], point)
        self.assertFalse(self.audit(data, record=START+6)['point']['result'])

    def test_invalid_input_quarantines_even_earlier_output(self):
        data = header() + spawn() + write()
        for tail in (packet(3, 0x042b, bytes(13)), write(3, i=8), write(3, i=255), write(9)):
            r = self.audit(data + tail, record=START+1)
            self.assertEqual(r['status'], 'withheld')
            self.assertFalse({'point', 'retrospective', 'trace'} & r.keys())
        self.assertEqual(self.audit(data, header(3, skin=8))['status'], 'withheld')

    def test_cli_is_additive_excludes_carry_and_accepts_packed_offsets(self):
        one, two = header() + spawn() + write(), header(3) + spawn(3, width=122) + write(3.5)
        v = self.view(one, two)
        args = ('--projected-second', 3, '--compact-refs', '--verify')
        old = json.loads(call(v.path, *args)[1])
        new = json.loads(call(v.path, *args, '--indexed-state')[1])
        extra = new.pop('indexed_state')
        self.assertEqual(new, old)
        self.assertEqual(extra['window']['042b'], 1)
        self.assertEqual(extra['retrospective']['042b'], 2)
        self.assertIsNone(extra['visibility'])
        self.assertEqual(call(v.path, '--indexed-state', '--html', '-o', v.path.with_suffix('.html'))[0], 2)
        path = self.view(one + two).path
        out = call(path, '--indexed-state', '--packed', '--file-offset', len(one + two) - len(write()))
        self.assertEqual(out[0], 0)
        report = json.loads(out[1])['indexed_state']
        self.assertEqual(report['point']['record'], len(v.book) - 1)
        self.assertEqual(report['retrospective'], extra['retrospective'])
