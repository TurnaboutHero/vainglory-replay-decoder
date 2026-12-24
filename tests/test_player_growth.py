"""Synthetic record clocks and changes. No observed match data."""

from copy import deepcopy
import random
import unittest

from tests.test_match_flow import history
from vg.decoder_v2.player_growth import analyze_growth


def sample(times=range(0, 91, 5), *, mapped=True, size=3):
    d = history([(t, 0, 0) for t in times], mapped=mapped, size=size)
    d['players'], d['changes'] = [], []
    for i in range(size * 2):
        key = f'P{i + 1}'
        d['players'].append(dict(key=key, team=1 + i // size, hero=None,
                                 support=dict.fromkeys(('counters', 'gold', 'items'), 'supported')))
        write(d, 0, key, net_worth=100, minion_kills=0, kills=0, deaths=0, assists=0, items=[])
    return d


def write(d, tick, player='P1', **values):
    d['changes'].append(dict(player=player, tick=tick, values=values))


def first(d):
    return analyze_growth(d)['players'][0]


def metric(d, name='net_worth'):
    return first(d)['series'][name]


class PlayerGrowthTests(unittest.TestCase):
    def test_same_time_across_sections_uses_last_tick_only_and_keeps_projection_separate(self):
        d = sample([0, 5, 5, *range(10, 66, 5)])
        d['clock']['ticks'][2] = [1, 5, 3.25]
        d['clock']['projection_reversals'] = 1
        write(d, 1, net_worth=999, kills=2)
        write(d, 2, net_worth=125, kills=1)
        write(d, 13, net_worth=350, gold_balance=1000, minion_kills=7)
        original = deepcopy(d)
        result = analyze_growth(d)
        self.assertEqual(original, d)
        self.assertEqual(result['status'], 'supported')
        self.assertEqual(result['clock']['projection_reversals'], 1)
        self.assertIsNone(result['winner'])
        self.assertIsNone(result['duration_seconds'])
        series = result['players'][0]['series']
        self.assertNotIn('gold_balance', series)
        self.assertEqual(series['kills']['spans'][0]['points'], [[0, 0, 0, 0], [2, 5, 3.25, 1]])
        self.assertEqual(series['net_worth']['largest_gain']['gain'], 250)
        self.assertEqual(series['minion_kills']['largest_gain']['per_minute'], 7)

    def test_correction_on_repeated_boundary_cannot_complete_an_earlier_window(self):
        for reset in (20, None):
            d = sample([*range(0, 61, 5), 60, 63])
            for tick in d['clock']['ticks'][13:]:
                tick[0] = 1
            write(d, 1, net_worth=400)
            write(d, 13, net_worth=reset)
            series = metric(d)
            self.assertIsNone(series['largest_gain'])
            self.assertFalse(series['window_ready'])
            self.assertEqual(series['spans'][0]['last_tick'], 11)
            self.assertTrue(metric(d, 'minion_kills')['window_ready'])

    def test_first_complete_window_even_if_no_change_at_its_end(self):
        d = sample(mapped=False, size=5)
        write(d, 4, net_worth=421.75)
        w = metric(d)['largest_gain']
        self.assertEqual((w['start']['tick'], w['end']['tick']), (0, 12))
        self.assertEqual(w['per_minute'], 321.75)
        self.assertIsNone(w['end']['projected_game_time'])
        self.assertIsNone(metric(d, 'minion_kills')['largest_gain'])
        self.assertTrue(metric(d, 'minion_kills')['window_ready'])
        self.assertFalse(metric(sample(range(60)))['window_ready'])

    def test_window_uses_observed_elapsed_time_and_never_interpolates(self):
        d = sample([0, *range(5, 61, 5), 63])
        write(d, 1, net_worth=128)
        write(d, 13, net_worth=400)
        w = metric(d)['largest_gain']
        self.assertEqual(w['start_cutoff'], 3)
        self.assertEqual(w['start']['value'], 100)
        self.assertEqual(w['end']['value'], 400)
        self.assertAlmostEqual(w['per_minute'], 300 * 60 / 63)

    def test_silence_requires_fresh_evidence_per_field_even_if_other_fields_resume(self):
        d = sample([0, 5, 10.01, *range(11, 77, 5)])
        write(d, 2, net_worth=150)
        write(d, 3, net_worth=175)
        write(d, 4, net_worth=475)
        report = analyze_growth(d)
        self.assertEqual(report['clock']['long_gaps'], 1)
        self.assertEqual(report['status'], 'partial')
        self.assertEqual([s['last_tick'] for s in metric(d)['spans']], [1, 16])
        # The first full post-gap window ends at 71, including 11 at its start.
        self.assertEqual(metric(d)['largest_gain']['start']['record_time'], 11)
        self.assertEqual(metric(d)['largest_gain']['gain'], 300)
        self.assertEqual(metric(d, 'minion_kills')['spans'][0]['last_tick'], 1)
        self.assertFalse(metric(d, 'minion_kills')['window_ready'])

    def test_invalid_and_rewound_values_break_only_their_own_series(self):
        d = sample()
        write(d, 6, minion_kills=8, net_worth=700)
        write(d, 7, minion_kills=True, net_worth=30)
        write(d, 8, minion_kills=1.25, assists=-1)
        write(d, 9, net_worth=float('nan'), assists=3)
        write(d, 10, net_worth=2000, minion_kills=15)
        write(d, 11, kills=2)
        p = first(d)
        for field in ('net_worth', 'minion_kills'):
            self.assertFalse(p['series'][field]['window_ready'])
        self.assertEqual([s['last_tick'] for s in p['series']['net_worth']['spans']], [6, 8, 18])
        self.assertEqual(len(p['series']['kills']['spans']), 1)
        self.assertEqual(p['series']['assists']['spans'][1]['first_tick'], 9)

    def test_partial_support_is_per_player_and_field_and_never_fills_initial_values(self):
        d = sample()
        d['support_status'] = 'partial'
        d['players'][0]['support']['gold'] = 'malformed'
        del d['changes'][0]['values']['kills']
        write(d, 8, kills=2)
        result = analyze_growth(d)
        self.assertEqual(result['status'], 'partial')
        a, b = result['players'][:2]
        self.assertFalse(a['series']['net_worth']['spans'])
        self.assertTrue(b['series']['net_worth']['spans'])
        self.assertEqual(a['series']['kills']['spans'][0]['first_tick'], 8)
        self.assertEqual(a['series']['kills']['spans'][0]['points'], [[8, 40, 80, 2]])

    def test_inconsistent_team_and_recording_evidence_withhold_comparisons(self):
        for change in (lambda d: d.update(team_status='unresolved_roster'),
                       lambda d: d['players'][0].update(team=2),
                       lambda d: d['players'][1].update(key='P1'),
                       lambda d: d['coverage'].update(missing_section_ranges=[[2, 3]]),
                       lambda d: d.update(support_status='mixed_segments'),
                       lambda d: d['clock']['ticks'][2].__setitem__(1, -1),
                       lambda d: d['changes'][-1].update(tick=300),
                       lambda d: d['changes'][-1].update(player='P7')):
            d = sample()
            change(d)
            result = analyze_growth(d)
            self.assertEqual(result['status'], 'unavailable')
            self.assertFalse(result['players'])

    def test_new_baseline_and_missing_terminal_never_imply_a_result(self):
        d = sample()
        d['end_request']['status'] = 'missing'
        d['changes'][0]['values'].clear()
        write(d, 9, net_worth=1000)
        result = analyze_growth(d)
        self.assertEqual(result['end_request_status'], 'missing')
        self.assertIsNone(result['duration_seconds'])
        self.assertIsNone(result['winner'])
        self.assertFalse(metric(d)['window_ready'])

    def test_largest_gain_agrees_with_exhaustive_search_over_irregular_ticks(self):
        rng = random.Random(210)
        for _ in range(40):
            times, values = [0], [100]
            for i in range(90):
                times.append(times[-1] + rng.choice([0.25, 1.75, 3, 5]))
                values.append(values[-1] + rng.choice([0, 0, 0, 2, 29, 110]))
            d = sample(times)
            for i in range(1, len(times)):
                if values[i] != values[i - 1]:
                    write(d, i, net_worth=values[i])
            gain, left, right = 0, None, None
            for j, t in enumerate(times):
                starts = [k for k, s in enumerate(times) if s <= t - 60]
                if starts and values[j] - values[starts[-1]] > gain:
                    gain, left, right = values[j] - values[starts[-1]], starts[-1], j
            w = metric(d)['largest_gain']
            self.assertEqual((w['gain'], w['start']['tick'], w['end']['tick']), (gain, left, right))
            self.assertAlmostEqual(w['per_minute'], gain * 60 / (times[right] - times[left]))


def item(identifier, quantity=1):
    return dict(definition_id=identifier, name=f'Item {identifier}', quantity=quantity)


def builds(d):
    return first(d)['builds']


class BuildTests(unittest.TestCase):
    def test_slot_reordering_equal_time_swaps_and_quantity_zero(self):
        d = sample([0, 2, 3, 3, 5, 6, 8, 9])
        a, b = item(11), item(12, 0)
        write(d, 2, items=[a])
        write(d, 2, items=[])
        write(d, 3, items=[a, b, a])
        write(d, 4, items=[b, a, a])
        write(d, 5, items=[a, b])
        view = builds(d)
        self.assertEqual(view['status'], 'supported')
        empty, both, one = view['states']
        self.assertEqual([s['kind'] for s in view['states']], ['baseline', 'change', 'change'])
        self.assertEqual(empty['items'], [])
        self.assertEqual(both['start']['tick'], 3)
        self.assertEqual(both['held_by']['tick'], 4)
        self.assertEqual([v['quantities'] for v in both['items']], [[1, 1], [0]])
        self.assertEqual(one['difference'], [dict(definition_id=11, name='Item 11', before=[1, 1], after=[1])])

    def test_temporary_empty_and_unresolved_tail_are_never_build_changes(self):
        d = sample(range(10))
        a = item(7)
        d['changes'][0]['values']['items'] = [a]
        write(d, 4, items=[])
        write(d, 5, items=[a])
        write(d, 8, items=[item(7, 2)])
        states = builds(d)['states']
        self.assertEqual([s['kind'] for s in states], ['baseline', 'brief', 'return', 'edge'])
        self.assertFalse(any(s['difference'] for s in states))
        self.assertIsNone(states[-1]['held_by'])
        self.assertEqual(states[-1]['items'][0]['quantities'], [2])

    def test_quantity_is_distinct_from_number_of_copies(self):
        d = sample(range(9))
        write(d, 3, items=[item(4, 2)])
        write(d, 6, items=[item(4), item(4)])
        event = builds(d)['states'][-1]
        self.assertEqual(event['difference'][0]['before'], [2])
        self.assertEqual(event['difference'][0]['after'], [1, 1])

    def test_first_long_enough_snapshot_is_a_baseline_after_brief_updates(self):
        d = sample([0, .2, .3, 1, 2.3, 2.5])
        write(d, 1, items=[item(1)])
        write(d, 2, items=[item(2)])
        states = builds(d)['states']
        self.assertEqual([s['kind'] for s in states], ['brief', 'brief', 'baseline'])
        self.assertFalse(any(s['difference'] for s in states))

    def test_no_differences_across_missing_observations_or_record_gaps(self):
        for invalid in (None, [item(1, -1)], [item(1, False)], [dict()], 'lost'):
            d = sample([0, 2, 4, 5, 7, 12.01, 13, 14, 16])
            write(d, 2, items=invalid)
            write(d, 3, items=[item(4)])
            write(d, 7, items=[item(2)])
            a, b, c = builds(d)['states']
            self.assertEqual([x['kind'] for x in (a, b, c)], ['baseline', 'resumed', 'resumed'])
            self.assertEqual([x['through']['tick'] for x in (a, b, c)], [1, 4, 8])
            self.assertFalse(b['difference'] or c['difference'])

    def test_tick_at_replacement_cannot_also_confirm_the_previous_snapshot(self):
        d = sample([0, 1.99, 2, 4])
        write(d, 2, items=[item(3)])
        a, b = builds(d)['states']
        self.assertIsNone(a['held_by'])
        self.assertEqual(b['kind'], 'baseline')
        self.assertEqual(b['held_by']['tick'], 3)

    def test_repeated_time_replacement_never_confirms_an_earlier_build(self):
        d = sample([0, 1.99, 2, 2, 2, 4, 4])
        for i in (3, 4, 5, 6):
            d['clock']['ticks'][i][0] = i - 2
        write(d, 3, items=[item(3)])
        a, b = builds(d)['states']
        self.assertIsNone(a['held_by'])
        self.assertEqual((a['kind'], a['through']['tick']), ('brief', 1))
        self.assertEqual((b['kind'], b['start']['tick']), ('baseline', 4))
        self.assertFalse(b['difference'])
        self.assertEqual(b['held_by']['tick'], 6)

    def test_unavailable_inventory_is_not_an_observed_empty_inventory(self):
        d = sample()
        d['players'][0]['support']['items'] = 'identity_unproved'
        self.assertEqual(builds(d), {'status': 'unavailable', 'states': []})
        self.assertTrue(metric(d)['spans'])
