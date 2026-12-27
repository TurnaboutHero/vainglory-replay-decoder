"""Counts refer to eligible recordings, sides, or player observations, never accounts."""

from copy import deepcopy
import unittest

from vg.decoder_v2.hero_stats import Entry, summarize_heroes, holdings
from vg.decoder_v2.hero_windows import CHECKPOINTS, GAME_TARGETS


def item(number, *quantities, name='Gear'):
    return dict(definition_id=number, name=name, quantities=list(quantities))


def row(*items, state='change'):
    return dict(item_state=state, items=None if state is None else list(items))


def example(i=1, *, size=3, stage='final', version=None, patch=None, mode='A'):
    players = []
    for j in range(1, size * 2 + 1):
        players.append(dict(key='P'+str(j), team=1 if j <= size else 2,
                            display_name='Same', hero='A' if j in (1, 2, 4) else 'B',
                            metrics=dict(kills=j, deaths=0, assists=None, net_worth=j*50,
                                         minion_kills=1, slots=0),
                            screen_fields=['kills'] if j == 1 else [], **row()))
    game = dict(id=f'M{i:03}', size=size, stage=stage, status='included',
                players=players, screen_winner_team=None)
    windows = [dict(target=t, at=None, players=[], teams=[]) for t in CHECKPOINTS]
    windows[0].update(at=dict(tick=3),
                      players=[dict(key=p['key'], gold_per_minute=20, cs_per_minute=1,
                                    minion_kills=2, net_worth=200) for p in players],
                      teams=[dict(team=1, gold_gap=200, kill_gap=1),
                             dict(team=2, gold_gap=-200, kill_gap=-1)])
    return Entry(i, game, mode, version, patch, windows,
                 [dict(target=t, at=None, reason='outside', players=[]) for t in GAME_TARGETS])


class HeroStatsTests(unittest.TestCase):
    def test_mirrors_and_same_team_repeats_count_distinct_sides_for_team_context(self):
        a = example()
        a.game['screen_winner_team'] = 1
        c, = summarize_heroes([a])
        self.assertEqual((c['recordings'], c['screen_sides'], c['rows']), (1, 1, 6))
        hero = next(h for h in c['heroes'] if h['hero'] == 'A')
        self.assertEqual((hero['recordings'], hero['teams'], hero['rows']), (1, 2, 3))
        self.assertEqual((hero['mirrors'], hero['repeated_team_rows']), (1, 1))
        self.assertNotIn('win_rate', hero)
        w = hero['windows'][0]
        self.assertEqual((w['gold_gap']['n'], w['gold_gap']['mean']), (2, 0))
        self.assertEqual((w['gold_per_minute']['n'], w['gold_per_minute']['mean']), (3, 20))
        self.assertEqual(hero['windows'][1]['kill_gap']['missing'], 2)
        self.assertEqual(hero['windows'][1]['net_worth']['missing'], 3)

    def test_no_blank_observations_pooled_as_one_hero_or_as_known_absences(self):
        a, b, c = example(1), example(2), example(3)
        for p in b.game['players']:
            p['hero'] = None
        for p in c.game['players']:
            p['hero'] = 'B'
        group, = summarize_heroes([a, b, c])
        self.assertEqual(group['unknown_heroes'], 6)
        self.assertEqual(group['complete_rosters'], 2)
        self.assertEqual({h['hero'] for h in group['heroes']}, {'A', 'B'})
        hero = next(h for h in group['heroes'] if h['hero'] == 'A')
        self.assertEqual((hero['recordings'], hero['presence_denominator'], hero['unresolved']), (1, 2, 1))
        self.assertEqual(summarize_heroes([b])[0]['heroes'], [])

    def test_field_denominators_include_zero_omit_missing_and_keep_checked_separate(self):
        game = example()
        game.game['players'][1]['metrics']['kills'] = None
        group, = summarize_heroes([game])
        metrics = next(h for h in group['heroes'] if h['hero'] == 'A')['metrics']
        self.assertEqual(metrics['kills'], dict(n=2, missing=1, checked=1, mean=2.5, median=2.5,
                                               minimum=1, maximum=4))
        self.assertEqual(metrics['deaths']['mean'], 0)
        self.assertIsNone(metrics['assists']['median'])
        self.assertEqual(metrics['assists']['missing'], 3)

    def test_exact_strata_and_order_independent_results(self):
        entries = [example(1), example(2, size=5), example(3, stage='mid'), example(4, stage='recorded'),
                   example(5, mode='B'), example(6, version='2.9'), example(7, version='2.9', patch='2.9'),
                   example(8, version='2.10', patch='2.10'), example(9)]
        groups = summarize_heroes(entries)
        self.assertEqual(len(groups), 8)
        self.assertEqual(groups, summarize_heroes(entries[::-1]))
        self.assertEqual(groups[0]['recordings'], 2)
        self.assertEqual(sum(g['recordings'] for g in groups if g['patch'] is not None), 2)
        self.assertEqual(summarize_heroes([]), [])

    def test_reject_repeated_snapshot_or_overwritten_navigation_alias(self):
        a, b = example(1), example(2)
        with self.assertRaises(ValueError):
            summarize_heroes([a, deepcopy(a)])
        b.game['id'] = a.game['id']
        with self.assertRaises(ValueError):
            summarize_heroes([a, b])

    def test_bag_order_does_not_count_duplicates_or_zero_quantity_as_absence(self):
        rows = [row(item(2, 1), item(1, 2, 0)), row(item(1, 0), item(1, 2), item(2, 1)),
                row(item(2, 0)), row(), row(state=None), row(item(3, 1), state='edge'),
                row(item(4, 1), state='brief')]
        result = holdings(rows)
        self.assertEqual(result, holdings(rows[::-1]))
        self.assertEqual((result['n'], result['missing'], result['unstable'], result['empty']), (4, 1, 2, 1))
        self.assertEqual([(i['definition_id'], i['holders'], i['slots']) for i in result['items']],
                         [(2, 3, 3), (1, 2, 4)])
        self.assertEqual(result['pairs'], [dict(ids=[1, 2], holders=2)])
        self.assertEqual(result['bags'][0]['holders'], 2)
        self.assertEqual(result['bags'][0]['items'][0]['quantities'], [0, 2])
        self.assertEqual(sum(r['holders'] for r in result['bags']), 4)

    def test_label_conflicts_keep_definition_and_withhold_display_name(self):
        inv = holdings([row(item(1, 1, name='X')), row(item(1, 1, name='Y'))])
        self.assertIsNone(inv['items'][0]['name'])
        self.assertEqual(inv['bags'][0]['holders'], 2)
        self.assertFalse(inv['pairs'])
