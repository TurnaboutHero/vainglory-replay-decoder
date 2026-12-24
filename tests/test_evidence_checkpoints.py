"""A fresh counter can re-establish a review baseline without changing the timeline."""

import json
from pathlib import Path
import tempfile
import unittest

from tests.test_match_timeline import end
from tests.test_native_stats import attribute, packet, resource
from tests.test_player_state_actor_evidence import create_recording
from tests.test_player_state_service import state_snapshot
from tests.test_screen_evidence import add_clip, case, manifest
from vg.decoder_v2.review_evidence import main


class CheckpointTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        _, ids = create_recording(3)
        self.a, self.b = ids[0], ids[3]

    def review(self, records, *, gap_end=16, cutoff=None):
        tail = (packet(gap_end, 0xffff) + records + packet(18, 0xffff)
                + attribute(19, entity=self.a) + attribute(19, index=42, entity=self.b)
                + packet(20, 0xffff) + end(21))
        _, obs = case(self.root, tail=tail)
        if cutoff is None or cutoff >= 19:
            obs['rows'][0]['kills'] += 1
            obs['rows'][3]['deaths'] += 1
            obs['review']['team_kills'][0] += 1
        if cutoff is not None:
            obs.update(stage='mid', at_game_time=cutoff)
            obs['review'].update(banner='in_play')
        obs['review']['display_seconds'] = 21 if cutoff is None else cutoff
        add_clip(self.root, obs).update(seconds=[18, 19, 20], before=[1, 2], after=[2, 3])
        target = self.root / 'out.json'
        self.assertEqual(main([str(self.root), '--screens', str(self.root / 'screens'),
                               '--observations', str(manifest(self.root, obs)),
                               '--format', 'json', '-o', str(target)]), 0)
        data = json.loads(target.read_bytes())
        game, = data['games']
        event, = game['events']
        return game, event, data['agreement']['counter_bracket']

    def test_equal_snapshot_or_direct_assignment_restores_both_baselines(self):
        for records in (state_snapshot(17, self.a, counters=(1, 1, 0, 0))
                        + state_snapshot(17, self.b, counters=(3, 2, 0, 0)),
                        attribute(17, 1, mode=1, entity=self.a) + attribute(17, 2, 42, mode=1, entity=self.b)):
            with self.subTest(size=len(records)):
                game, event, check = self.review(records)
                self.assertEqual(game['gaps'], 1)
                self.assertEqual(event['alignment'], 'bracketed')
                self.assertEqual(event['counter_check'], 'matched')
                self.assertEqual((check['compared'], check['matched']), (1, 1))
                self.assertEqual([w['record_time'] for w in game['windows']], [4, 9, 19])
                window = game['windows'][-1]
                self.assertEqual((window['pattern'], window['increments']), ('same_tick', 2))
                self.assertEqual([(c['player'], c['field'], c['before'], c['after']) for c in window['changes']],
                                 [('P1', 'kills', 1, 2), ('P4', 'deaths', 2, 3)])
                self.assertIsNone(event['prediction'])

    def test_carried_values_cannot_refresh_either_counter(self):
        records = (resource(17, index=14, entity=self.a) + resource(17, index=14, entity=self.b)
                   + attribute(17, 0, entity=self.a) + attribute(17, 0, 42, entity=self.b))
        game, event, check = self.review(records)
        self.assertEqual([w['record_time'] for w in game['windows']], [4, 9])
        self.assertEqual((event['counter_check'], check['compared']), ('insufficient', 0))

    def test_only_directly_observed_fields_return_after_a_gap(self):
        # P4's kill count is visible again, but its death count disagrees.
        records = (attribute(17, 1, mode=1, entity=self.a) * 2
                   + state_snapshot(17, self.b, counters=(3, 99, 0, 0)))
        game, event, check = self.review(records)
        window = game['windows'][-1]
        self.assertEqual((window['record_time'], window['increments']), (19, 1))
        self.assertEqual([c['player'] for c in window['changes']], ['P1'])
        self.assertEqual((event['counter_check'], check['compared']), ('insufficient', 0))

    def test_screen_prefix_excludes_future_observations_and_half_clips(self):
        records = attribute(17, 1, mode=1, entity=self.a) + attribute(17, 2, 42, mode=1, entity=self.b)
        for cutoff, times in ((16, [4, 9]), (18, [4, 9]), (19, [4, 9, 19]), (20, [4, 9, 19])):
            with self.subTest(cutoff=cutoff):
                game, event, check = self.review(records, cutoff=cutoff)
                self.assertEqual([w['record_time'] for w in game['windows']], times)
                if cutoff < 20:
                    self.assertEqual((event['reason'], check['compared']), ('outside_prefix', 0))
                else:
                    self.assertEqual((event['counter_check'], check['matched']), ('matched', 1))

    def test_exactly_five_seconds_preserves_existing_baselines(self):
        game, event, _ = self.review(b'', gap_end=15)
        self.assertEqual((game['gaps'], event['counter_check']), (0, 'matched'))
