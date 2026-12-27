"""Exercise source scoping, abstentions and provenance on numbered synthetic VGRs."""
import json
from pathlib import Path
import tempfile
import unittest

from tests.test_history_data import fixture, labels
from tests.test_native_inventory import anchor
from tests.test_native_stats import resource
from vg.decoder_v2.hero_store import analyze, patch_evidence
from vg.decoder_v2.history_catalog import index
from vg.decoder_v2.history_ingest import ingest
from vg.decoder_v2.history_storage import connect


class HeroStoreTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / 'test.sqlite3'

    def review(self, paths, *rows):
        ingest(self.path, paths, observations=labels(self.root, *rows), screens=self.root / 'screens',
               private_names=True)

    def report(self, **kwargs):
        with connect(self.path) as db:
            return analyze(db, **kwargs)

    def patches(self, *rows):
        p = self.root / 'patches.json'
        p.write_text(json.dumps(dict(schema_version='vg.history-patches.v1', patches=rows)))
        return patch_evidence(p)

    def test_no_input(self):
        with connect(self.path, write=True):
            pass
        result = self.report()
        self.assertFalse(result['cohorts'])
        self.assertFalse(result['history']['games'])

    def test_two_sources_reversed_keep_one_scoped_selection_and_no_names_by_default(self):
        a, obs = fixture(self.root, label='구름')
        b = self.root / 'moved.0.vgr'
        b.write_bytes(a.read_bytes())
        for i, paths in enumerate(([a, b], [b, a])):
            self.path = self.root / f'test{i}.db'
            self.review(paths, obs)
            result = self.report()
            self.assertEqual(result['history']['counts']['total'], 1)
            self.assertEqual(result['cohorts'][0]['rows'], 6)
            raw = json.dumps(result, ensure_ascii=False)
            for forbidden in ('구름', obs['screen_sha256'], obs['replay_scope'], str(self.root), 'moved.0.vgr'):
                self.assertNotIn(forbidden, raw)
            self.assertIn('구름', json.dumps(self.report(private_names=True), ensure_ascii=False))
            if not i:
                expected = result
            else:
                self.assertEqual(result, expected)

    def test_extended_copy_not_independent_and_unreviewed_groups_withheld(self):
        a, obs = fixture(self.root)
        b = self.root / 'later.0.vgr'
        b.write_bytes(a.read_bytes())
        (self.root / 'later.1.vgr').write_bytes(anchor(190, 190, b'*GameMode_HF_Ranked*'))
        ingest(self.path, [a, b])
        result = self.report()
        self.assertFalse(result['cohorts'])
        self.assertEqual(result['reasons'], {'unresolved_overlap': 2})
        self.review([a], obs)
        checked = self.report()
        self.assertEqual(checked['cohorts'][0]['recordings'], 1)
        self.assertEqual(checked['reasons'], {'unresolved_overlap': 1})

    def test_reversed_tied_screen_copies_choose_consistent_source_without_borrowing(self):
        a, x = fixture(self.root, 'a')
        b, y = fixture(self.root, 'b', extra=resource(189, 8, 7, entity=70000), token=b'test a')
        outputs = []
        for n, paths in enumerate(([a, b], [b, a])):
            self.path = self.root / f'run{n}.db'
            self.review(paths, x, y)
            data = self.report()
            self.assertEqual(data['history']['counts']['duplicate'], 1)
            self.assertEqual(data['cohorts'][0]['recordings'], 1)
            outputs.append(data['cohorts'][0]['heroes'][0]['metrics'])
        self.assertEqual(*outputs)

    def test_modes_mid_clipping_and_documented_sides_do_not_supply_wins(self):
        a, x = fixture(self.root)
        b, y = fixture(self.root, 'b', 5, middle=True)
        x.update(winner_side='orange', winner_basis='documented_screen_side')
        self.review([a, b], x, y)
        data = self.report()
        self.assertEqual(len(data['cohorts']), 2)
        self.assertEqual(sum(c['screen_sides'] for c in data['cohorts']), 1)
        self.assertNotIn('win_rate', json.dumps(data))
        self.assertTrue(all(w['reason'] == 'outside' for w in data['windows']['M002']))
        self.assertTrue(all(c['patch'] is None for c in data['cohorts']))
        with connect(self.path) as db:
            self.assertEqual(data['history'], index(db))

    def test_generic_version_label_alone_cannot_supply_a_patch(self):
        a, obs = fixture(self.root)
        obs['version'] = dict(value='2.9', source='explicit_label')
        self.review([a], obs)
        self.assertIsNone(self.report()['cohorts'][0]['patch'])
        proof = dict(replay_scope=obs['replay_scope'], screen_sha256=obs['screen_sha256'],
                     patch='2.9', source='visible_patch_on_paired_screen')
        result = self.report(patches=self.patches(proof))
        self.assertEqual(result['cohorts'][0]['patch'], '2.9')
        self.assertIsNone(result['history']['games'][0]['patch'])
        for override in (dict(patch='2.10'), dict(replay_scope='sha256:' + '1'*64),
                         dict(screen_sha256='2'*64), dict(source='filename'), dict(patch='latest'),
                         dict(extra='extra')):
            with self.assertRaises(ValueError):
                self.report(patches=self.patches(dict(proof, **override)))
        with self.assertRaises(ValueError):
            self.patches(proof, proof)

    def test_decoder_only_and_unsupported_patch_evidence(self):
        a, obs = fixture(self.root)
        ingest(self.path, [a])
        result = self.report()
        self.assertEqual(result['cohorts'][0]['stage'], 'recorded')
        self.assertEqual(result['cohorts'][0]['heroes'][0]['metrics']['kills']['checked'], 0)
        with self.assertRaises(ValueError):
            self.report(patches=self.patches(dict(replay_scope=obs['replay_scope'],
                                                    screen_sha256=obs['screen_sha256'], patch='1.2',
                                                    source='visible_patch_on_paired_screen')))

    def test_mode_size_conflict_is_auditable_but_does_not_enter_comparison(self):
        a, _ = fixture(self.root)
        original = anchor(0, 0, b'*GameMode_HF_Ranked*')
        self.assertTrue(a.read_bytes().startswith(original))
        a.write_bytes(anchor(0, 0, b'*GameMode_5v5_Ranked*') + a.read_bytes()[len(original):])
        ingest(self.path, [a])
        data = self.report()
        self.assertFalse(data['cohorts'])
        self.assertEqual(data['reasons'], {'unresolved_roster': 1})
        self.assertEqual(data['history']['counts']['included'], 0)

    def test_conflicting_documented_sides_and_changed_provenance(self):
        a, x = fixture(self.root)
        b, y = fixture(self.root, 'b', extra=resource(189, 8, 7, entity=70000), token=b'test local')
        x.update(winner_side='blue', winner_basis='documented_screen_side')
        y.update(winner_side='orange', winner_basis='documented_screen_side')
        self.review([a, b], x, y)
        self.assertFalse(self.report()['cohorts'])
        with connect(self.path, write=True) as db:
            db.execute("UPDATE observations SET grade='screen_checked' WHERE field='items'")
        with self.assertRaisesRegex(ValueError, 'inconsistent_projection'):
            self.report()
