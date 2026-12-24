"""Independent visual event labels, never inferred from paired deltas."""

import copy
import hashlib
import unittest

from vg.decoder_v2.evidence_events import CounterIndex, review_events, frame_owners


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def clip(kind='kill', second=4, tag='a'):
    return dict(kind=kind, team_size=3, status='observed', continuous=True, both_rosters_checked=True, clock_basis='screen_seconds',
                frames=[digest(tag + n) for n in '123'], seconds=[second - 2, second, second + 2])


def kill(**values):
    row = dict(clip(), cue='kill_feed', killer='P1', victim='P2',
               killer_side='blue', victim_side='orange', before=[1, 4], after=[2, 5])
    return dict(row, **values)


def objective(target='kraken', **values):
    row = dict(clip('objective'), cue='objective_label', target=target,
               transition='captured', credited_side='blue')
    return dict(row, **values)


def write(tick, player, **values):
    return dict(tick=tick, player=player, values=values)


def timeline():
    return dict(clock=dict(status='accepted', ticks=[[0, i + 100., float(i)] for i in range(11)]),
                players=[dict(key='P1', team=2), dict(key='P2', team=1), dict(key='P3', team=1)],
                changes=[write(0, 'P1', kills=1), write(1, 'P2', deaths=4),
                         write(4, 'P1', kills=2), write(4, 'P2', deaths=5)])


class EventTests(unittest.TestCase):
    def setUp(self):
        self.doc = timeline()
        self.game = dict(stage='final', size=3, mode='GameMode_HF_Ranked', at=dict(tick=10))
        self.sides = {'blue': 2, 'orange': 1}
        self.other = []

    def review(self, *events, missing=()):
        items = [(1, e) for e in events] + [(2, e) for e in self.other]
        images = {i for _, e in items for i in e.get('frames', [])} - set(missing)
        index = CounterIndex(self.doc, self.game['at']['tick'])
        return review_events(index, self.game, self.sides, list(events), images, frame_owners(items, set()))

    def test_even_unique_synchronous_changes_never_generate_a_pair(self):
        self.assertEqual(self.review()['events'], [])
        ix = CounterIndex(self.doc, 10)
        self.assertEqual(len(ix.windows), 1)
        row = ix.windows[0]
        self.assertEqual((row['tick'], row['record_time'], row['projected_game_time']), (4, 104, 4))
        self.assertEqual(row['increments'], 2)
        self.assertNotIn('killer', row)
        self.assertNotIn('victim', row)

    def test_group_last_reachable_tick_and_quarantine_correction(self):
        self.doc['clock']['ticks'][5] = [1, 104, 4.0]
        self.doc['changes'].extend([write(5, 'P1', kills=1), write(5, 'P1', kills=3)])
        row, = CounterIndex(self.doc, 10).windows
        self.assertEqual(row['tick'], 5)
        self.assertEqual(row['increments'], 1)
        self.assertEqual(row['changes'][0]['status'], 'multiple_writes')
        self.assertEqual(self.review(kill())['events'][0]['counter_check'], 'ambiguous')

    def test_gap_resets_baseline_and_never_connects_events(self):
        for tick in self.doc['clock']['ticks'][3:]:
            tick[1] += 6
        self.assertFalse(CounterIndex(self.doc, 10).windows)
        self.assertEqual(self.review(kill())['events'][0]['alignment'], 'gap')

    def test_checkpoints_respect_gaps_and_inclusive_section_ties(self):
        ticks = self.doc['clock']['ticks']
        ticks[2:] = [[0, 110, 10], [1, 110, 10], [1, 111, 11], [1, 112, 12],
                     [1, 120, 20], [1, 121, 21]]
        self.doc['changes'] += [write(7, 'P1', kills=3), write(7, 'P2', deaths=6)]
        # The first two observations share a cutoff. The later section is
        # outside a prefix ending at tick 2. Nothing carries across gap two.
        writes = [(1, 111, 'P1', 'kills', 2), (1, 111, 'P2', 'deaths', 5),
                  (1, 121, 'P1', 'kills', 3), (1, 121, 'P2', 'deaths', 6)]
        checks = [(0, 110, 'P1', 'kills', 1), (1, 110, 'P2', 'deaths', 4)] + writes
        self.assertFalse(CounterIndex(self.doc, 2, observations=checks).windows)
        row, = CounterIndex(self.doc, 7, observations=checks).windows
        self.assertEqual((row['tick'], row['increments']), (4, 2))
        # A first checkpoint alongside a change cannot create a unit window.
        checks = [(1, 111, 'P1', 'kills', 1), (1, 111, 'P2', 'deaths', 5)] + writes
        self.assertFalse(CounterIndex(self.doc, 7, observations=checks).windows)

    def test_equal_reads_are_not_corrections_but_a_return_to_baseline_is(self):
        for tick in self.doc['clock']['ticks'][3:]:
            tick[1] += 6
        for counts, status in (((1, 2, 2), 'unit'), ((1, 2, 2, 1), 'multiple_writes')):
            with self.subTest(counts=counts):
                checks = [(0, 109, 'P1', 'kills', 1)] + [(0, 110, 'P1', 'kills', n) for n in counts]
                row, = CounterIndex(self.doc, 10, observations=checks).windows
                self.assertEqual(row['changes'][0]['status'], status)

    def test_unusable_checkpoints_do_not_create_windows(self):
        for tick in self.doc['clock']['ticks'][3:]:
            tick[1] += 6
        checks = [(0, 109, 'P1', 'kills', None), (0, 109, 'P2', 'deaths', True),
                  (0, 109, 'P3', 'kills', 1), (1, 109, 'P1', 'kills', 1),
                  (0, 110, 'P1', 'kills', 2), (0, 110, 'P2', 'deaths', 5)]
        self.assertFalse(CounterIndex(self.doc, 10, observations=checks).windows)

    def test_late_roster_does_not_refresh_a_pre_gap_snapshot_or_expose_early_changes(self):
        for tick in self.doc['clock']['ticks'][2:]:
            tick[1] += 6
        # P1 became visible at 109. Its first value could have been read before the gap.
        self.doc['changes'][0] = write(3, 'P1', kills=1)
        final = [(0, 110, 'P1', 'kills', 2)]
        carried = [(0, 100, 'P1', 'kills', 1)] + final
        self.assertFalse(CounterIndex(self.doc, 10, observations=carried).windows)
        fresh = [(0, 108, 'P1', 'kills', 0), (0, 109, 'P1', 'kills', 1)] + final
        row, = CounterIndex(self.doc, 10, observations=fresh).windows
        self.assertEqual((row['record_time'], row['increments']), (110, 1))

    def test_reset_multi_and_initial_snapshot_not_unit_changes(self):
        self.doc['changes'] += [write(5, 'P1', kills=0), write(7, 'P1', kills=5)]
        rows = CounterIndex(self.doc, 10).windows
        self.assertEqual([r['increments'] for r in rows], [2, 0, 0])
        self.assertEqual([r['changes'][0]['status'] for r in rows[1:]], ['decrease', 'jump'])

    def test_roster_binding_and_counter_consistency_are_distinct(self):
        r, = self.review(kill())['events']
        self.assertEqual((r['status'], r['counter_check'], r['alignment']), ('observed', 'matched', 'bracketed'))
        self.assertEqual(r['killer_team'], 2)
        self.assertEqual(r['ticks'], [2, 4, 6])
        self.assertNotIn('frames', r)
        self.assertIsNone(r['prediction'])
        r, = self.review(kill(before=[2, 4], after=[3, 5]))['events']
        self.assertEqual((r['status'], r['counter_check']), ('observed', 'mismatch'))

    def test_two_counter_increments_cannot_disambiguate_a_busy_window(self):
        self.doc['changes'].insert(2, write(1, 'P3', deaths=0))
        self.doc['changes'].append(write(4, 'P3', deaths=1))
        r, = self.review(kill())['events']
        self.assertEqual((r['status'], r['counter_check']), ('observed', 'ambiguous'))

    def test_missing_frames_alias_conflicts_and_no_feed_are_not_observations(self):
        for e in (kill(victim='P1'), kill(killer='P99'), kill(killer_side='orange'),
                  kill(continuous=False), kill(before=[True, 4]), kill(after=[3, 5]),
                  kill(seconds=[2, 4, 4]), kill(cue='same_tick'), kill(frames=['a'] * 3)):
            with self.subTest(e=e):
                r, = self.review(e)['events']
                self.assertEqual(r['status'], 'ambiguous')
                self.assertNotIn('victim', r)
        r, = self.review(kill(), missing=kill()['frames'][1:])['events']
        self.assertEqual((r['status'], r['reason']), ('ambiguous', 'missing_frames'))

    def test_duplicate_evidence_and_conflicts_are_counted_separately(self):
        data = self.review(kill(), copy.deepcopy(kill()))
        self.assertEqual((len(data['events']), data['duplicates']), (1, 1))
        for r in self.review(kill(), kill(victim='P3'))['events']:
            self.assertEqual((r['status'], r['reason']), ('ambiguous', 'frame_conflict'))
        self.other = [kill()]
        self.assertEqual(self.review(kill())['events'][0]['reason'], 'frame_conflict')

    def test_clock_offset_and_projection_failures_do_not_erase_the_manual_cue(self):
        for t in self.doc['clock']['ticks']:
            t[2] += 1
        r, = self.review(kill())['events']
        self.assertEqual((r['status'], r['counter_check']), ('observed', 'timing_mismatch'))
        self.doc['clock']['ticks'][6][2] = 4.5
        self.assertEqual(self.review(kill())['events'][0]['alignment'], 'ambiguous_clock')
        self.doc['clock']['status'] = 'record_order_only'
        self.assertEqual(self.review(kill())['events'][0]['alignment'], 'unmapped')

    def test_mid_screen_accepts_no_post_cutoff_observations(self):
        self.game.update(stage='mid', at=dict(tick=3))
        self.assertFalse(CounterIndex(self.doc, 3).windows)
        row, = self.review(kill())['events']
        self.assertEqual((row['status'], row['reason']), ('ambiguous', 'outside_prefix'))
        self.assertNotIn('killer', row)

    def test_objective_action_and_team_are_explicit_and_mode_scoped(self):
        self.assertEqual(self.review(objective('blackclaw'))['events'][0]['reason'], 'mode_or_transition')
        self.game.update(size=5, mode='GameMode_5v5_Ranked')
        row, = self.review(objective('blackclaw', team_size=5, credited_side=None))['events']
        self.assertEqual(row['status'], 'observed')
        self.assertIsNone(row['credited_team'])
        self.assertIsNone(row['prediction'])
        self.assertEqual(self.review(objective())['events'][0]['status'], 'ambiguous')
        for t in ('turret', 'vain_crystal', 'armory'):
            self.assertEqual(self.review(objective(t, transition='destroyed', team_size=5))['events'][0]['credited_team'], 2)
        self.assertEqual(self.review(objective('ghostwing', transition='defeated', team_size=5))['events'][0]['status'], 'observed')
        self.game.update(size=3, mode='GameMode_Blitz')
        self.assertEqual(self.review(objective())['events'][0]['status'], 'ambiguous')

    def test_terminal_cues_never_follow_from_a_missing_crystal(self):
        self.assertEqual(self.review()['events'], [])
        for cue in ('crystal_shards', 'surrender_message', 'missing_crystal'):
            row, = self.review(dict(clip('ending'), cue=cue))['events']
            self.assertEqual(row['status'], 'ambiguous' if cue == 'missing_crystal' else 'observed')
            self.assertIsNone(row['prediction'])
        self.game.update(stage='mid')
        self.assertEqual(self.review(dict(clip('ending'), cue='crystal_shards'))['events'][0]['status'], 'ambiguous')

    def test_unsupported_notes_are_never_copied(self):
        for label in ('ambiguous', 'not_covered'):
            event = dict(kind='kill', status=label, victim='sensitive-note')
            result = self.review(event)['events'][0]
            self.assertEqual(result['status'], label)
            self.assertNotIn('sensitive-note', str(result))

    def test_attestation_uses_screen_seconds_and_both_rosters(self):
        for e in (kill(both_rosters_checked=False), kill(clock_basis='record_seconds')):
            r, = self.review(e)['events']
            self.assertEqual((r['status'], r['reason']), ('ambiguous', 'unbound_clip'))

    def test_same_moment_different_exports_or_incompatible_ends_are_contested(self):
        second = kill(**clip(tag='different'))
        results = self.review(kill(), second)['events']
        self.assertEqual([r.get('reason') for r in results], ['label_conflict'] * 2)
        alternatives = [dict(clip('ending', tag=t), cue=t) for t in ('crystal_shards', 'surrender_message')]
        self.assertTrue(all(r['status'] == 'ambiguous' for r in self.review(*alternatives)['events']))

    def test_intervening_updates_cannot_claim_a_timing_match(self):
        self.doc['changes'][2]['tick'] = 5
        self.assertEqual(self.review(kill())['events'][0]['counter_check'], 'timing_mismatch')
        self.doc['changes'][2]['tick'] = 6
        self.assertEqual(self.review(kill())['events'][0]['counter_check'], 'ambiguous')

    def test_hole_or_split_record_second_in_the_frame_clock(self):
        self.doc['clock']['ticks'][4][2] = 5
        self.assertEqual(self.review(kill())['events'][0]['alignment'], 'missing_second')
        self.doc['clock']['ticks'][4] = [1, 103, 4]
        self.assertEqual(self.review(kill())['events'][0]['alignment'], 'ambiguous_clock')

    def test_review_cannot_borrow_a_clip_with_aliases_in_another_layout(self):
        for size in (None, 5, True, 3.0):
            r, = self.review(kill(team_size=size))['events']
            self.assertEqual(r['status'], 'ambiguous')
            self.assertNotIn('killer', r)

    def test_disagreeing_game_clocks_at_a_shared_record_cutoff_withhold_projection(self):
        self.doc['clock']['ticks'][5] = [1, 104, 5.]
        point, = CounterIndex(self.doc, 10).windows
        self.assertEqual((point['tick'], point['record_time']), (5, 104.))
        self.assertIsNone(point['projected_game_time'])
        self.assertEqual(self.review(kill())['events'][0]['alignment'], 'ambiguous_clock')
