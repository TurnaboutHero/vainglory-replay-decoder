"""End-to-end checks with invented fragments and distinct raw versus pool words."""
import contextlib
import io
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from tests.test_impact_accounting import analytics
from tests.test_native_inventory import anchor, packet
from tests.test_native_roster import roster
from vg.decoder_v2.record_inspection import Inspection


# Deliberately not slot order. Selectors with the same low 16 bits must not alias.
S, T = 0x10001, 1
TEAMS = {S: 1, 2: 1, 3: 1, T: 2, 5: 2, 6: 2}
MODE = b'*GameMode_HF_Ranked*'


def header(at=0, *, teams=TEAMS, mode=MODE, skin=42, omit=None, pool=4, observed=20):
    names = b'certainly-not-for-export'
    data = b''.join(roster(a, names, team=s, time=at, skin=skin) for a, s in teams.items())
    data += packet(at, 0x03e9, bytes(101)) + anchor(at, at, mode)
    if not at:
        data += packet(at, 0x0470, b'\1')
        data += b''.join(roster(a, names, team=s, extra=6, skin=skin) for a, s in teams.items())
    for actor, team in teams.items():
        if actor == omit:
            continue
        payload = bytearray(746 if at else 750)
        struct.pack_into('>III', payload, 0, 243, skin, actor)
        payload[15] = team
        struct.pack_into('>ff', payload, 42, observed if actor == T else 20, 20)
        struct.pack_into('>I', payload, 705, 1)
        if actor == T:
            struct.pack_into('>ff', payload, 338, pool, pool)
        data += packet(at, 0x03f3, payload)
    return data


def row(y=-6, ch=0, *, at=3, src=S, dst=T, flag=0):
    return packet(at, 0x041e, struct.pack('>IIfHBB6x', dst, src, y, 9, ch, flag))


def snapshot(words=(6, 6, 0, 0), *, at=3, teams=TEAMS, body=None):
    scores = dict.fromkeys(teams, (0, 0, 0, 0))
    scores[S] = words
    if body is None:
        body = analytics(scores, teams=teams, slot_order=list(reversed(teams)))
    return packet(at, 0x048d, body)


def marker(at=2):
    return packet(at, 0x0452, bytes(6))


def request(at=3):
    return packet(at, 0x03f1, bytes(6))


def last(*, inputs=None, words=(6, 6, 0, 0)):
    return marker() + (row() if inputs is None else inputs) + snapshot(words) + request()


class SourceCheck(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def inputs(self, *frames):
        self.directory = tempfile.TemporaryDirectory(dir=self.root)
        self.addCleanup(self.directory.cleanup)
        for i, frame in enumerate(frames):
            Path(self.directory.name, f'secret-file.{i}.vgr').write_bytes(frame)
        return Path(self.directory.name, 'secret-file.0.vgr')

    def check(self, *parts, record=None, contrast=False):
        from vg.decoder_v2.impact_totals import impact_report
        view = Inspection(self.inputs(*parts), combat=contrast)
        return impact_report(view, record=record)

    def test_after_marker_before_snapshot_equal_time_and_after_request(self):
        data = header() + marker(3) + row(flag=1) + snapshot() + request() + row(-30)
        report = self.check(data)
        self.assertEqual(report['status'], 'exact')
        self.assertEqual(report['counts']['included'], 1)
        self.assertEqual(report['counts']['after_snapshot'], 1)
        self.assertEqual(report['counts']['after_marker'], 1)
        self.assertEqual(report['counts']['same_time_before'], 1)
        self.assertEqual(report['active_sources'], 1)
        self.assertEqual(report['players'][0]['slot'], 5)
        seq = report['boundary']['snapshot']
        self.assertEqual(seq + 1, report['boundary']['request'])
        self.assertEqual(seq - 1, report['players'][0]['first'])
        self.assertEqual(self.check(data, record=seq+2)['detail']['status'], 'after_snapshot')

    def test_an_adjacent_later_request_is_not_the_boundary(self):
        data = header() + marker() + row() + snapshot() + request(3.25) + row(-1, at=3.25)
        self.assertEqual(self.check(data)['status'], 'exact')

    def test_unknown_non_opponents_and_positive_inputs_are_not_damage(self):
        events = (row(70, 5) + row(0) + row(src=T) + row(src=5) + row(src=888)
                  + row(dst=888) + row(ch=1) + row(-5, 2))
        r = self.check(header() + last(inputs=events, words=(11, 0, 6, 5)))
        self.assertEqual(r['status'], 'exact')
        self.assertEqual(r['counts']['nonnegative'], 2)
        self.assertEqual(r['counts']['same_team'], 2)
        self.assertEqual(r['counts']['not_roster_pair'], 2)
        self.assertEqual(r['players'][0]['by_channel'], [0, 1, 1])
        self.assertIsNone(r['players'][0]['contrast'])

    def test_slot_mismatch_kept_as_a_counterexample(self):
        r = self.check(header() + last(words=(6, 1, 5, 0)))
        self.assertEqual(r['status'], 'mismatch')
        self.assertEqual(r['players'][0]['equal'], [True, False, False, True])
        self.assertEqual(r['exact_sources'], 5)
        self.assertEqual(r['active_exact'], 0)

    def test_detail_contrast_is_an_ordered_projection_not_an_applied_amount(self):
        data = header() + last(inputs=row() + row(), words=(12, 12, 0, 0))
        a = self.check(data, contrast=True)
        first = a['players'][0]['first']
        report = self.check(data, record=first, contrast=True)
        d = report['detail']
        self.assertEqual(d['source'], 'P1')
        self.assertEqual(d['receiver'], 'P4')
        self.assertEqual(d['expected_step']['after'], [6, 6, 0, 0])
        self.assertEqual(d['expected_step']['substitute'], 2)
        self.assertEqual(d['model_step']['after'], [18, 0, 0])
        self.assertEqual(a['players'][0]['contrast']['expected'], [8, 8, 0, 0])
        self.assertEqual(self.check(data, record=first+1)['detail']['expected_step']['before'], [6, 6, 0, 0])
        self.assertIsNone(report['applied_damage'])
        self.assertIsNone(report['kill_credit'])

    def test_death_and_resource_barriers_cut_only_the_model(self):
        for op, width in ((0x0430, 14), (0x0432, 22), (0x0434, 14), (0x041c, 22), (0x041d, 14)):
            body = bytearray(width)
            struct.pack_into('>I', body, 0, T)
            if op == 0x041d:
                body[8] = 1
            data = header() + last(inputs=packet(2, op, body) + row())
            with self.subTest(op=op):
                r = self.check(data, contrast=True)
                self.assertEqual(r['status'], 'exact')
                b = r['players'][0]['contrast']
                self.assertEqual(b['unmodeled_inputs'], 1)
                self.assertFalse(b['different'])

    def test_repeated_header_reanchors_the_pool_model_but_keeps_slot_accumulation(self):
        start = header() + row(at=1) + packet(1, 0x0430, struct.pack('>I10x', T))
        r = self.check(start, header(2) + last(words=(12, 12, 0, 0)), contrast=True)
        self.assertEqual(r['status'], 'exact')
        self.assertEqual(r['players'][0]['contrast']['changed_inputs'], 2)

    def test_structural_vetoes_leave_no_partial_player_results(self):
        for label, suffix in (
            ('marker', row() + snapshot() + request()), ('extra_marker', marker() + last()),
            ('snapshot', marker() + row() + request()), ('no_request', last()[:-16]),
            ('duplicate_snapshot', marker() + row() + snapshot() * 2 + request()),
            ('extra_request', last() + request()), ('width', last() + packet(3, 0x03f1)),
            ('late', last() + packet(4, 7)), ('empty', last(inputs=b'', words=(0,)*4)),
            ('order', marker() + row() + snapshot() + packet(3, 7) + request()),
            ('truncated', last()[:-1]), ('unknown_channel', last(inputs=row(ch=3))),
            ('nan', last(inputs=row(float('nan')))), ('gap', marker(6) + row(at=7) + snapshot(at=7) + request(7)),
            ('duplicate', packet(1, 0x03f2, struct.pack('>8xI110x', S)) + last()),
            ('removed', packet(1, 0x040b, struct.pack('>IxB', T, 0)) + last()),
            ('short', last(inputs=packet(3, 0x041e, bytes(12))))):
            with self.subTest(label=label):
                r = self.check(header() + suffix)
                self.assertEqual(r['status'], 'withheld')
                self.assertFalse(r['players'])
                self.assertTrue(r['reasons'])

    def test_roster_must_be_bound_before_each_part_and_never_swapped(self):
        other = {**TEAMS, S: 2, T: 1}
        for h in (header(2, omit=S), header(2, teams=other), header(2, skin=99),
                  header(2, mode=b'*GameMode_5v5_Ranked*'), row(at=2) + header(2)):
            with self.subTest(section=len(h)):
                self.assertEqual(self.check(header(), h + last())['status'], 'withheld')
        self.assertEqual(self.check(header(mode=b'*GameMode_Test*') + last())['status'], 'withheld')

    def test_cli_privacy_packing_and_recheck(self):
        from vg.decoder_v2.impact_totals import main
        path = self.inputs(header() + header(2) + last())

        def call(*args):
            stdout, stderr = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                code = main([str(path), '--packed', *args])
            joined = stdout.getvalue() + stderr.getvalue()
            for value in (str(self.root), 'secret-file', 'certainly-not', str(S), 'actor_id', 'payload'):
                self.assertNotIn(value, joined)
            return code, stdout.getvalue()
        status, txt = call('--contrast')
        self.assertEqual(status, 0)
        self.assertEqual(json.loads(txt)['status'], 'exact')
        self.assertEqual(call('--record', '-1'), (2, ''))
        with patch.object(Inspection, 'recheck', side_effect=[None, ValueError('secret-file')]):
            self.assertEqual(call(), (2, ''))

    def test_detail_requires_a_real_operand_index(self):
        data = header() + last()
        for at in (0, False, -1, 1000):
            with self.subTest(at=at), self.assertRaises(ValueError):
                self.check(data, record=at)

    def test_adjacent_pool_check_and_equal_payload_do_not_deduplicate(self):
        # Both records enter the same analytics slot. Only the first splits.
        segment = header() + row(at=1) + row(at=1)
        final = header(1.5, pool=0, observed=12) + last(inputs=b'', words=(12, 12, 0, 0))
        total = self.check(segment, final)
        pair = total['players'][0]
        self.assertEqual(pair['inputs'], 2)
        d = self.check(segment, final, record=pair['last'], contrast=True)['detail']
        self.assertEqual(d['previous_identical'], pair['first'])
        self.assertEqual(d['next_observation']['record_delta'], .5)
        self.assertEqual(d['next_observation']['observed'], [12, 0, 0])
        self.assertTrue(d['next_observation']['split_equal'])
        self.assertTrue(d['next_observation']['plain_equal'])
        self.assertFalse(d['next_observation']['different'])
        earlier = self.check(segment, final, record=pair['first'], contrast=True)['detail']
        self.assertEqual(earlier['next_observation'], {'withheld': 'intervening_write'})

    def test_last_step_observation_keeps_the_same_prefix_and_shows_losses(self):
        start = header() + row(at=1)
        seq = self.check(start, header(2) + last(inputs=b''))['players'][0]['first']
        for observed, split, plain in ((18, True, False), (14, False, True), (17, False, False)):
            after = header(2, pool=4 if plain else 0, observed=observed) + last(inputs=b'')
            detail = self.check(start, after, contrast=True, record=seq)['detail']
            link = detail['next_observation']
            self.assertEqual(link['record_delta'], 1.)
            self.assertEqual(link['split_equal'], split)
            self.assertEqual(link['plain_equal'], plain)
            self.assertEqual(link['plain'], [14, 4, 0])
            self.assertTrue(link['different'])

    def test_no_forward_search_for_a_better_time_or_late_baseline(self):
        start = header() + row(at=1)
        for nxt in (1, 2.01):
            after = header(nxt) + marker(3) + snapshot() + request()
            seq = self.check(start, after)['players'][0]['first']
            detail = self.check(start, after, contrast=True, record=seq)['detail']
            self.assertEqual(detail['next_observation'], {'withheld': 'header_time'})
        final = header() + last()
        seq = self.check(final)['players'][0]['first']
        d = self.check(final, record=seq, contrast=True)['detail']
        self.assertEqual(d['next_observation'], {'withheld': 'no_successor'})
        self.assertIsNone(self.check(final, record=seq)['detail']['next_observation'])

    def test_same_time_adjacent_change_vetoes_a_last_step_claim(self):
        write = packet(1, 0x041d, struct.pack('>IfBB4x', T, 0., 0, 0))
        start = header() + row(at=1) + write
        after = header(2, pool=0, observed=18) + last(inputs=b'')
        seq = self.check(start, after)['players'][0]['first']
        detail = self.check(start, after, contrast=True, record=seq)['detail']
        self.assertEqual(detail['next_observation'], {'withheld': 'intervening_write'})

    def test_regular_and_packed_views_agree(self):
        frames = header() + row(at=1), header(2) + last(words=(12, 12, 0, 0))
        from vg.decoder_v2.impact_totals import impact_report
        expected = self.check(*frames, contrast=True)
        packed = Inspection(self.inputs(b''.join(frames)), packed=True, combat=True)
        self.assertEqual(impact_report(packed), expected)

    def test_an_inconsistent_unused_slot_and_a_reserved_player_are_not_accepted(self):
        values = dict.fromkeys(TEAMS, (6, 6, 0, 0))
        payload = analytics(values, teams=TEAMS)
        payload[64+10] = 2
        data = header() + marker() + row() + snapshot(body=payload) + request()
        self.assertEqual(self.check(data)['reasons'], ['ambiguous_unused_slot'])
        teams = {**TEAMS, 0: 2}
        del teams[6]
        data = header(teams=teams) + marker() + row() + snapshot(teams=teams) + request()
        self.assertEqual(self.check(data)['status'], 'withheld')

    def test_exact_all_zero_is_not_measurement_coverage(self):
        report = self.check(header() + last(inputs=row(8), words=(0, 0, 0, 0)))
        self.assertEqual(report['status'], 'withheld')
        self.assertEqual(report['reasons'], ['no_inputs'])
        self.assertEqual(report['players'], [])
