"""Real entry point with artificial sections. No client, private files or clock fitting."""
import contextlib
import io
import json
from pathlib import Path
import struct
import tempfile
import unittest

from tests.test_selector_debits import S, T, end, packet, resource, start
from vg.analysis.debit_probe import analyze as original
from vg.analysis.transition_probe import analyze, main
from vg.core.vgr_records import iter_records


def section(at, value=40, base=100, bonus=0, level=1, *, scale=0, hp=50):
    data = bytearray(start(at))
    for row in iter_records(data):
        if row.opcode != 0x03f3:
            continue
        offset = row.offset + 10
        struct.pack_into('>f', data, offset + 294, 1)
        if struct.unpack_from('>I', row.payload, 8)[0] == S:
            struct.pack_into('>f', data, offset + 42, hp)
            struct.pack_into('>5f', data, offset + 122, value, base, bonus, scale, 0)
            struct.pack_into('>f', data, offset + 294, level)
    return bytes(data)


def level(at, actor=S):
    return packet(at, 0x0434, struct.pack('>II6x', actor, 1))


def extra(at, value, layer=1):
    return packet(at, 0x041c, struct.pack('>IIfBBB7x', S, 0, value, 2, layer, 0))


def fixture(target=None):
    return tuple(enumerate((section(0) + level(1),
                            section(2, 50, 125, 0, 2) + level(2.5),
                            (target or section(3, 60, 150, 0, 3)) + end(4))))


def view(series):
    report = analyze(series, details=True)
    assert report['status'] == 'observed', report.get('reason')
    return [r for r in report['checks'] if r['player'] == 'P1']


class TransitionProbeTests(unittest.TestCase):
    def test_static_counterexample_and_unknown_first(self):
        frames = fixture()
        old = [c for c in original(frames, details=True)['checks'] if c['player'] == 'P1']
        self.assertEqual([r['predicted']['ordered'] for r in old], [40, 50])
        a, b = view(frames)
        self.assertEqual(a['forecast']['reason'], 'no_previous_step')
        self.assertIsNone(a['exact']['joint'])
        self.assertTrue(b['exact']['joint'])
        self.assertEqual(b['forecast']['predicted']['value'], 60)
        report = analyze(frames)
        self.assertEqual(report['unscored']['no_next_header'], 6)
        self.assertEqual(report['groups']['changed_input']['new_only'], 1)
        self.assertEqual(report['groups']['changed_input']['withheld'], 1)
        self.assertEqual(report['groups']['steady']['both'], 10)
        self.assertFalse(report['hud_verified'])
        self.assertIsNone(report['event_meaning'])

    def test_changing_only_target_does_not_move_decision(self):
        a, b = view(fixture())
        for target in (section(3, 59, 150, 0, 3), section(3, 60, 145, 5, 3),
                       section(3, 60, 150, 0, 2), section(3, 60, 150, 0, 3, scale=1)):
            aa, bb = view(fixture(target))
            self.assertEqual(a, aa)
            self.assertEqual(b['forecast'], bb['forecast'])
        shifted = view(fixture(section(3, 60, 145, 5, 3)))[1]
        self.assertTrue(shifted['exact']['limit'])
        self.assertTrue(shifted['exact']['value'])
        self.assertFalse(shifted['exact']['joint'])

    def test_same_tick_order_bonus_and_controls(self):
        events = resource(1, -20) + extra(1, 100)
        r = view([(0, section(0) + events), (1, section(2, 40, 100, 100) + end())])[0]
        self.assertEqual(r['forecast']['controls']['tick_first'], 60)
        self.assertEqual(r['forecast']['predicted']['value'], 40)
        self.assertEqual(r['negative'], 1)
        self.assertEqual(r['kind'], 'bonus')
        self.assertTrue(r['exact']['joint'])
        self.assertFalse(r['static_exact'])
        self.assertGreater(r['events'][1]['seq'], r['events'][0]['seq'])
        self.assertEqual(r['events'][1]['tick'], r['events'][0]['tick'])
        self.assertGreater(r['events'][1]['tie'], r['events'][0]['tie'])
        self.assertEqual(r['events'][0]['after'], r['events'][1]['before'])
        self.assertEqual(r['events'][1]['after'], (40, 200, True))
        self.assertEqual(r['events'][1]['record_time'], 1)
        self.assertNotIn('after', view(fixture())[0]['events'][0])

    def test_new_section_same_time_is_not_a_write_before_target(self):
        a = section(0) + extra(2, 100)
        b = section(2, 80, 100, 100) + resource(2, -20)
        c = section(3, 60, 100, 100) + end(4)
        first, second = view(tuple(enumerate([a, b, c])))
        self.assertEqual(first['forecast']['predicted']['value'], 80)
        self.assertEqual(first['events'][-1]['after'][0], 80)
        self.assertEqual(second['forecast']['predicted']['value'], 60)
        self.assertTrue(second['exact']['joint'])

    def test_trace_prefix_invariant_under_later_writes(self):
        prefix = section(0) + extra(1, 100)
        post = section(2, 80, 100, 100) + end(3)
        a = view([(0, prefix), (1, post)])[0]
        b = view([(0, prefix + resource(1, -20)), (1, post)])[0]
        self.assertEqual(a['events'][0], b['events'][0])
        self.assertTrue(a['exact']['value'])
        self.assertFalse(b['exact']['value'])


    def test_no_level_history_across_player_or_recording(self):
        a, b, c = fixture()
        frames = [a, (1, b[1] + level(2.5, T)), c]
        r = analyze(frames, details=True)
        self.assertEqual(r['groups']['changed_input']['total'], 3)
        self.assertEqual(r['groups']['changed_input']['withheld'], 2)
        self.assertEqual(view(fixture())[0]['forecast']['steps'], 0)

    def test_unsupported_stays_in_its_original_denominator(self):
        for event in (extra(1, 10, layer=0), resource(1, 40, mode=1), level(1) * 2):
            r = analyze([(0, section(0) + event), (1, section(2) + end())])
            part = r['groups']['changed_input']
            self.assertEqual((part['total'], part['withheld'], part['static_on_withheld']), (1, 1, 1))
        rows = [(0, section(0, scale=1) + level(1)), (1, section(2) + end())]
        self.assertEqual(analyze(rows)['unscored']['unsupported_seed'], 1)

    def test_invalid_target_never_becomes_a_win(self):
        frames = fixture(section(3, float('nan'), 150, 0, 3))
        self.assertEqual(analyze(frames)['unscored']['bad_target'], 1)

    def test_negative_zero_is_not_positive_zero(self):
        frames = [(0, section(0, value=10) + resource(1, -10)), (1, section(2, -0.) + end())]
        r = view(frames)[0]
        self.assertFalse(r['exact']['value'])
        self.assertFalse(r['static_exact'])

    def test_aggregate_and_original_denominators(self):
        frames = fixture()
        base = original(frames, details=True)
        r = analyze(frames, details=True)
        self.assertEqual(analyze(frames), dict(r, checks=None))
        for x, y in zip(base['checks'], r['checks'], strict=True):
            for k in ('start', 'stop', 'stratum', 'player', 'negative'):
                self.assertEqual(x[k], y[k])
            self.assertEqual(x['exact']['ordered'], y['static_exact'])

    def test_incomplete_and_lifetime_errors_are_whole_file_holds(self):
        for events in (packet(1, 0x040b, struct.pack('>I2x', S)),
                       packet(1, 0x041c, bytes(23)), packet(1, 0x0417, bytes(14))):
            r = analyze([(0, section(0) + events), (1, section(2) + end())])
            self.assertEqual(r['status'], 'withheld')
            self.assertNotIn('checks', r)
        for frame in (section(0), section(0) + end() + b'x'):
            self.assertEqual(analyze([(0, frame)])['status'], 'withheld')

    def test_local_cli_privacy_and_read_only(self):
        with tempfile.TemporaryDirectory() as folder:
            paths = []
            for i, frame in fixture():
                p = Path(folder, f'private-test.{i}.vgr')
                p.write_bytes(frame)
                paths.append(p)
            def run(expected):
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    self.assertEqual(main([str(paths[0]), '--details']), expected)
                for word in (folder, 'private-test', 'certainly-not-for-export', 'entity_id'):
                    self.assertNotIn(word, out.getvalue())
                return json.loads(out.getvalue())
            self.assertEqual(run(0)['groups']['changed_input']['total'], 2)
            self.assertEqual([p.read_bytes() for p in paths], [data for _, data in fixture()])
            paths[1].unlink()
            self.assertEqual(run(2)['status'], 'withheld')
