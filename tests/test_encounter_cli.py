"""Synthetic, recording-local v9 evidence through both user entry points."""
import gzip
import json
from pathlib import Path
import tempfile
import unittest

from tests import test_combat_cli
from tests.test_encounter_windows import entity
from tests.test_event_evidence_cli import example, extended_example, header
from tests.test_event_witnesses import shot, signed
from tests.test_native_roster import packet
from tests.test_score_evidence import expire
from vg.decoder_v2.record_inspection import Inspection


def launches():
    return (header(0) + packet(*entity(33, 0), 1) + packet(*entity(34, 15), 1) +
            packet(*shot(0, 0, 7, 50, kind=79), 2) + packet(*signed(7, 33, -25), 2.2) +
            packet(*shot(15, 15, 7, 100, kind=79), 3) + packet(*signed(7, 34, -50), 3.3) +
            packet(*shot(0, 0, 7, 100, kind=79), 4) + packet(*signed(8, 33, -40), 4.2) +
            packet(*shot(15, 15, 7, 100, kind=79), 5) + packet(*signed(7, 34, -50), 5) +
            expire(8))


class EncounterCLI(unittest.TestCase):
    call = test_combat_cli.CombatCli.call

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name, 'case.0.vgr')
        self.other = self.path.with_name('case.1.vgr')
        self.write(example())

    def write(self, data):
        for i, src in enumerate(data):
            self.path.with_name('case.' + str(i) + '.vgr').write_bytes(src)

    def test_preserves_every_v8_row_including_unchanged_and_summary(self):
        a, b = Inspection(self.path, events=True), Inspection(self.path, encounters=True)
        summary = b.summary()
        self.assertEqual(self.call('--encounter-evidence'), json.loads(json.dumps(summary)))
        self.assertTrue(summary['schema_version'].endswith('.v9'))
        self.assertIsNone(summary.pop('encounter_evidence')['windows']['kill_credit'])
        summary['schema_version'] = a.schema
        self.assertEqual(summary, a.summary())
        for i in range(len(a.book)):
            row = b.row(i, snapshot=True)
            row.pop('encounter_evidence', None)
            self.assertEqual(row, a.row(i, snapshot=True))
        self.call('--event-evidence', '--group', 'encounter-result', fail=True)
        with self.assertRaises(ValueError):
            list(a.select(group='launch-check'))
        self.assertEqual(list(a.select(group='contact-multi')), list(b.select(group='contact-multi')))

    def test_observation_then_check_with_ordered_state_and_jump_refs(self):
        x = Inspection(self.path, encounters=True)
        n, = x.select(group='encounter-multi')
        r, = x.select(group='encounter-result')
        self.assertLess(n, r)
        o = self.call('--encounter-evidence', '--record', n)['rows'][0]['encounter_evidence']['opening']
        self.assertNotIn('k_player', o)
        self.assertEqual(o['candidate'], 'P2')
        self.assertEqual(o['action_test'], 'true')
        self.assertEqual(o['inputs'][0]['after'][0], 0)
        self.assertEqual(o['before']['P2']['kills']['value'], 0)
        self.assertIsNone(o['before']['P2']['ready'])
        self.assertEqual(o['start']['seq'], o['inputs'][0]['seq'])
        self.assertEqual(o['capture_record_seconds'], [0, 12])
        self.assertIsNone(o['replay_display_seconds'])
        result = self.call('--encounter-evidence', '--group', 'encounter-result')['rows'][0]
        row = result['encounter_evidence']['result']
        self.assertEqual(row['opening'], n)
        self.assertEqual([c['kind'] for c in row['counters']], ['D', 'K', 'A'])
        self.assertEqual([c['write_test'] for c in row['counters']], ['true'] * 3)
        self.assertEqual(row['k_test'], 'true')
        self.assertEqual(row['controls']['last'], 'false')
        self.assertEqual(row['after']['P2']['kills']['value'], 1)
        self.assertEqual(row['after']['P3']['assists']['value'], 1)
        self.assertEqual(row['through']['seq'], row['counters'][-1]['seq'])
        self.assertLess(row['through']['seq'], r)
        self.assertIsNone(row['kill_credit'])
        self.assertEqual(row['screen_test'], 'unknown')
        self.assertNotIn('LOCAL_ONLY_', json.dumps(result))
        self.assertEqual(x.book.position(n).tick, row['through']['tick'])
        self.assertEqual([e['tie'] for e in row['counters']], sorted(e['tie'] for e in row['counters']))

    def test_launch_selectors_and_private_stream(self):
        self.path.write_bytes(launches())
        x = Inspection(self.path, encounters=True)
        for key, size in [('launch-check', 4), ('launch-scale', 2), ('launch-review', 1),
                          ('launch-held', 1), ('launch-open', 4)]:
            self.assertEqual(len(list(x.select(group=key))), size, key)
        dest = self.path.with_name('evidence.jsonl.gz')
        self.call('--encounter-evidence', '--group', 'launch-check', '--format', 'jsonl', '-o', dest)
        with gzip.open(dest, 'rt') as f:
            stream = f.read()
        self.assertNotIn('LOCAL_ONLY_', stream)
        self.assertNotIn('wire_hex', stream)
        rows = [json.loads(line) for line in stream.splitlines()]
        self.assertEqual([r['encounter_evidence']['launch_check']['scale_test'] for r in rows[1:]],
                         ['unknown', 'true', 'false', 'withheld'])

    def test_unsupported_missing_gap_and_malformed_are_structural_holds(self):
        for what in ('clock', 'missing', 'gap', 'tail'):
            with self.subTest(what=what):
                a, b = example()
                self.write((a, b))
                if what == 'clock':
                    self.other.write_bytes(b + expire(1))
                elif what == 'missing':
                    self.other.rename(self.path.with_name('case.2.vgr'))
                elif what == 'gap':
                    self.other.write_bytes(b + expire(23))
                else:
                    self.other.write_bytes(b + b'zz')
                x = Inspection(self.path, encounters=True)
                self.assertIsNotNone(x.summary()['encounter_evidence']['unavailable'])
                self.assertFalse(x.encounters.indices())
                self.assertFalse(list(x.select(group='encounter-open')))
                if what == 'missing':
                    self.path.with_name('case.2.vgr').rename(self.other)

    def test_units_and_peer_controls_cannot_become_attack_types(self):
        self.write(extended_example())
        x = Inspection(self.path, encounters=True)
        self.assertTrue(list(x.select(group='encounter-held')))
        for n in x.select(group='encounter-open'):
            o = x.row(n)['encounter_evidence']['opening']
            for name in ('applied_damage', 'healing', 'absorption', 'attack_kind', 'cast', 'coordinates'):
                self.assertIsNone(o[name])

    def test_v8_denominator_is_not_the_number_of_all_multi_input_actions(self):
        x = Inspection(self.path, encounters=True)
        n, = x.select(group='encounter-baseline')
        self.assertEqual(list(x.select(group='encounter-unresolved')), [])
        c = x.row(n)['encounter_evidence']['baseline']
        self.assertEqual(c['status'], 'bound')
        self.assertEqual(c['k_test'], 'true')
        self.assertEqual(c['action_test'], 'true')
        opening = x.row(c['opening'])['encounter_evidence']['opening']
        self.assertEqual(c['boundary'], opening['boundary'])
        self.assertIsNone(c['kill_credit'])
        self.assertEqual(x.summary()['encounter_evidence']['baseline'], {'bound': 1})
        head, tail = example()
        for kind, extra in [('no_usable_boundary', b''), ('outside_tied', packet(*signed(7, 7, -200), 6))]:
            marker = packet(*signed(7, 8, -131), 6)
            self.write((head.replace(marker, extra + packet(*signed(7, 8, -3), 6)), tail))
            y = Inspection(self.path, encounters=True)
            unseen, = y.select(group='encounter-unresolved')
            a = y.row(unseen)['encounter_evidence']['baseline']
            self.assertEqual(a['status'], kind)
            self.assertEqual(a['k_test'], 'withheld')
            if extra:
                self.assertEqual(a['boundary_relation'], 'self')
            self.assertIsNone(a['kill_credit'])

    def test_offline_directory_is_opt_in_reuses_groups_and_never_embeds_display_names(self):
        import base64
        from vg.decoder_v2.encounter_index import ENCOUNTER_GROUPS
        from vg.decoder_v2.record_view import package, render

        old = Inspection(self.path, events=True)
        self.assertNotIn('encounterPanel', render(old))
        self.assertNotIn('encounters', package(old))
        x = Inspection(self.path, encounters=True)
        data = package(x)
        sparse = json.loads(gzip.decompress(base64.b64decode(data['encounters'])))
        self.assertEqual(set(sparse['groups']), set(ENCOUNTER_GROUPS))
        self.assertEqual(dict(sparse['rows']), {n: x.encounters.row(n) for n in x.encounters.indices()})
        for key in ENCOUNTER_GROUPS:
            self.assertEqual(sparse['groups'][key], list(x.select(group=key)))
        html = self.path.with_name('example.html')
        self.call('--format', 'html', '--encounter-evidence', '-o', html)
        body = html.read_text('utf8')
        self.assertEqual(body, render(x))
        self.assertIn('전투 구간', body)
        self.assertNotIn('LOCAL_ONLY_', body)
        self.assertNotIn('<script src', body)
        self.assertIn('v.tie + 1', body)
        self.assertIn('c.tie + 1', body)
