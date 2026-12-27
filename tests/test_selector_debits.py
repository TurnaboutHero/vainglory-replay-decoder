"""Synthetic neighboring-row and resource-2 hypotheses, with held cases."""
import contextlib
import io
import json
import math
from pathlib import Path
import struct
import tempfile
import unittest

from tests.test_impact_totals import S, T, TEAMS, header, marker, request, snapshot
from tests.test_native_inventory import packet
from vg.analysis.debit_probe import analyze, main
from vg.analysis.selector_debits import PROBE_KEY, SelectorHistory
from vg.core.vgr_records import iter_records


def start(at=0, values=None, *, slots=(0, 2, 8), ranks=(1, 1, 2), **opts):
    data = bytearray(header(at, **opts))
    for row in iter_records(data):
        if row.opcode == 0x03f3:
            who, = struct.unpack_from('>I', row.payload, 8)
            val = (values or {}).get(who, 100)
            struct.pack_into('>5f', data, row.offset + 10 + 122, val, 100, 0, 0, 0)
            struct.pack_into('>6I', data, row.offset + 10 + 554, *slots, *ranks)
    return bytes(data)


def resource(at=1, z=-20, actor=S, index=2, mode=0):
    return packet(at, 0x041d, struct.pack('>IfBB4x', actor, z, index, mode))


def timer(at=1, key=PROBE_KEY, actor=S, *, value=3.5, mode=1):
    return packet(at, 0x0428, struct.pack('>IIfB1x', actor, key, value, mode))


def play(at=1, slot=2, actor=S, *, vector=False):
    if vector:
        return packet(at, 0x0416, struct.pack('>IfffB5x', actor, 0, 1, 2, slot))
    return packet(at, 0x0415, struct.pack('>IIB5x', actor, T, slot))


def stop(at=1, actor=S):
    return packet(at, 0x03fb, struct.pack('>I18x', actor))


def end(at=3):
    return marker(at) + snapshot(at=at) + request(at=at)


def run(raw, *, first=None, second=None, details=True):
    frames = [(0, (first or start()) + raw)]
    if second:
        frames.append((1, second))
    n, data = frames[-1]
    frames[-1] = (n, data + end())
    return analyze(tuple(frames), details=details)


class AdjacentTests(unittest.TestCase):
    def test_one_bridge_and_direct(self):
        r = run(resource() + stop() + play(vector=True) + resource() + play())
        self.assertEqual(r['status'], 'observed')
        a, b = r['debits']
        self.assertEqual(a['observed']['seq'], a['at']['seq'] + 2)
        self.assertEqual(a['observed']['form'], '0416')
        self.assertEqual(a['observed']['selector'], 2)
        self.assertEqual(b['observed']['seq'], b['at']['seq'] + 1)
        self.assertEqual(r['plays']['0416.positive']['linked'], 1)
        self.assertEqual(r['edges']['r2_negative']['both'], 1)
        self.assertFalse(r['application_verified'])
        self.assertIsNone(r['event_meaning'])

    def test_no_forward_search_or_cross_actor_alias(self):
        for suffix in [stop() + stop() + play(), stop(actor=T) + play(), play(actor=T),
                       play(at=2), packet(1, 0x7777, b'') + play(), timer() + play()]:
            with self.subTest(suffix=suffix.hex()):
                r = run(resource() + suffix)
                self.assertIsNone(r['debits'][0]['observed'])
                self.assertEqual(r['edges']['r2_negative']['neither'], 1)

    def test_no_match_over_section_even_with_equal_times(self):
        r = run(resource(), second=start(1, values={S: 80}) + play())
        self.assertIsNone(r['debits'][0]['observed'])
        self.assertEqual(r['plays']['0415.positive']['no_link'], 1)

    def test_order_not_presence(self):
        r = run(play() + resource())
        self.assertEqual(r['edges']['r2_negative']['only_control'], 1)
        self.assertEqual(r['plays']['0415.positive']['no_link'], 1)

    def test_positive_and_other_resource_controls(self):
        r = run(resource(z=5) + play() + resource(index=3) + play() + resource(index=6) + play())
        self.assertFalse(r['debits'])
        for kind in ('r2_positive', 'r3_negative', 'r6_negative'):
            self.assertEqual(r['edges'][kind]['direct_0415'], 1)

    def test_zero_set_and_invalid_never_become_debits(self):
        for value, mode, label in [(0, 0, 'zero'), (-7, 1, 'set'), (-3, 2, 'unsupported_mode'),
                                   (math.nan, 0, 'nonfinite'), (math.inf, 0, 'nonfinite')]:
            r = run(resource(z=value, mode=mode) + play(), second=start(2))
            self.assertEqual(r['inputs'][label], 1)
            self.assertEqual(len(r['debits']), 0)
            json.dumps(r, allow_nan=False)

    def test_timer_after_failure_never_repairs_it(self):
        r = run(resource() + timer() + timer(key=1) + play())
        d, = r['debits']
        self.assertIsNone(d['observed'])
        self.assertEqual(d['timer']['key']['side'], 'after')
        self.assertEqual(d['timer']['other']['side'], 'after')
        self.assertTrue(all(m['unlinked'] == 1 for k, m in r['timers'].items() if k.startswith('inputs_')))

    def test_timer_before_multiple_other_player_and_control(self):
        r = run(timer() + resource() + play() + timer(actor=T) + timer(at=2) +
                resource(at=2) + timer(at=2))
        a, b = r['debits']
        self.assertEqual(a['timer']['key']['side'], 'before')
        self.assertEqual(b['timer']['key']['side'], 'multiple')
        self.assertIsNone(b['timer']['key']['seq'])
        self.assertEqual(r['timers']['inputs_key']['no_debit'], 1)
        self.assertEqual(r['timers']['inputs_key']['unlinked'], 2)

    def test_hidden_or_relative_timer_has_no_direct_vote(self):
        r = run(timer(mode=0) + resource() + timer(value=0) + timer(value=math.nan))
        self.assertEqual(r['debits'][0]['timer']['key']['side'], 'absent')

    def test_multiple_debits_are_not_independent_timer_links(self):
        r = run(resource() + resource() + timer())
        self.assertEqual(r['timers']['inputs_key']['multiple'], 1)
        self.assertEqual(r['timers']['unlinked_key']['after'], 2)

    def test_same_word_different_item_namespace(self):
        r = run(resource() + packet(1, 0x044c, struct.pack('>II14x', S, 2)))
        self.assertEqual(r['plays']['044c']['item_messages'], 1)
        self.assertIsNone(r['debits'][0]['observed'])


class PrefixTests(unittest.TestCase):
    def test_two_completed_groups_before_support(self):
        raw = ((resource() + play()) * 3 + resource(2) + play(2) + resource(3) + play(3))
        ds = run(raw)['debits']
        self.assertEqual([d['before']['predictions']['ranked'] for d in ds],
                         [None, None, None, None, 2])

    def test_same_group_grant_cannot_double_support_rank_blind_control(self):
        grant = packet(1, 0x043a, struct.pack('>II6x', S, 2))
        same = resource() + play() + grant + resource() + play()
        ds = run(same + resource(2) + play(2) + resource(3) + play(3))['debits']
        for strategy in ('pooled', 'ranked', 'amount'):
            self.assertEqual([d['before']['predictions'][strategy] for d in ds],
                             [None, None, None, 2], strategy)

    def test_rank_blind_control_keeps_different_values_in_one_tie(self):
        grant = packet(1, 0x043a, struct.pack('>II6x', S, 2))
        raw = resource(z=-30) + play() + grant + resource() + play()
        ds = run(raw + resource(2) + play(2) + resource(3) + play(3))['debits']
        forecast = ds[-1]['before']['predictions']
        self.assertEqual(forecast['ranked'], 2)
        self.assertIsNone(forecast['pooled'])

    def test_future_mutation_cannot_choose_prediction(self):
        raw = resource() + play() + resource(2) + play(2) + resource(3)
        rows = [run(raw + following) for following in (play(3), play(3, 0), b'')]
        self.assertEqual([r['debits'][2]['before'] for r in rows], [rows[0]['debits'][2]['before']] * 3)
        self.assertEqual(rows[0]['forecasts']['ranked']['hit'], 1)
        for r in rows[1:]:
            self.assertEqual(r['forecasts']['ranked']['miss'], 1)

    def test_repeated_amount_in_two_slots_abstains(self):
        w = SelectorHistory()
        p = bytearray(746)
        struct.pack_into('>6I', p, 554, 1, 3, 7, 1, 1, 1)
        w.header(p)
        for _ in range(2):
            w.stage(3, 50)
            w.stage(7, 50)
            w.close_group()
        self.assertEqual(w.predict(50)['reason'], 'ambiguous')
        self.assertIsNone(w.predict(50)['predictions']['last'])
        self.assertIsNone(w.predict(50)['predictions']['amount'])

    def test_scope_and_grant_before_current_input(self):
        raw = resource() + play() + resource(2) + play(2)
        grant = packet(3, 0x043a, struct.pack('>II6x', S, 2))
        r = run(raw + grant + resource(3) + play(3) + resource(3, actor=T) + play(3, actor=T))
        a, b = r['debits'][-2:]
        self.assertEqual(a['rank'], 2)
        self.assertIsNone(a['before']['predictions']['ranked'])
        self.assertEqual(a['before']['predictions']['pooled'], 2)
        self.assertTrue(all(x is None for x in b['before']['predictions'].values()))

    def test_overrides_unknown_and_excess_rank(self):
        for op in (0x041a, 0x041b, 0x043b, 0x043a):
            raw = packet(1, op, struct.pack('>II6x', S, 2)) + resource() + play()
            r = run(raw, first=start(ranks=(0, 7, 0)))
            self.assertEqual(r['debits'][0]['before']['reason'], 'unresolved')
            self.assertEqual(r['plays']['0415.unresolved']['linked'], 1)

    def test_prior_conflict_withholds_for_that_rank(self):
        w = SelectorHistory()
        p = bytearray(746)
        struct.pack_into('>6I', p, 554, 1, 3, 7, 1, 1, 1)
        w.header(p)
        for value in (10, 10, 11):
            w.stage(3, value)
            w.close_group()
        self.assertIsNone(w.predict(10)['predictions']['ranked'])
        self.assertEqual(w.predict(10)['predictions']['amount'], 3)
        struct.pack_into('>I', p, 558, 4)
        w.header(p)
        self.assertTrue(all(x is None for x in w.predict(10)['predictions'].values()))

    def test_zero_rank_and_outside_selector_are_distinct(self):
        r = run(resource() + play() + resource() + play(slot=19), first=start(ranks=(1, 0, 1)))
        self.assertEqual(r['plays']['0415.zero']['linked'], 1)
        self.assertEqual(r['plays']['0415.outside']['linked'], 1)
        self.assertEqual([a['rank'] for a in r['debits']], [None, None])


class GateTests(unittest.TestCase):
    def test_ordered_windows_and_eof(self):
        r = run(resource() + play(), second=start(2, values={S: 80}))
        self.assertEqual(r['windows']['steady_negative']['ordered'], 1)
        self.assertEqual(r['windows']['steady_negative']['omit_negative.only_primary'], 1)
        self.assertEqual(r['unscored']['no_next_header'], len(TEAMS))
        self.assertEqual(len(r['checks']), len(TEAMS))
        self.assertEqual(r['debits'][0]['seed'], r['checks'][0]['start'])

    def test_close_reopen_and_contaminating_input(self):
        def code(at, op, width):
            return packet(at, op, struct.pack('>I', S) + bytes(width - 4))
        raw = code(1, 0x0430, 14) + resource() + code(1, 0x0432, 22) + resource()
        r = run(raw, second=start(2, values={S: 80}))
        self.assertEqual(r['windows']['gate_negative']['ordered'], 1)
        cap = packet(1, 0x041c, struct.pack('>I8xB9x', S, 2))
        for change in (cap, code(1, 0x0434, 14)):
            r = run(change + resource(), second=start(2, values={S: 80}))
            self.assertEqual(r['windows']['changed_input_negative']['ordered'], 1)
            self.assertNotIn('steady_negative', r['windows'])

    def test_full_family_guard(self):
        for part in [start(), start() + end()[:-1], start() + end() + request(),
                     start() + packet(1, 0x0417, bytes(30)) + end(),
                     start() + packet(1, 0x0415, bytes(13)) + end(),
                     start() + packet(1, 0x040b, struct.pack('>I2x', S)) + end()]:
            r = analyze(((0, part),))
            self.assertEqual(r['status'], 'withheld')
            self.assertNotIn('edges', r)

    def test_gap_wrong_mode_and_inconsistent_identity(self):
        for i, repeat, finish, why in [
                (1, start(10), end(11), 'recording_coverage'),
                (1, start(2, skin=44), end(3), 'unresolved_roster'),
                (2, start(2), end(3), 'frame_audit'),
                (1, start(2, mode=b'*GameMode_5v5_Practice*'), end(3), 'frame_audit'),
                (1, start(2, omit=T), end(3), 'missing_spawn')]:
            r = analyze(((0, start()), (i, repeat + finish)))
            self.assertEqual(r['status'], 'withheld')
            self.assertEqual(r['reason'], why)

    def test_same_second_different_group_is_not_a_tie(self):
        d, = run(resource() + play(1.001))['debits']
        self.assertIsNone(d['observed'])

    def test_cli_defaults_no_private_keys_and_duplicate_part(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d, 'secret-file.0.vgr')
            raw = start() + resource() + play() + end()
            p.write_bytes(raw)
            def invoke(status):
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    self.assertEqual(main([str(p)]), status)
                for fragment in ('certainly-not-for-export', 'secret-file', 'entity_id', d):
                    self.assertNotIn(fragment, out.getvalue())
                return json.loads(out.getvalue())
            self.assertIsNone(invoke(0)['debits'])
            self.assertEqual(p.read_bytes(), raw)
            p.with_name('secret-file.00.vgr').write_bytes(raw)
            self.assertEqual(invoke(2)['reason'], 'invalid_input')

    def test_producer_truncated_after_apparent_link(self):
        r = analyze([(0, start() + resource() + play() + end() + b'x')], details=True)
        self.assertEqual(r['status'], 'withheld')
        self.assertNotIn('debits', r)

    def test_conflicting_variants_and_small_unknowns(self):
        for code, width in [(0x041d, 13), (0x0416, 21), (0x0428, 13), (0x03fb, 26)]:
            r = run(packet(1, code, bytes(width)))
            self.assertEqual(r['reason'], 'unsupported_width' if code == 0x041d else 'unsupported_form')
        r = run(resource() + packet(1, 0xffff) + play())
        self.assertIsNone(r['debits'][0]['observed'])

    def test_neutral_no_debit_baseline_remains_in_denominator(self):
        r = run(play(), second=start(2))
        self.assertEqual(r['windows']['steady_no_negative']['total'], 6)
        self.assertEqual(r['windows']['steady_no_negative']['unchanged.both'], 6)
        self.assertNotIn('steady_negative', r['windows'])

    def test_marker_at_wrong_tie_and_wrong_key(self):
        r = run(timer(key=1) + resource() + timer(at=1.5))
        row = r['debits'][0]
        self.assertEqual(row['timer']['key']['side'], 'absent')
        self.assertEqual(row['timer']['other']['side'], 'before')
        self.assertEqual(r['timers']['inputs_key']['no_debit'], 1)

    def test_selector_boundary_and_stale_history_are_not_pooled(self):
        raw = resource() + play() + resource(2) + play(2)
        following = start(2, slots=(1, 3, 8)) + resource(2) + play(2, 3)
        r = run(raw, second=following)
        self.assertTrue(all(v is None for v in r['debits'][-1]['before']['predictions'].values()))

    def test_detail_toggle_cannot_change_aggregate(self):
        for details in (True, False):
            r = run(timer() + resource() + play(), second=start(2), details=details)
            if details:
                baseline = dict(r, debits=None, checks=None)
            else:
                self.assertEqual(baseline, r)
