"""Recorded team gaps, synthetic timeline ticks only."""

from copy import deepcopy
import unittest

from vg.decoder_v2.match_flow import analyze_flow


def history(rows, *, mapped=True, size=3):
    """One observation per (record time, signed worth gap, signed kill gap)."""
    def pair(gap):
        return [None, 0] if gap is None else [max(gap, 0), max(-gap, 0)]

    return {
        'schema_version': 'decoder_v2.match_timeline.v1',
        'support_status': 'supported',
        'team_size': size, 'team_order': [1, 2], 'team_status': 'supported',
        'clock': {'status': 'accepted' if mapped else 'record_order_only',
                  'projection_reversals': 0 if mapped else None,
                  'ticks': [[i // 10, t, t * 2 if mapped else None] for i, (t, _, _) in enumerate(rows)]},
        'coverage': {'starts_at_section_zero': True},
        'team_series': [dict(tick=i, net_worth=pair(g), kills=pair(k))
                        for i, (_, g, k) in enumerate(rows)],
        'end_request': {'status': 'queued_request'},
    }


def spans(*values):
    """Five-second ticks, continuous through the last specified instant."""
    return history([(5 * i, g, k) for i, (g, k) in enumerate(values)])


class MatchFlowTests(unittest.TestCase):
    def test_hold_needs_twenty_observed_seconds_and_inclusive_margin(self):
        d = spans(*[(500, 1)] * 5)
        for key in ('net_worth', 'kills'):
            run, = analyze_flow(d)['metrics'][key]['leads']
            self.assertEqual(run['team'], 1)
            self.assertEqual(run['kind'], 'first')
            self.assertEqual([run[k]['record_time'] for k in ('start', 'confirmed', 'end')], [0, 20, 20])
        d['clock']['ticks'][-1][1] = 19.999
        self.assertEqual(analyze_flow(d)['metrics']['net_worth']['leads'], [])
        self.assertFalse(analyze_flow(spans(*[(499.99, 0)] * 7))['metrics']['net_worth']['leads'])

    def test_tie_and_unconfirmed_flip_do_not_invent_a_turn(self):
        pairs = [(500, 1)] * 5 + [(0, 0)] + [(-990, -2)] * 4 + [(610, 3)] * 5 + [(-530, -1)] * 6
        r = analyze_flow(spans(*pairs))
        for m in r['metrics'].values():
            self.assertEqual([a['kind'] for a in m['leads']], ['first', 'repeat', 'switch'])
            a = m['leads'][-1]
            self.assertEqual(a['team'], 2)
            self.assertEqual([a[k]['tick'] for k in ('start', 'confirmed', 'end')], [15, 19, 20])

    def test_unseen_metric_splits_only_its_own_history(self):
        r = analyze_flow(spans(*([(600, 1)] * 5 + [(None, 0)] + [(-900, -2)] * 5)))
        g, k = r['metrics']['net_worth'], r['metrics']['kills']
        self.assertEqual(len(g['spans']), 2)
        self.assertEqual([v['kind'] for v in g['leads']], ['first', 'first'])
        self.assertEqual([v['kind'] for v in k['leads']], ['first', 'switch'])
        self.assertEqual(g['missing_instants'], 1)

    def test_silence_resets_even_when_every_sparse_total_is_known(self):
        rows = [(t, 800, 4) for t in range(0, 31, 5)] + [(t + .125, -2000, -5) for t in range(35, 71, 5)]
        d = history(rows)
        d['team_series'] = [d['team_series'][0], d['team_series'][7]]
        r = analyze_flow(d)
        for m in r['metrics'].values():
            self.assertEqual(len(m['spans']), 2)
            self.assertEqual([a['kind'] for a in m['leads']], ['first', 'first'])
            self.assertFalse(m['swings'])
        self.assertEqual(r['clock']['long_gaps'], 1)

    def test_last_equal_record_time_is_the_only_addressable_state(self):
        rows = [(0, 9000, 1), (0, -501, -1)] + [(t, -700, -2) for t in range(5, 21, 5)]
        d = history(rows)
        for tick in d['clock']['ticks'][1:]:
            tick[0] = 1
        d['clock']['ticks'][0][2] = 10
        d['clock']['projection_reversals'] = 1
        original = deepcopy(d)
        r = analyze_flow(d)
        run, = r['metrics']['net_worth']['leads']
        self.assertEqual(run['team'], 2)
        self.assertEqual(run['start'], dict(tick=1, record_time=0, projected_game_time=0,
                                            values=[0, 501], gap=-501))
        self.assertEqual(run['confirmed']['projected_game_time'], 40)
        self.assertEqual(r['clock']['projection_reversals'], 1)
        self.assertEqual(d, original)

    def test_missing_terminal_and_clock_mapping_still_allow_recorded_evidence(self):
        d = history([(t, 900, 0) for t in range(25)], mapped=False)
        d['end_request']['status'] = 'missing'
        r = analyze_flow(d)
        self.assertEqual(r['end_request_status'], 'missing')
        self.assertIsNone(r['metrics']['net_worth']['leads'][0]['end']['projected_game_time'])
        self.assertEqual(r['clock']['axis'], 'record_time')
        self.assertIsNone(r['winner'])
        self.assertIsNone(r['duration_seconds'])

    def test_windows_use_last_inclusive_start_in_one_contiguous_span(self):
        d = history([(t, 0 if t < 4 else 2000, 0 if t < 4 else 3)
                     for t in [0, 4, *range(9, 60, 5), 61]])
        r = analyze_flow(d)
        for key, value in (('net_worth', 2000), ('kills', 3)):
            w, = r['metrics'][key]['swings']
            self.assertEqual(w['change'], value)
            self.assertEqual(w['start_cutoff'], 1)
            self.assertEqual(w['start']['record_time'], 0)
            self.assertEqual(w['end']['record_time'], 61)
            self.assertEqual(w['team'], 1)
        d['team_series'][5]['kills'] = [None, 2]
        self.assertFalse(analyze_flow(d)['metrics']['kills']['swings'])

    def test_short_window_and_small_move_are_excluded(self):
        d = spans(*([(0, 0)] * 11 + [(5000, 9)]))
        for metric in analyze_flow(d)['metrics'].values():
            self.assertFalse(metric['swings'])
        d = spans(*([(0, 0)] * 12 + [(1999.999, 2)]))
        for metric in analyze_flow(d)['metrics'].values():
            self.assertFalse(metric['swings'])

    def test_drawdown_ends_at_tie_and_never_counts_an_intervening_crossing(self):
        d = spans(*([(1100, -3)] * 12 + [(0, -1)]))
        r = analyze_flow(d)['metrics']
        self.assertEqual(r['net_worth']['recoveries'][0]['change'], 1100)
        self.assertEqual(r['net_worth']['recoveries'][0]['team'], 2)
        self.assertEqual(r['kills']['recoveries'][0]['team'], 1)
        d['team_series'][6].update(net_worth=[0, 0], kills=[1, 0])
        for metric in analyze_flow(d)['metrics'].values():
            self.assertFalse(metric['recoveries'])

    def test_reversal_is_not_reported_as_only_closing_a_deficit(self):
        d = spans(*([(750, 2)] * 12 + [(-2000, -2)]))
        r = analyze_flow(d)['metrics']
        for m in r.values():
            self.assertEqual(m['swings'][0]['team'], 2)
            self.assertFalse(m['recoveries'])

    def test_ranked_intervals_are_deterministic_and_disjoint_within_category(self):
        rows = [(t, t * -50, t // 10) for t in range(241)]
        for m in analyze_flow(history(rows))['metrics'].values():
            self.assertEqual([w['end']['tick'] for w in m['swings']], [60, 120, 180])
        rows[240] = (240, -24000, 35)
        for m in analyze_flow(history(rows))['metrics'].values():
            self.assertEqual([w['end']['tick'] for w in m['swings']], [240, 60, 120])

    def test_partial_data_and_no_coverage_stay_distinct_from_even_scores(self):
        d = spans(*[(None, 0)] * 10)
        d['support_status'] = 'partial'
        r = analyze_flow(d)
        self.assertEqual(r['status'], 'partial')
        self.assertEqual(r['metrics']['net_worth']['status'], 'unavailable')
        self.assertEqual(r['metrics']['kills']['status'], 'supported')
        self.assertFalse(r['metrics']['kills']['leads'])
        self.assertEqual(r['metrics']['kills']['missing_instants'], 0)

    def test_exact_gap_bound_and_first_native_step_beyond_it(self):
        # Times from the recorder are binary floats. The next float32 value
        # above five must break support, with no decimal tolerance.
        for second, n in ((5.0, 1), (5.000000476837158, 2)):
            d = history([(0, 500, 1), (second, 500, 1)])
            self.assertEqual(len(analyze_flow(d)['metrics']['kills']['spans']), n)

    def test_corrupt_numeric_group_and_empty_span_never_become_zero(self):
        d = spans(*[(4000, 1)] * 10)
        for row in d['team_series']:
            row['net_worth'] = [0, float('inf')]
            row['kills'] = [1, True]
        r = analyze_flow(d)
        self.assertEqual(r['reason'], 'no_comparable_totals')
        for m in r['metrics'].values():
            self.assertEqual(m['spans'], [])
            self.assertFalse(m['leads'] or m['swings'] or m['recoveries'])

    def test_invalid_sparse_tick_order_never_yields_a_comparison(self):
        d = spans(*[(800, 1)] * 10)
        d['team_series'][3]['tick'] = 2
        self.assertEqual(analyze_flow(d)['reason'], 'invalid_series')

    def test_invalid_layout_bad_clock_or_unresolved_roster_cannot_yield_markers(self):
        for key, value in [('team_size', None), ('team_order', [2, 1]), ('team_status', 'unresolved_roster'),
                           ('coverage', {'starts_at_section_zero': False}),
                           ('support_status', 'mixed_segments')]:
            d = spans(*[(600, 1)] * 10)
            d[key] = value
            self.assertEqual(analyze_flow(d)['status'], 'unavailable')
        d = spans(*[(600, 1)] * 10)
        d['clock']['ticks'][6][1] = 0
        self.assertEqual(analyze_flow(d)['status'], 'unavailable')
