"""Synthetic comparison inputs. No recording, screen or roster files."""
from copy import deepcopy
import unittest

from tests.test_player_growth import item, sample, write
from vg.decoder_v2.comparison_stats import build_game, summarize, Withheld


def label(value):
    return {'source': 'explicit_label', 'value': value}


def screen(d, *, stage='final', team=None):
    rows = []
    for p in d['players']:
        rows.append(dict(player=p['key'], side='blue' if p['team'] == 1 else 'orange',
                         kills=0, deaths=0, assists=0, cs=0, slots=0))
    obs = dict(stage=stage, screen_sha256='f' * 64, rows=rows)
    if stage == 'mid':
        obs['at_game_time'] = 60
    if team:
        obs.update(winner_side='blue' if team == 1 else 'orange', winner_basis='documented_screen_side')
    return obs


def game(d, obs=None, number=1):
    return build_game(d, f'M{number:03d}', 'GameMode_HF_Ranked' if d['team_size'] == 3
                      else 'GameMode_5v5_Ranked', obs)


def group(cohort, dimension, value):
    return next(g for g in cohort['groups'][dimension] if g['value'] == value)


class ComparisonTests(unittest.TestCase):
    def test_unknowns_and_no_independent_winner_do_not_get_a_rate(self):
        d = sample()
        d['end_request']['team'] = 2
        v = game(d)
        self.assertEqual((v['stage'], v['winner'], v['version']), ('recorded', None, None))
        cohort, = summarize([v])
        self.assertEqual(cohort['coverage']['hero'], 0)
        self.assertEqual(cohort['coverage']['position'], 0)
        self.assertEqual(cohort['coverage']['role'], 0)
        for dimension in ('hero', 'position', 'role', 'team'):
            row = cohort['groups'][dimension][0]
            self.assertIsNone(row['results']['rate'])
            self.assertEqual(row['results']['known'], 0)
        self.assertIsNone(v['players'][0]['hero'])
        self.assertEqual(v['players'][0]['metrics']['slots'], 0)

    def test_groups_are_separate_by_mode_stage_and_explicit_version(self):
        d = sample()
        e = sample(size=5)
        x = screen(d)
        x['version'] = label('3.2')
        c = summarize([game(d, x), game(d, screen(d), 2), game(e, screen(e), 3),
                       game(d, screen(d, stage='mid'), 4), game(d, None, 5)])
        self.assertEqual(len(c), 5)
        self.assertEqual(sum(g['version'] is not None for g in c), 1)
        self.assertTrue(all(g['recordings'] == 1 for g in c))
        x['version'] = {'value': '2.9', 'source': 'item_name'}
        with self.assertRaisesRegex(Withheld, 'invalid_evidence'):
            game(d, x)

    def test_win_denominator_is_distinct_observed_games_with_an_unambiguous_side(self):
        d = sample()
        d['players'][0]['hero'] = 'Ringo'
        seen = screen(d, team=1)
        seen['rows'][0].update(position=label('jungle'), role=label('carry'))
        a = game(d, seen)
        b = game(d, screen(d), 2)
        d['players'][3]['hero'] = 'Ringo'
        c = game(d, screen(d, team=2), 3)
        cohort, = summarize([a, b, c])
        hero = group(cohort, 'hero', 'Ringo')
        self.assertEqual((hero['n'], hero['games']), (4, 3))
        self.assertEqual(hero['results'], dict(wins=1, known=1, missing=2, rate=1))
        self.assertEqual(group(cohort, 'team', 2)['results']['rate'], .5)
        self.assertEqual(cohort['coverage']['position'], 1)
        self.assertEqual(group(cohort, 'role', 'carry')['results']['known'], 1)
        self.assertIsNone(group(cohort, 'position', None)['results']['rate'])
        self.assertEqual(group(cohort, 'position', 'jungle')['n'], 1)
        seen['rows'][0]['role'] = {'value': 'carry', 'source': 'cs'}
        with self.assertRaisesRegex(Withheld, 'invalid_evidence'):
            game(d, seen)

    def test_mid_screen_clips_peaks_and_inventory_evidence_before_summarizing(self):
        d = sample(range(101))
        write(d, 29, items=[item(1), item(1)], net_worth=128)
        write(d, 31, net_worth=500, kills=2)
        obs = screen(d, stage='mid')
        obs['rows'][0]['slots'] = 2
        before = deepcopy(d)
        g = game(d, obs)
        self.assertEqual(d, before)
        p = g['players'][0]
        self.assertEqual(g['at'], dict(tick=30, record_time=30, projected_game_time=60))
        self.assertEqual(p['metrics']['net_worth'], 128)
        self.assertEqual(p['metrics']['slots'], 2)
        self.assertEqual(p['metrics']['kills'], 0)
        self.assertIsNone(p['metrics']['gold_per_minute'])
        self.assertFalse(p['changes'])
        self.assertTrue(p['unconfirmed_hold'])
        self.assertEqual(group(summarize([g])[0], 'team', 1)['inventory']['unconfirmed_hold'], 1)
        self.assertNotIn('peak_gold_end', p['marks'])
        self.assertTrue(all(v['tick'] <= 30 for v in p['points']))
        obs.update(winner_side='blue', winner_basis='documented_screen_side')
        with self.assertRaisesRegex(Withheld, 'invalid_evidence'):
            game(d, obs)

    def test_mid_screen_inside_a_record_gap_cannot_reuse_a_stale_rate(self):
        d = sample([*range(66), 140, 141])
        write(d, 30, net_worth=700)
        obs = screen(d, stage='mid')
        # Projected game time is twice record time in this fixture.
        for target in (130.01, 230, 279.99):
            with self.subTest(target=target), self.assertRaisesRegex(Withheld, 'ambiguous_time'):
                game(d, dict(obs, at_game_time=target))

        left = game(d, dict(obs, at_game_time=130))
        self.assertEqual(left['at']['record_time'], 65)
        self.assertEqual(left['players'][0]['metrics']['gold_per_minute'], 600)
        right = game(d, dict(obs, at_game_time=280))
        self.assertEqual((right['at']['record_time'], right['gaps']), (140, 1))
        self.assertIsNone(right['players'][0]['metrics']['gold_per_minute'])

    def test_mid_screen_cutoff_uses_the_record_gap_limit_and_preserves_ties(self):
        d = sample([0, 5, 5, 10, 10, 15.01])
        obs = screen(d, stage='mid')
        self.assertEqual(game(d, dict(obs, at_game_time=19))['at']['tick'], 2)
        self.assertEqual(game(d, dict(obs, at_game_time=20))['at']['tick'], 4)
        with self.assertRaisesRegex(Withheld, 'ambiguous_time'):
            game(d, dict(obs, at_game_time=21))
        self.assertEqual(game(d, dict(obs, at_game_time=30.02))['at']['tick'], 5)

    def test_field_gap_breaks_rates_and_incomplete_team_sums(self):
        d = sample([0, 4, 10, 11, *range(15, 76, 5)])
        write(d, 1, net_worth=200, kills=1)
        write(d, 3, net_worth=220)
        write(d, 5, net_worth=340)
        v = game(d)
        p = v['players'][0]
        self.assertEqual(v['status'], 'partial')
        self.assertIsNone(p['metrics']['kills'])
        self.assertIsNone(p['metrics']['slots'])
        self.assertIsNone(p['metrics']['cs_per_minute'])
        self.assertEqual(p['metrics']['gold_per_minute'], 120)
        self.assertIsNone(v['teams'][0]['metrics']['net_worth'])
        s, = summarize([v])
        a = group(s, 'hero', None)
        self.assertEqual(a['metrics']['net_worth'], dict(n=1, missing=5, mean=340, median=340))
        self.assertIsNone(a['metrics']['kills']['mean'])
        self.assertEqual(a['inventory']['known'], 0)
        self.assertIsNone(a['inventory']['items'] or None)

    def test_quantity_slot_coverage_and_jump_evidence(self):
        d = sample(range(91))
        d['players'][0]['hero'] = 'Ringo'
        d['players'][1]['hero'] = 'Ringo'
        write(d, 10, items=[item(1), item(1, 0), item(2)], net_worth=200)
        write(d, 18, items=[item(2), item(1), item(1, 0)])
        write(d, 53, items=[])
        write(d, 54, items=[item(2), item(1), item(1, 0)])
        write(d, 70, net_worth=340, minion_kills=7)
        v = game(d)
        p = v['players'][0]
        self.assertEqual(p['metrics']['slots'], 3)
        self.assertEqual(p['metrics']['gold_per_minute'], 140)
        self.assertEqual(p['metrics']['cs_per_minute'], 7)
        change, = p['changes']
        self.assertEqual((change['tick'], change['held_tick']), (10, 12))
        self.assertTrue({10, 12, 30, 70, 90} <= {point['tick'] for point in p['points']})
        s, = summarize([v])
        g = group(s, 'hero', 'Ringo')
        self.assertEqual(g['results']['known'], 0)
        self.assertEqual(g['inventory']['known'], 2)
        self.assertEqual(g['inventory']['items'][0]['holders'], 1)
        self.assertEqual(g['inventory']['items'][0]['slots'], 2)
        self.assertEqual(g['metrics']['net_worth']['median'], 220)
        self.assertEqual(group(s, 'team', 1)['metrics']['net_worth']['mean'], 540)

    def test_record_seconds_and_last_reachable_tick_define_a_rate(self):
        d = sample([0, 4, 4, *range(9, 65, 5), 67])
        write(d, 1, net_worth=430)
        write(d, 2, net_worth=200)
        write(d, 3, net_worth=270)
        write(d, len(d['clock']['ticks']) - 1, net_worth=400)
        p = game(d)['players'][0]
        self.assertEqual(p['marks']['window_start'], 2)
        self.assertAlmostEqual(p['metrics']['gold_per_minute'], 200 * 60 / 63)
        d['clock']['ticks'][1][2] = 6.5
        obs = screen(d, stage='mid')
        obs['at_game_time'] = 7
        with self.assertRaisesRegex(Withheld, 'ambiguous_time'):
            game(d, obs)

    def test_reject_missing_request_bad_pairing_and_ambiguous_time(self):
        d = sample()
        d['end_request']['status'] = 'missing'
        with self.assertRaisesRegex(Withheld, 'missing_end'):
            game(d)
        self.assertEqual(game(d, screen(d, stage='mid'))['stage'], 'mid')
        d['end_request']['status'] = 'multiple'
        with self.assertRaisesRegex(Withheld, 'ambiguous_end'):
            game(d)
        d = sample()
        obs = screen(d)
        for bad in (dict(player='P2'), dict(side='orange'), dict(kills=True), dict(kills=3),
                    dict(cs=8), dict(slots=6)):
            altered = deepcopy(obs)
            altered['rows'][0].update(bad)
            with self.assertRaises(Withheld):
                game(d, altered)
        obs['rows'][0]['cs'] = None
        g = game(d, obs)
        self.assertEqual(g['players'][0]['metrics']['minion_kills'], 0)
        self.assertNotIn('minion_kills', g['players'][0]['screen_fields'])
        cohort, = summarize([g])
        team = group(cohort, 'team', 1)
        self.assertEqual(team['metrics']['minion_kills']['n'], 1)
        self.assertEqual(team['comparable']['minion_kills'], 0)
        self.assertEqual(team['comparable']['kills'], 1)
        self.assertEqual(team['comparable']['net_worth'], 0)
        self.assertFalse(team['inventory']['unconfirmed_hold'])
        for bad in (dict(winner_side='blue'), dict(winner_side='orange', winner_basis='queued_request')):
            with self.assertRaises(Withheld):
                game(d, dict(obs, **bad))
        d['clock']['ticks'][8][2] = 56
        with self.assertRaisesRegex(Withheld, 'ambiguous_time'):
            game(d, screen(d, stage='mid'))
        with self.assertRaisesRegex(Withheld, 'unmapped_time'):
            game(sample(mapped=False), screen(d, stage='mid'))
