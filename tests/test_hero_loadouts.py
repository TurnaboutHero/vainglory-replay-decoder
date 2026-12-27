"""Game-clock holdings use an unambiguous projection prefix, never later stability."""
from dataclasses import replace
import unittest

from tests.test_hero_stats import example
from tests.test_hero_windows import timeline, write
from vg.decoder_v2.hero_stats import summarize_heroes
from vg.decoder_v2.hero_windows import GAME_TARGETS, game_windows


def mapped(times=range(0, 605, 5)):
    doc = timeline(times)
    for p in doc['players']:
        p['support']['items'] = 'supported'
        doc['changes'].append(dict(tick=0, player=p['key'], values=dict(items=[])))
    return doc


def add(doc, i):
    write(doc, i, items=[dict(definition_id=123, name='Glass', quantity=1)])


class LoadoutTests(unittest.TestCase):
    def test_game_clock_ten_minutes_is_not_record_ten_minutes(self):
        doc = mapped()
        add(doc, 115)
        add(doc, 120)
        at, = game_windows(doc, (600,))
        self.assertEqual(at['at'], dict(tick=118, record_time=590, projected_game_time=597))
        self.assertEqual(at['players'][0]['since']['tick'], 115)
        self.assertEqual(at['players'][0]['items'][0]['definition_id'], 123)
        self.assertEqual(at['players'][0]['net_worth'], 100)
        self.assertEqual(at['players'][1]['items'], [])

    def test_later_stability_cannot_promote_unconfirmed_boundary(self):
        doc = mapped()
        add(doc, 118)
        sample, = game_windows(doc, (600,))
        self.assertEqual(sample['players'][0]['item_state'], 'edge')
        self.assertTrue(sample['players'][0]['items'])
        entry = replace(example(), mapped=game_windows(doc))
        group, = summarize_heroes([entry])
        first = next(h for h in group['heroes'] if h['hero'] == 'A')
        ten = first['mapped'][GAME_TARGETS.index(600)]
        self.assertEqual((ten['inventory']['n'], ten['inventory']['unstable']), (2, 1))
        self.assertFalse(ten['inventory']['items'])

    def test_post_gap_requires_new_bag_and_fresh_hold(self):
        doc = mapped([0, 5, 15, 19, 20, 25])
        add(doc, 3)
        left, gap, missing, edge, stable = game_windows(doc, (12, 14, 22, 27, 32))
        self.assertEqual(left['at']['tick'], 1)
        self.assertEqual(gap['reason'], 'gap')
        self.assertIsNone(missing['players'][0]['items'])
        self.assertEqual(edge['players'][0]['item_state'], 'edge')
        self.assertEqual(stable['players'][0]['item_state'], 'resumed')
        self.assertIsNone(stable['players'][0]['net_worth'])

    def test_unmapped_projection_or_no_coverage(self):
        doc = mapped([0, 5, 10])
        self.assertEqual([x['reason'] for x in game_windows(doc, (5, 20))], ['outside', 'outside'])
        doc['clock']['status'] = 'record_order_only'
        for row in doc['clock']['ticks']:
            row[2] = None
        self.assertEqual(game_windows(doc, (10,))[0]['reason'], 'unmapped')
        self.assertFalse(game_windows(doc, (10,))[0]['players'])

    def test_crossing_reversal_equal_record_clock_and_skipped_projection(self):
        for times, projections, reason in [
                ([0, 1, 2, 3], [8, 11, 9, 13], 'ambiguous'),
                ([0, 1, 1], [8, 9, 11], 'ambiguous'),
                ([0, 1, 2], [3, 4, 16], 'gap')]:
            doc = mapped(times)
            for row, game in zip(doc['clock']['ticks'], projections, strict=True):
                row[2] = game
            self.assertEqual(game_windows(doc, (10,))[0]['reason'], reason)

    def test_separate_unmapped_and_unobserved_denominators(self):
        a, b = example(1), example(2)
        doc = mapped()
        doc['players'][0]['support']['items'] = 'unsupported'
        a = replace(a, mapped=game_windows(doc))
        b = replace(b, mapped=game_windows(mapped(range(0, 320, 5))))
        result, = summarize_heroes([a, b])
        ten = next(h for h in result['heroes'] if h['hero'] == 'A')['mapped'][1]
        self.assertEqual((ten['inventory']['n'], ten['inventory']['missing']), (2, 1))
        self.assertEqual(ten['unavailable'], {'outside': 3})
        self.assertEqual((ten['mapped_rows'], ten['mapped_recordings']), (3, 1))
