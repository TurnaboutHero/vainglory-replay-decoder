"""Real decoder path over synthetic numbered series. No owner material."""

import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from tests.test_history_data import fixture, labels
from tests.test_match_timeline import end
from tests.test_native_inventory import anchor, packet
from vg.decoder_v2 import history_ingest as intake
from vg.decoder_v2.history_catalog import export, index, search, summary, verify
from vg.decoder_v2.history_data import collect_history
from vg.decoder_v2.history_export import HistoryExport
from vg.decoder_v2.history_sources import snapshot
from vg.decoder_v2.history_storage import connect


class CatalogTests(unittest.TestCase):
    def setUp(self):
        owner = tempfile.TemporaryDirectory()
        self.addCleanup(owner.cleanup)
        self.root = Path(owner.name)
        self.db = self.root / 'owner.db'

    def reviewed(self, paths, *observations, **opts):
        return intake.ingest(self.db, paths, observations=labels(self.root, *observations),
                             screens=self.root / 'screens', **opts)

    def test_renamed_copy_reversed_inputs_have_one_content_id_and_two_locations(self):
        a, _ = fixture(self.root, label='별빛')
        b = self.root / 'moved.0.vgr'
        b.write_bytes(a.read_bytes())
        scope = snapshot(a).scope
        results = []
        for paths in ([a, b, a], [b, a], [a]):
            report = intake.ingest(self.db, paths, private_names=True)
            with connect(self.db) as db:
                self.assertEqual(db.execute('SELECT scope,match_date FROM recordings').fetchall(), [(scope, None)])
                self.assertEqual(db.execute('SELECT count(DISTINCT locator_sha256) FROM sightings').fetchone(), (2,))
                self.assertEqual(db.execute('SELECT count(*) FROM participants').fetchone(), (6,))
                results.append((index(db), search(db, '별'), hashlib.sha256(self.db.read_bytes()).digest()))
            self.assertEqual(report['inserted'], int(len(results) == 1))
            self.assertEqual(report['new_sightings'], 2 if len(results) == 1 else 0)
        self.assertEqual(len(results[0][1]), 2)
        self.assertEqual(results[1:], results[:1] * 2)
        self.assertNotIn(b'moved.0.vgr', self.db.read_bytes())

    def test_extension_is_a_new_snapshot_but_not_a_new_proven_match(self):
        a, obs = fixture(self.root)
        first = snapshot(a)
        intake.ingest(self.db, [a])
        with connect(self.db) as db:
            original = db.execute('SELECT id,scope,parsed_at,endpoint FROM recordings').fetchone()
        folder = self.root / 'copy'
        folder.mkdir()
        copy = folder / 'more.0.vgr'
        copy.write_bytes(a.read_bytes())
        (folder / 'more.1.vgr').write_bytes(anchor(190, 190, b'*GameMode_HF_Ranked*'))
        second = snapshot(copy)
        self.assertNotEqual(first.scope, second.scope)
        intake.ingest(self.db, [copy])
        with connect(self.db) as db:
            self.assertEqual(db.execute('SELECT id,scope,parsed_at,endpoint FROM recordings WHERE id=1').fetchone(),
                             original)
            self.assertEqual({r[0] for r in db.execute('SELECT scope FROM recordings')}, {first.scope, second.scope})
            self.assertEqual(summary(db)['reasons'], {'unresolved_overlap': 2})
            self.assertFalse(index(db)['games'])
        self.reviewed([a], obs)
        with connect(self.db) as db:
            self.assertEqual([g['stage'] for g in index(db)['games']], ['final'])
            self.assertEqual(summary(db)['reasons'], {'unresolved_overlap': 1})

    def test_changed_file_in_same_location_keeps_both_scopes_for_review(self):
        a, _ = fixture(self.root)
        intake.ingest(self.db, [a])
        a, _ = fixture(self.root, size=5)
        intake.ingest(self.db, [a])
        with connect(self.db) as db:
            self.assertEqual(summary(db)['reasons'], {'unresolved_overlap': 2})
            self.assertEqual(db.execute('SELECT count(*) FROM sightings').fetchone(), (2,))

    def test_history_bytes_match_including_mid_cutoff_and_unavailable_server_fields(self):
        a, x = fixture(self.root, middle=True)
        b, y = fixture(self.root, 'other', 5)
        y.update(winner_side='orange', winner_basis='documented_screen_side')
        self.reviewed([a, b], x, y, private_names=True)
        docs = {}
        expected, _ = collect_history([a, b], labels(self.root, x, y), self.root / 'screens',
                                      private_names=True, on_match=docs.__setitem__)
        with connect(self.db) as db:
            self.assertEqual(verify(db)['counts'], expected['counts'])
            self.assertEqual(index(db, private_names=True), expected)
            self.assertEqual(search(db, '별')[0]['tick'], expected['games'][0]['at']['tick'])
            for fmt in ('json', 'html', 'zip'):
                writer = HistoryExport(fmt)
                if fmt != 'json':
                    for alias, doc in docs.items():
                        writer.add(alias, doc)
                self.assertEqual(export(db, fmt, private_names=True), writer.finish(expected))
            for g in json.loads(export(db, 'json'))['games']:
                self.assertTrue(all(p['display_name'] is None for p in g['players']))
                self.assertIsNone(g['match_date'])
                self.assertIsNone(g['winner'])
                self.assertIsNone(g['duration_seconds'])
                self.assertIsNone(g['server_result'])
            coverage = summary(db)['coverage']
            self.assertEqual(coverage['game.screen_winner_team']['documented'], 1)
            self.assertEqual(coverage['player.kills']['screen_checked'], 16)
            self.assertEqual(coverage['player.net_worth']['recorded'], 16)
            self.assertEqual(coverage['game.winner']['missing'], 2)
            self.assertEqual(coverage['game.mode']['recorded'], 2)
            self.assertEqual(coverage['game.labeled_version']['missing'], 2)
            self.assertEqual(coverage['game.record_time']['recorded'], 2)
            self.assertEqual(coverage['game.projected_game_time']['derived'], 2)
            self.assertEqual(coverage['game.requested_game_time']['missing'], 1)

    def test_literal_unicode_matches_stay_scoped_and_never_return_a_label(self):
        name = "Ｂ %_가  름'"
        a, _ = fixture(self.root, label=name)
        b, _ = fixture(self.root, 'other', 5, label=name)
        intake.ingest(self.db, [a, b], private_names=True)
        with connect(self.db) as db:
            for term in ('가', '  b   %_가 ', "%_", "름'"):
                hits = search(db, term)
                self.assertEqual([(h['id'], h['player']) for h in hits],
                                 [(m, p) for m in ('M001', 'M002') for p in ('P1', 'P2')])
                self.assertNotIn(name, str(hits))
            self.assertFalse(search(db, "' OR 1=1 --"))
            with self.assertRaises(ValueError):
                search(db, '   ')
            self.assertEqual(summary(db)['selected_by_stage'], {'recorded': 2})
            self.assertEqual(summary(db)['decoder_only'], 2)
            self.assertIsNone(summary(db)['unique_match_count'])
            self.assertNotIn('screen_checked', summary(db)['coverage']['player.kills'])

    def test_opposite_documented_sides_survive_separate_batches_and_local_remapping(self):
        a, x = fixture(self.root, token=b'one')
        b, y = fixture(self.root, 'other', extra=packet(189, 0xffff), token=b'one')
        x.update(winner_side='orange', winner_basis='documented_screen_side')
        y.update(winner_side='blue', winner_basis='documented_screen_side')
        for row in y['rows']:
            row['side'] = 'orange' if row['side'] == 'blue' else 'blue'
        self.reviewed([a], x)
        self.reviewed([b], y)
        with connect(self.db) as db:
            self.assertEqual(summary(db)['reasons'], {'conflicting_observations': 2})
            self.assertFalse(index(db)['games'] or search(db, 'P1'))

    def test_alternative_cut_same_observations_does_not_double_count_coverage(self):
        a, x = fixture(self.root)
        b, y = fixture(self.root, 'other', extra=packet(189, 0xffff))
        self.reviewed([a, b], x, y)
        with connect(self.db) as db:
            self.assertEqual(summary(db)['reasons'], {'same_observations': 1})
            self.assertEqual(len(search(db, 'P1')), 1)
            self.assertEqual(summary(db)['coverage']['player.kills']['total'], 6)

    def test_unresolved_representative_does_not_orphan_a_clean_copy(self):
        a, _ = fixture(self.root)
        b, _ = fixture(self.root, 'other', extra=packet(189, 0xffff))
        c, _ = fixture(self.root, 'another', extra=packet(190, 0xffff))
        intake.ingest(self.db, [a, b, c])
        fixture(self.root, size=5)
        intake.ingest(self.db, [a])
        with connect(self.db) as db:
            data = index(db)
            self.assertEqual([g['id'] for g in data['games']], ['M002'])
            self.assertEqual(data['inputs'][2]['copy_of'], 'M002')

    def test_no_end_is_withheld_and_not_a_zero_measurement(self):
        a, _ = fixture(self.root)
        a.write_bytes(a.read_bytes()[:-len(end(189))])
        intake.ingest(self.db, [a])
        with connect(self.db) as db:
            self.assertEqual(summary(db)['reasons'], {'missing_end': 1})
            self.assertEqual(summary(db)['coverage'], {})
            self.assertFalse(index(db)['games'])
            self.assertEqual(verify(db)['counts']['included'], 0)

    def test_clock_without_projection_does_not_count_as_mapped(self):
        a, _ = fixture(self.root)
        (self.root / 'local.1.vgr').write_bytes(anchor(190, 400, b'*GameMode_HF_Ranked*'))
        intake.ingest(self.db, [a])
        with connect(self.db) as db:
            coverage = summary(db)['coverage']
            self.assertEqual(coverage['game.record_time']['available'], 1)
            self.assertEqual(coverage['game.projected_game_time']['missing'], 1)
            self.assertEqual(coverage['game.projected_game_time']['available'], 0)

    def test_altered_section_metadata_fails_verification_retry_and_export(self):
        a, _ = fixture(self.root)
        intake.ingest(self.db, [a])
        with connect(self.db, write=True) as db:
            db.execute('UPDATE sections SET bytes=bytes+1')
        with connect(self.db) as db:
            for check in (verify, lambda con: export(con, 'json')):
                with self.assertRaisesRegex(ValueError, 'snapshot_checksum'):
                    check(db)
        with self.assertRaisesRegex(ValueError, 'snapshot_checksum'):
            intake.ingest(self.db, [a])

    def test_verification_checks_projection_and_cached_view(self):
        a, _ = fixture(self.root)
        intake.ingest(self.db, [a])
        with connect(self.db, write=True) as db:
            db.execute("UPDATE participants SET normalized='changed'")
            with self.assertRaisesRegex(ValueError, 'projection'):
                verify(db)
            db.execute("UPDATE participants SET normalized=''")
            db.execute("UPDATE timelines SET sha256='not the original'")
            with self.assertRaisesRegex(ValueError, 'damaged_timeline'):
                verify(db)
