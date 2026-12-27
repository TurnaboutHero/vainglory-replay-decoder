"""End-to-end ordered examples with invented actors, times and amounts."""
import gzip
import json
from pathlib import Path
import struct
import tempfile
import unittest

from tests import test_combat_cli
from tests.test_event_witnesses import play, shot, signed
from tests.test_native_roster import anchor, packet, roster, spawn
from tests.test_score_evidence import assist, death, expire, kill, r, team
from vg.decoder_v2.record_inspection import Inspection


def definition(i):
    return 243 if i == 8 else 150 + i


def header(t):
    start = anchor(t, game=t)
    result = bytearray(start)
    if not t:
        for i in range(7, 13):
            result.extend(roster(i, b'LOCAL_ONLY_' + bytes([65+i]), definition(i), team=team(i)))
    for i in range(7, 13):
        p = bytearray(spawn(i, definition=definition(i), time=t, extra=0 if t else 4)[10:])
        p[15], p[745] = team(i), i
        struct.pack_into('>3f', p, 18, i, 1, 2)
        hp = {7: 200, 11: 110, 12: 145}.get(i, 150) if t else 150
        struct.pack_into('>2f', p, 42, hp, 200)
        struct.pack_into('>I', p, 705, 1)
        if t and i in (8, 9):
            value = 70 if i == 8 else 35
            struct.pack_into('>2f', p, 286, value, value)
        result.extend(packet(0x03f3, p, t))
    return bytes(result)


def example():
    def op(spec, t):
        return packet(*spec, t)

    triple = struct.pack('>Ifff6x', 7, 7, 2, 2)
    first = (header(0) + op(play(8, 7), 1) + op(shot(8, 8, 7, 0), 2) +
             op(signed(7, 8, -20), 3) + op(shot(8, 7, 11, 1), 3) +
             op(signed(11, 8, -40), 4) + op(signed(12, 7, -5), 4.5) +
             op(signed(7, 8, -131), 6) + op(signed(7, 9, -1), 6) +
             packet(0x0430, struct.pack('>II6x', 7, 8), 6) +
             death(6) + r(6, 8, 70, 6) + kill(t=6) + assist(9, amount=1, t=6) +
             expire(6.25) + packet(0x0431, struct.pack('>I2x', 7), 7) +
             packet(0x0409, triple, 8) + packet(0x0432, triple, 9))
    return first, header(10) + expire(10.2)


def extended_example():
    # Keep the first observation separate from the counter examples below.
    from tests.test_event_witnesses import action, resource, unit
    a, b = example()

    def emit(t, cue):
        return packet(*cue, t)

    b += (emit(10.5, shot(8, 8, 11, 0, kind=93)) + emit(11, resource(7, 5, 7)) + emit(12, resource(7, 4, 11)) +
          emit(14, signed(11, 12, -5)) + emit(14, action(11, 8)) +
          emit(14, unit(11, 42)) + emit(14, unit(8, 41)) + emit(14, unit(12, 11)) + expire(14.2) + expire(17))
    return a, b, header(20) + expire(20.2)


class WitnessCli(unittest.TestCase):
    call = test_combat_cli.CombatCli.call

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name, 'event.0.vgr')
        self.other = self.path.with_name('event.1.vgr')
        a, b = example()
        self.path.write_bytes(a)
        self.other.write_bytes(b)

    def test_same_v7_data_at_every_record(self):
        before = Inspection(self.path, scores=True)
        after = Inspection(self.path, events=True)
        summary = after.summary()
        self.assertEqual(self.call('--event-evidence'), json.loads(json.dumps(summary)))
        self.assertIsNone(summary.pop('event_evidence')['applied_damage'])
        self.assertTrue(summary['schema_version'].endswith('.v8'))
        summary['schema_version'] = before.schema
        self.assertEqual(summary, before.summary())
        for n in range(len(after.book)):
            row = after.row(n, snapshot=True)
            self.assertEqual(row.pop('event_evidence', {}), after.events.rows.get(n, {}))
            self.assertEqual(row, before.row(n, snapshot=True))
        self.call('--score-evidence', '--group', 'return-pair', fail=True)
        with self.assertRaises(ValueError):
            list(before.select(group='return-pair'))

    def test_sparse_groups_jumps_tick_and_no_raw(self):
        x = Inspection(self.path, events=True)
        for group, count in [('contact-multi', 1), ('contact-check', 1), ('contact-change', 1),
                             ('relay-root', 1), ('relay-chain', 1), ('same-side', 1),
                             ('return-pair', 1), ('health-window', 2), ('credit-window', 2)]:
            self.assertEqual(len(list(x.select(group=group))), count, group)
        end, = x.select(group='return-pair')
        result = self.call('--event-evidence', '--record', end, '--snapshot')['rows'][0]
        pair = result['event_evidence']['return_vector']
        self.assertLess(pair['action'], pair['peer'])
        self.assertEqual(x.book.record(pair['peer']).opcode, 0x0409)
        self.assertTrue(pair['equal'])
        self.assertFalse(x.events.rows[next(x.select(group='contact-check'))]['contact_check']['equal']['through'])
        destination = self.path.with_suffix('.jsonl.gz')
        self.call('--event-evidence', '--group', 'return-pair', '--tick', x.book.position(end).tick,
                  '--format', 'jsonl', '-o', destination)
        with gzip.open(destination, 'rt') as f:
            rows = f.read()
        self.assertNotIn('LOCAL_ONLY_', rows)
        self.assertNotIn('wire_hex', rows)
        self.assertEqual(sum('return_vector' in line for line in rows.splitlines()), 1)

    def test_unsupported_order_has_no_witness_rows(self):
        self.other.write_bytes(example()[1] + expire(1))
        x = Inspection(self.path, events=True)
        self.assertEqual(x.summary()['event_evidence']['unavailable'], 'invalid_record_order')
        self.assertFalse(x.events.rows)
        self.assertEqual(list(x.select(group='event-review')), [])

    def test_html_sparse_entries_match_cli_and_stay_opt_in(self):
        import base64
        from vg.decoder_v2.record_inspection import EVENT_GROUPS
        from vg.decoder_v2.record_view import package, render
        old = Inspection(self.path, scores=True)
        self.assertNotIn('eventPanel', render(old))
        self.assertNotIn('events', package(old))
        x = Inspection(self.path, events=True)
        html = render(x)
        self.assertIn('이벤트 근거', html)
        self.assertNotIn('LOCAL_ONLY_', html)
        data = json.loads(gzip.decompress(base64.b64decode(package(x)['events'])))
        self.assertEqual(set(data['groups']), set(EVENT_GROUPS))
        self.assertEqual(dict(data['rows']), x.events.rows)
        for key, matches in data['groups'].items():
            self.assertEqual(list(x.select(group=key)), matches, key)
        self.assertNotIn('event_evidence', x.row(0))

    def test_side_comparisons_and_direct_pool_writes_are_queryable(self):
        for i, body in enumerate(extended_example()):
            self.path.with_name('event.' + str(i) + '.vgr').write_bytes(body)
        x = Inspection(self.path, events=True)
        for key in ('side-check', 'pool-window'):
            idx, = x.select(group=key)
            rec = self.call('--event-evidence', '--group', key, '--format', 'json')['rows']
            self.assertEqual([r['seq'] for r in rec], [idx])
            self.assertEqual(x.row(idx)['event_evidence'], rec[0]['event_evidence'])
            if key == 'side-check':
                check, = rec[0]['event_evidence']['side_checks']
                self.assertTrue(check['found'])
                self.assertLess(check['input'], check['action'])
            else:
                pools = rec[0]['event_evidence']['pool_windows']
                self.assertEqual([row['index'] for row in pools], [4, 5])

    def test_cli_gap_blocks_pool_windows_but_keeps_earlier_closed_rows(self):
        first, second, third = extended_example()
        self.path.write_bytes(first)
        self.other.write_bytes(second.removesuffix(expire(17)))
        self.path.with_name('event.2.vgr').write_bytes(third)
        x = Inspection(self.path, events=True)
        self.assertTrue(x.book.gaps)
        self.assertEqual(list(x.select(group='pool-window')), [])
        self.assertEqual(len(list(x.select(group='side-check'))), 1)
