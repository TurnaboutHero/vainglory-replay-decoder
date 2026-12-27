"""Synthetic cross-recording clock checks. Every jump is an inclusive record tick."""
import unittest

from vg.decoder_v2.hero_windows import sample_windows


def timeline(times=(0, 5, 10, 15)):
    actors = [dict(key=f'P{i}', team=1 if i <= 3 else 2, hero='A',
                   support=dict(gold='supported', counters='supported', items='unsupported'))
              for i in range(1, 7)]
    events = [dict(tick=0, player=p['key'], values=dict(net_worth=100, minion_kills=0, kills=1))
              for p in actors]
    return dict(schema_version='decoder_v2.match_timeline.v1', support_status='supported',
                coverage=dict(starts_at_section_zero=True), team_status='supported',
                team_order=[1, 2], team_size=3, players=actors, changes=events,
                team_series=[dict(tick=0, net_worth=[300, 300], kills=[3, 3])],
                clock=dict(status='accepted', ticks=[[i, t, t + 7] for i, t in enumerate(times)],
                           projection_reversals=0), end_request=dict(status='missing'))


def write(doc, tick, **values):
    doc['changes'].append(dict(tick=tick, player='P1', values=values))


class HeroWindowTests(unittest.TestCase):
    def test_one_clock_inclusive_equal_time_group_and_recorded_growth(self):
        doc = timeline([*range(0, 120, 5), 120, 120, 123])
        write(doc, 12, net_worth=200, minion_kills=1)
        write(doc, 24, net_worth=300, minion_kills=2)
        write(doc, 25, net_worth=380, minion_kills=5, kills=4)
        doc['team_series'] += [dict(tick=24, net_worth=[500, 300], kills=[3, 3]),
                               dict(tick=25, net_worth=[580, 300], kills=[6, 3])]
        point, = sample_windows(doc, (120,))
        self.assertEqual(point['at'], dict(tick=25, record_time=120, projected_game_time=127))
        self.assertEqual(point['start']['tick'], 12)
        self.assertEqual(point['seconds'], 60)
        p = point['players'][0]
        self.assertEqual((p['gold_per_minute'], p['cs_per_minute']), (180, 4))
        self.assertEqual([t['gold_gap'] for t in point['teams']], [280, -280])
        self.assertEqual([t['kill_gap'] for t in point['teams']], [3, -3])

    def test_real_interval_and_zero_are_preserved_without_projection(self):
        doc = timeline([*range(0, 120, 4), 121])
        doc['clock']['status'] = 'record_order_only'
        for t in doc['clock']['ticks']:
            t[2] = None
        write(doc, 30, net_worth=230)
        point, = sample_windows(doc, (121,))
        self.assertEqual(point['seconds'], 61)
        self.assertIsNone(point['at']['projected_game_time'])
        self.assertAlmostEqual(point['players'][0]['gold_per_minute'], 130 * 60 / 61)
        self.assertEqual(point['players'][0]['cs_per_minute'], 0)
        self.assertIsNone(point['teams'][1]['gold_gap'])  # conflicting totals
        self.assertEqual(point['teams'][1]['kill_gap'], 0)

    def test_short_recording_and_cutoff_inside_break_no_stale_or_future(self):
        doc = timeline([4, 8, 10, 16, 20])
        pre, edge, missing, post, past = sample_windows(doc, (1, 10, 14, 19, 22))
        self.assertEqual([pre['reason'], missing['reason'], past['reason']],
                         ['outside', 'gap', 'outside'])
        for row in (pre, missing, past):
            self.assertIsNone(row['at'])
            self.assertFalse(row['players'])
        self.assertEqual(edge['players'][0]['net_worth'], 100)
        self.assertIsNone(edge['players'][0]['gold_per_minute'])
        self.assertEqual(post['at']['record_time'], 16)
        self.assertIsNone(post['players'][0]['net_worth'])
        self.assertIsNone(post['teams'][0]['kill_gap'])

    def test_field_reset_and_missing_are_local(self):
        doc = timeline(range(0, 121, 5))
        write(doc, 15, net_worth=80)
        write(doc, 17, minion_kills=None)
        write(doc, 19, net_worth=200, minion_kills=3)
        point, = sample_windows(doc, (120,))
        self.assertEqual(point['players'][0]['net_worth'], 200)
        self.assertIsNone(point['players'][0]['gold_per_minute'])
        self.assertIsNone(point['players'][0]['cs_per_minute'])
        self.assertEqual(point['players'][1]['gold_per_minute'], 0)

    def test_no_rates_across_a_clock_gap_even_when_all_counters_resume(self):
        doc = timeline([*range(0, 80, 5), *range(85, 121, 5)])
        for p in doc['players']:
            doc['changes'].append(dict(tick=16, player=p['key'], values=dict(net_worth=100, kills=1)))
        point, = sample_windows(doc, (120,))
        self.assertEqual(point['teams'][0]['gold_gap'], 0)
        self.assertIsNone(point['players'][0]['gold_per_minute'])
        self.assertIsNone(point['players'][0]['minion_kills'])

    def test_block_unsupported_or_reversing_record_clock(self):
        for doc in (timeline([0, 1, 0]), dict(timeline(), support_status='mixed_segments')):
            with self.assertRaises(ValueError):
                sample_windows(doc)
