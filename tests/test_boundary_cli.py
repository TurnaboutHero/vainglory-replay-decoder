"""End-to-end synthetic counterexamples. Only the numeric record scope is scored."""
import json
from pathlib import Path
import struct
import tempfile
import unittest

from tests import test_combat_cli
from tests.test_boundary_columns import column
from tests.test_encounter_packed import sample
from tests.test_encounter_windows import entity
from tests.test_event_evidence_cli import header
from tests.test_event_witnesses import action, payload, resource
from tests.test_native_roster import packet
from tests.test_scale_evidence import base, expire, launch, reply, signal
from vg.decoder_v2.record_inspection import Inspection


def seed(t, v):
    block = bytearray(header(t))
    pos = 0
    while pos < len(block):
        width, op = struct.unpack_from('>IH', block, pos + 4)
        if op == 0x03f3:
            start = pos + 10
            struct.pack_into('>f', block, start + 190, 20 + v * 10)
            struct.pack_into('>f', block, start + 202, 40 + v * 10)
            struct.pack_into('>f', block, start + 294, 1 + v)
            struct.pack_into('>f', block, start + 322, 100 + v * 20)
        pos += width + 8
    return bytes(block)


def bump(t, value, *, extra=b'', delay=0., peer=7):
    return (packet(0x0434, payload('II', 7, 1, size=14), t) + extra +
            packet(0x041c, column(39, 0, value, 1, peer), t + delay))


def layers():
    a = seed(0, 0) + bump(1, 120) + expire(2)
    prefix = (seed(3, 1) + packet(*entity(33), 3.1) + packet(*entity(34, 34), 3.1) +
              launch(3.5, 33) + reply(3.75, 33, amount=-25))
    b = prefix + bump(4, 140) + launch(4.25) + reply(4.75, amount=-25 / 1.05) + expire(5)
    return a, b, seed(6, 2) + expire(7)


class BoundaryCli(unittest.TestCase):
    call = test_combat_cli.CombatCli.call

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name, 'toy.0.vgr')

    def prepare(self, *blobs):
        for n, b in enumerate(blobs):
            self.path.with_name(f'toy.{n}.vgr').write_bytes(b)

    def result(self, suffix):
        self.prepare(base() + launch(2.) + suffix + expire(4))
        x = Inspection(self.path, boundaries=True)
        return [x.row(i)['boundary_evidence']['result'] for i in x.select(group='boundary-check')][-1]

    def test_old_miss_and_earlier_increment_are_both_visible(self):
        self.prepare(*layers())
        old = self.call('--scale-evidence', '--group', 'scale-miss')['rows']
        self.assertEqual(len(old), 1)
        self.assertEqual(old[0]['scale_evidence']['check']['test'], 'false')
        data = self.call('--boundary-evidence', '--group', 'boundary-gain')['rows']
        self.assertEqual(len(data), 1)
        result = data[0].pop('boundary_evidence')['result']
        self.assertEqual(data[0], old[0])
        self.assertEqual(result['input_test'], 'true')
        opening = self.call('--boundary-evidence', '--record', result['opening'])['rows'][0]
        p = opening['boundary_evidence']['opening']
        self.assertEqual(p['columns']['delta'], 10)
        self.assertTrue(p['columns']['pair'])
        self.assertAlmostEqual(p['expected'], 25 / 1.05)
        self.assertNotIn('result', opening['boundary_evidence'])
        self.assertIsNone(p['pool'])  # request cut prior resource support
        self.assertNotIn('LOCAL_ONLY_', json.dumps(opening))

    def test_pair_requires_adjacency_time_and_same_subject(self):
        for args in [dict(peer=8), dict(delay=.1), dict(extra=expire(1))]:
            a, b, c = layers()
            self.prepare(seed(0, 0) + bump(1, 120, **args) + expire(2), b, c)
            x = Inspection(self.path, boundaries=True)
            self.assertFalse(list(x.select(group='boundary-gain')))
            self.assertTrue(list(x.select(group='boundary-held')))

    def test_prior_tie_and_opening_tie_never_advance_the_clock(self):
        a, b, c = layers()
        for when in (3.75, 4.25, 4.5, 4.75):
            part = b[:b.index(bump(4, 140))]
            self.prepare(a, part + (bump(when, 140) + launch(4.25) if when <= 4.25 else
                                   launch(4.25) + bump(when, 140)) + reply(4.75) + expire(5), c)
            x = Inspection(self.path, boundaries=True)
            self.assertFalse(list(x.select(group='boundary-adjusted')))

    def test_fixed_clock_never_edits_the_opening_or_uses_the_current_marker(self):
        x = self.result(signal(2.125) + expire(2.25) + reply(2.5))
        self.assertEqual((x['baseline'], x['fixed_test']), ('false', 'true'))
        for suffix, expected in [(signal(2.25) + reply(2.5), 'false'),
                                 (signal(2.1) + reply(2.25), 'withheld'),
                                 (signal(2.1) + reply(2.24), 'unknown'),
                                 (signal(2.1) + expire(2.375) + reply(2.5), 'unknown')]:
            y = self.result(suffix)
            self.assertEqual((y['baseline'], y['fixed_test']), ('false', expected))
        tied = self.result(signal(2.1) + signal(2.1, key=92) + expire(2.25) + reply(2.5))
        self.assertEqual(tied['fixed_test'], 'withheld')

    def test_fixed_risk_retains_losses_and_wrong_replies(self):
        x = self.result(signal(2.1) + expire(2.25) + reply(2.5, amount=-25))
        self.assertEqual((x['baseline'], x['fixed_test']), ('true', 'false'))
        x = self.result(signal(2.1) + expire(2.25) + reply(2.5, peer=8) + reply(2.75))
        self.assertEqual(x['fixed_test'], 'false')
        self.assertIsNone(x['pool'])

    def test_forecast_compares_its_own_prior_state_not_the_reply_step(self):
        self.prepare(base() + packet(*resource(7, 4, 15), 1.75) + launch(2.) +
                     reply(2.125, 33, amount=-20) + reply(2.5, amount=-25) + expire(3))
        x = Inspection(self.path, boundaries=True)
        i = list(x.select(group='boundary-check'))[-1]
        check = x.row(i)['boundary_evidence']['result']['pool']
        self.assertEqual((check['isolated'], check['plain'], check['full']), (False, True, False))
        self.assertEqual(check['bucket'], 'linear')

    def test_same_tick_pool_is_withheld(self):
        self.prepare(base() + packet(*resource(7, 4, 10), 2) + launch(2.) +
                     reply(2.5, amount=-25) + expire(3))
        x = Inspection(self.path, boundaries=True)
        n, = x.select(group='boundary-residual')
        r = x.row(n)['boundary_evidence']['result']
        self.assertEqual(r['pool']['bucket'], 'aux4')
        self.assertIsNone(x.row(r['opening'])['boundary_evidence']['opening']['pool'])

    def test_action_watch_is_independent_of_first_response_and_source(self):
        actors = b''.join(packet(*entity(n, n), 1) for n in (33, 34, 35))
        earlier = launch(1.1, 33, 35) + reply(1.25, 33, 35, -70) + launch(2, 34, 35)
        for suffix, state in [(packet(*action(35, 33), 2.25), 'true'),
                              (packet(*action(35, 34), 2.), 'withheld'),
                              (expire(3) + expire(4) + expire(4.5), 'false')]:
            self.prepare(header(0) + actors + earlier + suffix)
            x = Inspection(self.path, boundaries=True)
            alert, = x.select(group='boundary-alert')
            closed, = x.select(group='boundary-follow')
            self.assertLess(alert, closed)
            check, = x.row(closed)['boundary_evidence']['follow']
            self.assertEqual((check['test'], check['opening']), (state, alert))
            self.assertNotIn('kill_credit', check)

    def test_original_result_contract_and_incomplete_input(self):
        self.prepare(*layers())
        x = Inspection(self.path, boundaries=True)
        legacy = Inspection(self.path, scales=True)
        self.assertTrue(x.schema.endswith('.v11'))
        summary = x.summary()
        self.assertEqual(json.loads(json.dumps(summary)), self.call('--boundary-evidence'))
        new = summary.pop('boundary_evidence')
        self.assertEqual(new['independent_screens'], 0)
        for k in ('applied_damage', 'applied_healing', 'effect', 'shield', 'kill_credit'):
            self.assertIsNone(new[k])
        summary['schema_version'] = legacy.schema
        self.assertEqual(summary, legacy.summary())
        for n in x.select():
            row = x.row(n, snapshot=True)
            row.pop('boundary_evidence', None)
            self.assertEqual(row, legacy.row(n, snapshot=True))
        self.call('--scale-evidence', '--group', 'boundary-gain', fail=True)
        self.call('--boundary-evidence', '--group', 'boundary-gain', '--raw', fail=True)
        self.path.write_bytes(layers()[0] + b'incomplete')
        bad = Inspection(self.path, boundaries=True)
        self.assertEqual(bad.boundaries.unavailable, 'incomplete_framing')
        self.assertFalse(bad.boundaries.rows)

    def test_record_clock_and_segment_cuts_withhold_optional_evidence(self):
        a, b, c = layers()
        for ending in (c + expire(25), c + expire(1)):
            self.prepare(a, b, ending)
            x = Inspection(self.path, boundaries=True)
            self.assertIsNotNone(x.boundaries.unavailable)
            self.assertFalse(x.boundaries.rows)
        self.path.with_name('toy.2.vgr').rename(self.path.with_name('toy.3.vgr'))
        self.path.with_name('toy.3.vgr').write_bytes(c)
        self.assertFalse(Inspection(self.path, boundaries=True).boundaries.rows)

    def test_checkpoint_prefix_survives_later_changes_and_unknowns(self):
        previews, openings = [], []
        for ending in (b'', reply(2.35), signal(2.3, key=93) + reply(2.7), reply(2.5, peer=9)):
            self.prepare(base() + launch(2) + signal(2.1) + expire(2.25) + ending + expire(3.5))
            x = Inspection(self.path, boundaries=True)
            n, = x.select(group='boundary-clock')
            preview, = x.row(n)['boundary_evidence']['checkpoints']
            previews.append(preview)
            openings.append(x.row(preview['opening'])['boundary_evidence'])
        self.assertTrue(all(s == previews[0] for s in previews))
        self.assertTrue(all(s == openings[0] for s in openings))
        self.assertEqual(previews[0]['expected'], 30)
        self.assertNotIn('result', openings[0])

    def test_changed_auxiliary_word_has_no_game_label(self):
        a = seed(0, 0) + packet(*entity(33), 1) + packet(*entity(34, 34), 1)
        a += launch(1.3, 33) + reply(1.5, 33, amount=-25)
        a += packet(0x041c, column(7, 1, 20, owner=7), 2)
        a += launch(2.2) + reply(2.4, amount=-25 / 1.05)
        self.prepare(a)
        x = Inspection(self.path, boundaries=True)
        seq, = x.select(group='boundary-adjusted')
        item = x.row(seq)['boundary_evidence']['opening']
        self.assertFalse(item['columns']['pair'])
        self.assertEqual(item['columns']['delta'], 10)
        self.assertIsNone(item['columns']['learned'])
        self.assertEqual(len(list(x.select(group='boundary-gain'))), 1)

    def test_packed_and_numbered_are_consistent(self):
        a, b = sample()
        self.prepare(a, b)
        normal = Inspection(self.path, boundaries=True)
        other = self.path.with_name('packed.0.vgr')
        other.write_bytes(a + b)
        packed = Inspection(other, packed=True, boundaries=True)
        self.assertEqual(normal.boundaries.summary(), packed.boundaries.summary())
        self.assertEqual(normal.boundaries.rows, packed.boundaries.rows)

    def test_unsupported_capacity_holds_pool_without_dropping_first_input(self):
        sample = bytearray(base() + launch(2) + reply(2.5, amount=-25))
        pos = 0
        while pos < len(sample):
            width, op = struct.unpack_from('>IH', sample, pos + 4)
            if op == 0x03f3:
                struct.pack_into('>f', sample, pos + 10 + 54, 0.25)
            pos += width + 8
        self.prepare(sample)
        x = Inspection(self.path, boundaries=True)
        at = list(x.select(group='boundary-check'))[-1]
        r = x.boundaries.rows[at]['result']
        p = x.boundaries.rows[r['opening']]['opening']
        self.assertEqual(r['baseline'], 'true')
        self.assertEqual(p['pool_hold'], 'unsupported_snapshot')
        self.assertIsNone(p['pool'])
        self.assertIsNone(r['pool'])
        self.assertIn(r['opening'], x.select(group='boundary-held'))

    def test_unpaired_request_at_section_end_cannot_teach_next_interval(self):
        a, b, c = layers()
        self.prepare(a + packet(0x0434, payload('II', 7, 1, size=14), 2.5), b, c)
        x = Inspection(self.path, boundaries=True)
        self.assertFalse(list(x.select(group='boundary-adjusted')))
        self.assertTrue(list(x.select(group='boundary-held')))

    def test_find_timing_and_pool_regressions_independently(self):
        self.prepare(base() + launch(2.) + signal(2.1) + expire(2.25) + reply(2.5, amount=-25))
        x = Inspection(self.path, boundaries=True)
        loss, = x.select(group='boundary-clock-loss')
        self.assertEqual(x.row(loss)['boundary_evidence']['result']['baseline'], 'true')
        self.assertFalse(list(x.select(group='boundary-loss')))
        self.assertFalse(list(x.select(group='boundary-clock-gain')))
        for middle, wanted in [(reply(2.125, 33, amount=-20), 'loss'), (b'', 'gain')]:
            self.prepare(base() + packet(*resource(7, 4, 15), 1.75) + launch(2.) +
                         middle + reply(2.5, amount=-25) + expire(3))
            x = Inspection(self.path, boundaries=True)
            event, = x.select(group='boundary-pool-' + wanted)
            self.assertEqual(event in x.select(group='boundary-residual'), wanted == 'gain')
            self.assertFalse(list(x.select(group='boundary-clock-loss')))
