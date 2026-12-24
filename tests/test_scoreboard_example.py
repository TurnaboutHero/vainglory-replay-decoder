"""Public example made entirely from synthetic framed records."""
import json
from importlib.resources import files
import unittest

from tests.test_scoreboard_summary import anchor, end, roster, state_snapshot
from vg.scoreboard.summary import scoreboard


def demo():
    part = anchor(850, 840, mode=b'*GameMode_HF_Ranked*')
    for i, (hero, counters, gear) in enumerate((
        (243, (8, 2, 4, 136), (464, 491, 478, 482)),
        (245, (4, 4, 9, 68), (465, 492, 490)),
        (242, (2, 3, 12, 17), (484, 501, 478, 475)),
        (258, (5, 5, 2, 129), (465, 492, 490, 462)),
        (249, (3, 4, 3, 81), (464, 478, 500)),
        (244, (1, 5, 7, 19), (484, 490, 475)),
    )):
        slots = tuple((item, 200 + j, 1) for j, item in enumerate(gear))
        part += roster(i + 1, b'Example', definition=hero, team=i // 3 + 1, time=850)
        part += state_snapshot(850, i + 1, slots, counters, definition=hero)
    return part + end(852)


class ExampleTests(unittest.TestCase):
    def test_example_is_reproducible_without_user_inputs(self):
        fixture = files('vg.scoreboard').joinpath('assets', 'example.json')
        result = json.loads(fixture.read_bytes())
        self.assertEqual(result, {**scoreboard([demo()]), 'numbered': True})
        self.assertEqual([team['kills'] for team in result['teams']], [14, 9])
        for team in result['teams']:
            for p in team['players']:
                self.assertTrue(p['hero'] and p['items'])
                self.assertIsNone(p['name'])
