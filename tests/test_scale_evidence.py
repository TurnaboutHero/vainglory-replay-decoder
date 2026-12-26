"""Invented counterexamples through the public CLI. No client or saved recording."""
import gzip
import json
from pathlib import Path
import struct
import tempfile
import unittest

from tests import test_combat_cli
from tests.test_encounter_packed import sample
from tests.test_encounter_windows import entity
from tests.test_event_evidence_cli import header
from tests.test_event_witnesses import resource, shot, signed
from tests.test_native_roster import packet
from tests.test_score_evidence import expire
from tests.test_status_windows import edit, mark
from vg.decoder_v2.record_inspection import Inspection


def signal(at, actor=34, key=91, timer=1., width=22):
    return mark(at, key, owner=actor, peer=33, kind=217, width=width, timer=timer)


def launch(at, source=34, peer=7, scalar=50, effect=8):
    op, body = shot(source, source, peer, scalar, kind=79)
    buf = bytearray(body)
    struct.pack_into('>I', buf, 4, effect)
    return packet(op, buf, at)


def reply(at, source=34, peer=7, amount=-30):
    return packet(*signed(peer, source, amount, code=5), at)


def base():
    return (header(0) + packet(*entity(33), 1) + packet(*entity(34, 34), 1) +
            launch(1.3, 33) + reply(1.5, 33, amount=-25))


def illustration():
    return (base() + signal(2) + launch(2.2) + reply(2.4) +
            launch(3.1) + signal(3.15, key=92) + reply(3.2) +
            launch(3.5) + reply(3.7, peer=8) + reply(3.8) + expire(4))


class ScaleCLI(unittest.TestCase):
    call = test_combat_cli.CombatCli.call

    def setUp(self):
        space = tempfile.TemporaryDirectory()
        self.addCleanup(space.cleanup)
        self.path = Path(space.name, 'toy.0.vgr')
        self.path.write_bytes(illustration())

    def read(self, suffix):
        self.path.write_bytes(base() + suffix + expire(5))
        x = Inspection(self.path, scales=True)
        return [x.row(i)['scale_evidence']['check'] for i in x.select(group='scale-check')][-1]

    def test_existing_miss_new_forecast_loss_and_wrong_direction(self):
        prior = self.call('--encounter-evidence', '--group', 'launch-check')['rows']
        self.assertEqual([r['encounter_evidence']['launch_check']['scale_test'] for r in prior],
                         ['unknown', 'false', 'true', 'false'])
        rows = self.call('--scale-evidence', '--group', 'scale-check')['rows']
        checks = [r['scale_evidence']['check'] for r in rows]
        self.assertEqual([v['change'] for v in checks], ['unknown', 'gain', 'loss', 'miss'])
        self.assertEqual(checks[1]['controls']['reverse'], 'false')
        self.assertEqual(checks[1]['controls']['receiver'], 'false')
        self.assertEqual(checks[2]['diagnostic_test'], 'true')
        self.assertEqual(checks[2]['test'], 'false')
        self.assertTrue(checks[2]['signal_change'])
        self.assertEqual(checks[3]['direction'], 'false')
        self.assertEqual(checks[3]['test'], 'false')
        self.assertEqual(checks[3]['actual_spawn'], rows[3]['encounter_evidence']['launch_check']['actual_spawn'])
        self.assertEqual(checks[3]['step']['before'][0], 150)
        self.assertEqual(len(self.call('--scale-evidence', '--group', 'scale-direction')['rows']), 1)
        self.assertEqual(len(self.call('--scale-evidence', '--group', 'scale-transition')['rows']), 1)

    def test_v9_is_unchanged_including_unselected_records_and_unknowns(self):
        old = Inspection(self.path, encounters=True)
        x = Inspection(self.path, scales=True)
        d = x.summary()
        self.assertTrue(d['schema_version'].endswith('.v10'))
        self.assertEqual(json.loads(json.dumps(d)), self.call('--scale-evidence'))
        meta = d.pop('scale_evidence')
        self.assertEqual(meta['counts']['change.loss'], 1)
        for name in ('applied_damage', 'applied_healing', 'shield', 'effect', 'kill_credit'):
            self.assertIsNone(meta[name])
        d['schema_version'] = old.schema
        self.assertEqual(d, old.summary())
        for i in x.select():
            row = x.row(i, snapshot=True)
            row.pop('scale_evidence', None)
            self.assertEqual(row, old.row(i, snapshot=True))
        self.assertEqual(list(x.select(group='launch-review')), list(old.select(group='launch-review')))
        with self.assertRaises(ValueError):
            list(old.select(group='scale-open'))
        self.call('--encounter-evidence', '--group', 'scale-check', fail=True)
        self.call('--scale-evidence', '--group', 'scale-check', '--raw', fail=True)

    def test_prefix_immutability_no_same_tick_or_late_rescue(self):
        snapshots = []
        for extra in (b'', signal(2.4) + reply(2.6), reply(2.2), reply(2.6, amount=40)):
            self.path.write_bytes(base() + launch(2.2) + extra + expire(4))
            x = Inspection(self.path, scales=True)
            last = list(x.select(group='scale-open'))[-1]
            snapshots.append(x.row(last)['scale_evidence'])
        self.assertTrue(all(s == snapshots[0] for s in snapshots))
        self.assertEqual(snapshots[0]['opening']['expected'], 25)
        self.assertNotIn('check', snapshots[0])
        tie = self.read(signal(2) + launch(2) + reply(2))
        self.assertEqual(tie['test'], 'withheld')
        self.assertEqual(tie['source']['same_stamp'], 1)
        self.assertEqual(tie['source']['state'], 'unseen')
        self.assertEqual(self.read(launch(2) + reply(2.1, amount=25))['test'], 'false')

    def test_later_observation_is_frozen_for_the_next_anchor_only(self):
        self.path.write_bytes(base() + launch(2) + signal(2.1) + reply(2.3) +
                              launch(2.6, 33) + reply(2.8, 33, amount=-25))
        x = Inspection(self.path, scales=True)
        _, first, second = [x.row(n)['scale_evidence']['check'] for n in x.select(group='scale-check')]
        self.assertEqual((first['test'], first['diagnostic_test']), ('false', 'true'))
        self.assertEqual((second['test'], second['controls']['both_launch']), ('true', 'false'))

    def test_control_direction_form_change_and_ambiguous_marker(self):
        a = self.read(signal(2, actor=7) + launch(2.1) + reply(2.2))
        self.assertEqual((a['test'], a['controls']['receiver']), ('false', 'true'))
        for suffix in (signal(2, timer=float('nan')), signal(2) + edit(2.1, 0x445, key=91, owner=34),
                       signal(2) + signal(2.2), signal(2, width=26), signal(2) + signal(2, key=92)):
            result = self.read(suffix + launch(2.4) + reply(2.6))
            self.assertEqual(result['test'], 'withheld')
            self.assertEqual(result['baseline'], 'false')
        self.assertEqual(self.read(launch(2.4, effect=1) + reply(2.6))['change'], 'held')

    def test_prior_same_stamp_other_sender_and_reduced_pool_are_diagnostics(self):
        result = self.read(packet(*resource(7, 4, 15), 1.7) + launch(2) +
                           reply(2.1, 33, amount=5) + reply(2.1, amount=-25))
        self.assertTrue(result['different_sender'])
        self.assertEqual(result['same_stamp_previous'], result['step']['previous'])
        self.assertEqual(result['test'], 'true')
        self.assertEqual(result['step']['before'], [130, 15, 0])
        self.assertEqual(result['step']['predicted'], [120, 0, 0])

    def test_unknown_v9_stays_unknown_even_with_other_receiver_support(self):
        raw = (header(0) + b''.join(packet(*entity(e, e), 1) for e in (33, 34, 35, 36, 37)) +
               launch(1.1, 33, 35) + reply(1.3, 33, 35, -25) +
               signal(1.5) + launch(1.6, 34, 36) + reply(1.7, 34, 36, -30) +
               launch(2, 33, 37) + reply(2.1, 33, 37, -25))
        self.path.write_bytes(raw)
        x = Inspection(self.path, scales=True)
        seq, = x.select(group='scale-transfer')
        row = x.row(seq)['scale_evidence']['check']
        self.assertEqual((row['baseline'], row['test']), ('unknown', 'unknown'))
        self.assertEqual((row['transfer_test'], row['transfer_control']), ('true', 'false'))
        support = x.row(row['opening'])['scale_evidence']['opening']['transfer']
        self.assertEqual(len(set(support['inputs'])), 2)
        self.assertTrue(all(n < row['opening'] for n in support['inputs']))

    def test_invalid_width_does_not_reuse_samples_across_uncertain_input(self):
        prefix = (header(0) + b''.join(packet(*entity(e, e), 1) for e in (33, 34, 35, 36, 37)) +
                  launch(1.1, 33, 35) + reply(1.3, 33, 35, -25) +
                  launch(1.6, 34, 36) + reply(1.7, 34, 36, -25))
        for opcode in (0x041e, 0x040d, 0x041d):
            with self.subTest(opcode=opcode):
                self.path.write_bytes(prefix + packet(opcode, bytes(2), 1.8) +
                                      packet(*entity(38, 38), 1.9) + packet(*entity(39, 39), 1.9) +
                                      launch(2, 38, 39) + reply(2.1, 38, 39, -25))
                x = Inspection(self.path, scales=True)
                self.assertFalse(list(x.select(group='scale-transfer')))
                self.assertEqual(len(list(x.select(group='scale-check'))), 3)

    def test_reversed_peer_or_after_marker_cannot_adjust_prior_sender(self):
        # A peer mention at +4 is not an observation on that actor's +0.
        z = mark(2, 91, owner=33, peer=34, kind=217, width=22, timer=1.)
        check = self.read(z + launch(2.1) + reply(2.5))
        self.assertEqual((check['source']['state'], check['test']), ('unseen', 'false'))
        check = self.read(signal(2) + launch(3) + reply(3.25))
        self.assertEqual((check['test'], check['controls']['stale']), ('false', 'true'))

    def test_signed_values_and_direction_cannot_be_chosen_by_magnitude(self):
        for amount, peer in [(30, 7), (0, 7), (-30, 8)]:
            check = self.read(signal(2) + launch(2.1) + reply(2.5, peer=peer, amount=amount) + reply(2.6))
            self.assertEqual(check['test'], 'false')
            self.assertEqual(check['diagnostic_test'], 'false')
        check = self.read(signal(2) + launch(2.1) + reply(2.5, amount=float('nan')))
        self.assertEqual(check['test'], 'withheld')

    def test_gzip_export_and_intersection(self):
        out = self.path.with_name('checks.jsonl.gz')
        self.call('--scale-evidence', '--format', 'jsonl', '--group', 'scale-gain', '-o', out)
        with gzip.open(out, 'rt', encoding='utf8') as f:
            stream = f.read()
        for s in ('LOCAL_ONLY_', 'wire_hex', str(self.path)):
            self.assertNotIn(s, stream)
        _, row = map(json.loads, stream.splitlines())
        self.assertEqual(row['scale_evidence']['check']['test'], 'true')
        self.assertEqual(self.call('--scale-evidence', '--group', 'scale-gain',
                                   '--tick', row['tick'], '--opcode', '0x41e')['rows'], [row])
        self.assertEqual(self.call('--scale-evidence', '--group', 'scale-gain',
                                   '--stop-before', row['seq'])['rows'], [])
        self.call('--scale-evidence', '--format', 'jsonl', '-o', out, fail=True)

    def test_packed_modes_and_fragment_boundaries(self):
        for mode in (b'HF_Ranked', b'Aral_Casual', b'5v5_Ranked'):
            first, last = sample(mode)
            first += packet(*entity(33), 2.1) + packet(*entity(34, 34), 2.1) + signal(2.5, timer=10)
            first += launch(2.6) + reply(2.8)
            mid = last.index(packet(*signed(7, 8, -150), 6))
            last = last[:mid] + packet(*entity(34, 34), 5.1) + launch(5.2) + reply(5.4) + last[mid:]
            self.path.write_bytes(first + last)
            x = Inspection(self.path, packed=True, scales=True)
            two = self.path.with_name('split.0.vgr')
            two.write_bytes(first)
            two.with_name('split.1.vgr').write_bytes(last)
            y = Inspection(two, scales=True)
            self.assertEqual(x.scales.rows, y.scales.rows)
            _, final = [x.scales.rows[n]['opening'] for n in x.select(group='scale-open')]
            self.assertEqual(final['source']['state'], 'unseen')
            self.assertEqual(final['reason'], 'no_history')
            a, b = [x.book.position(n) for n in x.select(group='scale-check')]
            self.assertAlmostEqual(a.record_time, 2.8, places=5)
            self.assertEqual(a.projected_time, a.record_time)
            self.assertAlmostEqual(b.record_time, 5.4, places=5)
            self.assertAlmostEqual(b.projected_time, 3.4, places=5)

    def test_no_unsupported_or_repaired_numeric_rows(self):
        for tail in (expire(1), expire(30), b'bad'):
            self.path.write_bytes(illustration() + tail)
            x = Inspection(self.path, scales=True)
            self.assertIsNotNone(x.summary()['scale_evidence']['unavailable'])
            self.assertFalse(x.scales.rows)
            self.assertFalse(list(x.select(group='scale-check')))
