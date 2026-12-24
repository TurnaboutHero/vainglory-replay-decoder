"""Synthetic single- and multiple-recording comparisons."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from tests.test_growth_export import recording
from tests.test_flow_export import sample
from tests.test_match_timeline import end
from tests.test_native_inventory import packet
from vg.core.stat_evidence import frame_scope
from vg.decoder_v2.comparison_inputs import collect
from vg.decoder_v2.match_timeline import decode_timeline


class InputTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.screens = self.root / 'screens'
        self.screens.mkdir()
        self.manifest = self.root / 'private.json'

    def make(self, name='private', data=None):
        p = self.root / (name + '.0.vgr')
        p.write_bytes(recording()[0] if data is None else data)
        return p

    def obs(self, p, token=b'screen'):
        screen = self.screens / (str(len(list(self.screens.iterdir()))) + '.png')
        screen.write_bytes(token)
        d = decode_timeline(p)
        entries = {v['key']: {} for v in d['players']}
        for c in d['changes']:
            if 'player' in c:
                entries[c['player']].update(c['values'])
        rows = []
        for player in d['players']:
            k = player['key']
            state = entries[k]
            rows.append(dict(player=k, side='blue' if player['team'] == 1 else 'orange',
                             kills=state['kills'], deaths=state['deaths'], assists=state['assists'],
                             cs=state['minion_kills'], slots=len(state['items'])))
        return dict(replay_scope=frame_scope([(0, p.read_bytes())]), stage='final', rows=rows,
                    screen_sha256=hashlib.sha256(token).hexdigest())

    def selected(self, paths, *observations):
        self.manifest.write_text(json.dumps(dict(schema_version='vg.comparison-observations.v1',
                                                 observations=observations)))
        return collect(paths, self.manifest, self.screens)[0]

    def test_byte_identical_copy_or_repeated_path_is_counted_once(self):
        p = self.make()
        other = self.make('copy')
        data, _, _ = collect([p, p, other])
        self.assertEqual(len(data['games']), 1)
        self.assertEqual(data['counts']['duplicate'], 2)
        self.assertEqual([r['reason'] for r in data['inputs'][1:]], ['same_recording'] * 2)
        self.assertTrue(all(r['copy_of'] == 'M001' for r in data['inputs'][1:]))
        body = json.dumps(data)
        for token in ('private', str(self.root), 'scope:', 'sha256:', 'native_actor_id', 'instance_id'):
            self.assertNotIn(token, body)

    def test_alternate_recordings_with_documented_same_match_do_not_double_count(self):
        p = self.make()
        q = self.make('second', p.read_bytes() + packet(190, 0xffff))
        a, b = self.obs(p), self.obs(q, b'other screen')
        for obs in (a, b):
            obs.update(match_reference_sha256='a' * 64, match_source='documented_match')
        data = self.selected([p, q], a, b)
        self.assertEqual((len(data['games']), data['counts']['duplicate']), (1, 1))
        self.assertEqual(data['inputs'][1]['reason'], 'same_match')
        self.assertNotIn('a' * 64, json.dumps(data))
        a.update(winner_side='blue', winner_basis='documented_screen_side')
        b.update(winner_side='orange', winner_basis='documented_screen_side')
        conflict = self.selected([p, q], a, b)
        self.assertFalse(conflict['cohorts'])
        self.assertEqual([v['reason'] for v in conflict['inputs']], ['conflicting_observations'] * 2)

    def test_same_screen_opposite_winners_even_if_both_map_to_team_one(self):
        p = self.make()
        q = self.make('other', p.read_bytes() + packet(190, 0xffff))
        a, b = self.obs(p), self.obs(q)
        a.update(winner_side='blue', winner_basis='documented_screen_side')
        b.update(winner_side='orange', winner_basis='documented_screen_side')
        for row in b['rows']:
            row['side'] = 'orange' if row['side'] == 'blue' else 'blue'
        b['rows'].reverse()
        for paths in ([p, q], [q, p]):
            for observations in ((a, b), (b, a)):
                with self.subTest(first=paths[0].stem, winner=observations[0]['winner_side']):
                    data = self.selected(paths, *observations)
                    self.assertEqual([r['reason'] for r in data['inputs']], ['conflicting_observations'] * 2)
                    self.assertFalse(data['games'] or data['cohorts'])

        # Another screen can have a different viewpoint. Both still document team one.
        b['screen_sha256'] = self.obs(q, b'another view')['screen_sha256']
        data = self.selected([p, q], a, b)
        self.assertEqual((data['counts']['duplicate'], data['games'][0]['winner']), (1, 1))

    def test_same_screen_missing_or_repeated_winner_does_not_create_a_conflict(self):
        p = self.make()
        q = self.make('other', p.read_bytes() + packet(190, 0xffff))
        a, b = self.obs(p), self.obs(q)
        a.update(winner_side='orange', winner_basis='documented_screen_side')
        for repeated in (False, True):
            if repeated:
                b.update(winner_side='orange', winner_basis='documented_screen_side')
            data = self.selected([q, p, p], b, a)
            self.assertEqual((data['counts']['included'], data['counts']['duplicate']), (1, 2))
            self.assertEqual(data['cohorts'][0]['known_winners'], 1)
            self.assertEqual(data['games'][0]['winner'], 2)

    def test_screen_reuse_and_explicit_unmatched_cases(self):
        p = self.make()
        q = self.make('second', p.read_bytes() + packet(190, 0xffff))
        a, b = self.obs(p), self.obs(q)
        data = self.selected([p, q], a, b)
        self.assertEqual(data['counts']['duplicate'], 1)
        b['stage'] = 'mismatch'
        data = self.selected([p, q], a, b)
        self.assertEqual(data['inputs'][1]['reason'], 'screen_mismatch')
        self.assertEqual(data['counts']['excluded'], 1)
        self.assertEqual(data['counts']['duplicate'], 0)
        self.assertEqual(self.selected([p, q], a)['inputs'][1]['reason'], 'not_reviewed')

    def test_wrong_screen_or_wrong_roster_cannot_supply_a_winner(self):
        p = self.make()
        a = self.obs(p)
        a.update(winner_side='orange', winner_basis='documented_screen_side')
        self.assertEqual(self.selected([p], a)['games'][0]['winner'], 2)
        a['rows'][0]['kills'] += 1
        self.assertEqual(self.selected([p], a)['inputs'][0]['reason'], 'screen_mismatch')
        a['screen_sha256'] = 'e' * 64
        self.assertEqual(self.selected([p], a)['inputs'][0]['reason'], 'screen_missing')
        with self.assertRaises(ValueError):
            self.selected([p], a, a)

    def test_unequal_copies_of_a_filename_survive_when_both_match_content_and_modes_differ(self):
        p = self.make()
        q = self.root / 'other' / p.name
        q.parent.mkdir()
        q.write_bytes(recording(5)[0])
        d = collect([self.root])[0]
        self.assertEqual(sorted(g['size'] for g in d['cohorts']), [3, 5])
        self.assertEqual(d['counts']['included'], 2)
        self.assertNotIn('private', json.dumps(d))

    def test_missing_end_empty_orphan_and_missing_section_are_separate_from_good_data(self):
        self.make('a', sample()[0])
        self.make('b', b'')
        (self.root / 'c.1.vgr').write_bytes(end(100))
        self.make('d')
        (self.root / 'd.2.vgr').write_bytes(end(200))
        self.make('e')
        data = collect([self.root])[0]
        self.assertEqual(data['counts']['excluded'], 4)
        self.assertEqual(len(data['games']), 1)
        self.assertEqual([r['reason'] for r in data['inputs'][:4]],
                         ['missing_end', 'replay_empty', 'missing_start', 'replay_gap'])

    def test_mid_screen_gap_excludes_only_the_unreachable_sample(self):
        p = self.make(data=sample()[0] + packet(260, 0xffff))
        q = self.make('other', recording(5)[0])
        a, b = self.obs(p), self.obs(q, b'other')
        a.update(stage='mid', at_game_time=210)
        data = self.selected([p, q], a, b)
        self.assertEqual(data['inputs'][0]['reason'], 'ambiguous_time')
        self.assertEqual([g['id'] for g in data['games']], ['M002'])
        self.assertEqual([c['size'] for c in data['cohorts']], [5])

    def test_soft_content_collision_with_different_bytes_is_held_for_review(self):
        p = self.make()
        q = self.make('trailing', p.read_bytes() + packet(189, 0xffff))
        d = collect([p, q])[0]
        self.assertEqual(d['counts']['duplicate'], 1)
        self.assertEqual(d['inputs'][1]['reason'], 'same_observations')
        self.assertIsNone(d['games'][0]['winner'])

    def test_only_opt_in_pages_follow_a_local_player_link(self):
        from tests.test_timeline_view import Page
        from vg.decoder_v2.timeline_view import render_timeline

        p = self.make()
        doc = decode_timeline(p)
        plain = render_timeline(doc, include_growth=True)
        data, pages, _ = collect([p, p], linked=True)
        self.assertEqual(list(pages), ['M001'])
        self.assertNotIn('location.hash', plain)
        self.assertIn('location.hash', pages['M001'])
        self.assertEqual(Page(plain).scripts[:-1], Page(pages['M001']).scripts[:-1])
        self.assertEqual(data, collect([p, p])[0])
        with self.assertRaises(ValueError):
            render_timeline(doc, linked_player=True)

    def test_explicit_evidence_inputs_require_unique_json_keys_and_unchanged_sources(self):
        from vg.core.replay_output import ReplayOutputError

        p = self.make()
        a = self.obs(p)
        self.selected([p], a)
        with self.assertRaises(ValueError):
            collect([p], self.manifest)
        _, _, guard = collect([p], self.manifest, self.screens)
        self.manifest.write_text('{"observations":[],"observations":[],"schema_version":"vg.comparison-observations.v1"}')
        with self.assertRaises(ReplayOutputError):
            guard.recheck()
        with self.assertRaisesRegex(ValueError, 'duplicate_observation_key'):
            collect([p], self.manifest, self.screens)
        a.update(match_source='hero_name', match_reference_sha256='d' * 64)
        self.assertEqual(self.selected([p], a)['inputs'][0]['reason'], 'invalid_evidence')

    def test_documented_copies_across_different_modes_are_quarantined(self):
        p = self.make()
        q = self.make('larger', recording(5)[0])
        d = self.selected([p, q], self.obs(p), self.obs(q))
        self.assertEqual(d['counts']['excluded'], 2)
        self.assertTrue(all(r['reason'] == 'conflicting_observations' for r in d['inputs']))
        self.assertFalse(d['games'])
