"""Synthetic, public-format scoreboard cases. No clients, files or external services."""
import json
import struct
import unittest
from unittest.mock import patch

from tests.test_native_inventory import anchor, grant, packet
from tests.test_native_roster import roster, spawn
from tests.test_native_stats import attribute, resource
from tests.test_player_state_service import state_snapshot
from vg.scoreboard import summary
from vg.scoreboard.summary import Refusal, scoreboard


def end(t=2):
    return packet(t, 0x03f1, struct.pack('>IBB', 2, 2, 0))


def section(t=0, *, size=3, mode=None, game=None, name=b'Example', first=243,
            score=0, missing=False):
    mode = mode or (b'*GameMode_5v5_Ranked*' if size == 5 else b'*GameMode_HF_Ranked*')
    block = anchor(t, t if game is None else game, mode=mode)
    for i in range(size * 2 - missing):
        actor, hero = i + 100, (242 + i if i else first)
        block += roster(actor, name, definition=hero, team=1 + i // size, time=t)
        held = ((458, 1000, 1), (457, 1001, 1)) if i == 0 else ()
        block += state_snapshot(t, actor, held, counters=(i if i else score, 1, 2, 10 + i),
                                definition=hero)
    return block


class SummaryTests(unittest.TestCase):
    def reject(self, code, *parts, **opts):
        with self.assertRaises(Refusal) as exc:
            scoreboard(parts, **opts)
        self.assertEqual(str(exc.exception), code)

    def test_supported_teams_holdings_and_unknown_outcomes(self):
        for size in [3, 5]:
            part = section(size=size) + attribute(1, entity=100) + end() + packet(2, 1234)
            result = scoreboard([part])
            self.assertEqual(result['schema'], 'vgr.scoreboard.v1')
            self.assertEqual(result['team_size'], size)
            first, second = result['teams']
            self.assertEqual([first['kills'], second['kills']],
                             [sum(range(size)) + 1, sum(range(size, size * 2))])
            self.assertEqual(first['players'][0], dict(
                key='P1', name=None, hero='Ringo', kills=1, deaths=1, assists=2, cs=10,
                items=[{'name': 'Weapon Blade', 'quantity': 1}]))
            self.assertEqual(first['players'][1]['items'], [])
            self.assertEqual(result['tick'], 2)
            self.assertEqual(result['ending'], 'request')
            self.assertIsNone(result['winner'])
            self.assertIsNone(result['duration_seconds'])
            for value in ('Example', '1000', 'gold', 'target', 'actor', 'surrender', 'path', 'sha256'):
                self.assertNotIn(value, json.dumps(result))

    def test_selection_includes_same_time_and_names_are_explicit_and_scoped(self):
        name = '한글'.encode()
        parts = [section(name=name) + packet(1, 1),
                 section(1, name=name) + attribute(1, entity=100) + attribute(3, entity=100) + end(3)]
        r = scoreboard(parts, seconds=2, names=True)
        self.assertEqual((r['tick'], r['record_seconds'], r['game_seconds'], r['requested_seconds']),
                         (2, 1, 1, 2))
        self.assertEqual(r['ending'], 'not_evaluated')
        players = r['teams'][0]['players']
        self.assertEqual([x['name'] for x in players], ['한글'] * 3)
        self.assertEqual([x['key'] for x in players], ['P1', 'P2', 'P3'])
        self.assertEqual(players[0]['kills'], 1)
        self.assertEqual(scoreboard(parts)['teams'][0]['players'][0]['kills'], 2)
        self.assertIsNone(scoreboard([section(name='x\u202ey'.encode())], names=True)
                          ['teams'][0]['players'][0]['name'])

    def test_bad_coverage_clock_and_tail(self):
        self.reject('no_roster', anchor())
        self.reject('mode', anchor(mode=b'other') + roster())
        self.reject('roster', section(missing=True))
        self.reject('malformed', section() + b'\0')
        self.reject('malformed', section(), b'')
        self.reject('mixed', section() + packet(20, 1), section(10))
        self.reject('mixed', section(0, game=4), section(1, game=0))
        self.reject('mixed', section(), section(2, size=5))
        self.reject('mixed', section(), section(2, name=b'Other'))
        self.reject('mixed', section(), section(2, first=245))
        self.reject('mixed', section() + roster(100, b'Example', team=2))
        self.reject('mixed', section(), anchor(3, 3, mode=b'*GameMode_HF_Ranked*'))
        self.reject('duplicate', section(), section())
        self.reject('range', section(), seconds=1)
        self.reject('ambiguous_time', section() + packet(3, 1), section(3, game=1) + packet(5, 1), seconds=2)
        for invalid in (False, 1.2, -1, 60000):
            self.reject('time', section(), seconds=invalid)

    def test_file_membership_checks_include_the_unselected_tail(self):
        first = section() + packet(1, 1)
        for code in (0x03f2, 0x03f3):
            with self.subTest(opcode=code):
                # The roster alone is unchanged. A later conflicting definition for
                # a roster actor makes the family suspect even at an earlier cutoff.
                second = section(2) + spawn(100, 244, opcode=code, time=2)
                self.reject('mixed', first, second, seconds=1)
                self.reject('mixed', first, second)
                invalid = section(2) + spawn(100, opcode=code, time=2, extra=1)
                self.reject('roster', first, invalid, seconds=1)
                other = section(2) + spawn(300, 244, opcode=code, time=2)
                self.assertEqual(scoreboard([first, other], seconds=1)['record_seconds'], 1)

    def test_partial_or_ambiguous_request_does_not_certify_finish(self):
        self.assertEqual(scoreboard([section()])['ending'], 'missing')
        for other in (end(), packet(2, 0x03f1, b'x'), packet(3, 1)):
            self.reject('ending', section() + end() + other)
        self.reject('ending', section() + packet(1, 0x03f1, struct.pack('>IBB', 1, 5, 0)))
        self.reject('ending', section() + end(), section(2))

    def test_isolated_unsupported_fields_and_empty_holdings(self):
        part = section(first=999999) + resource(1, float('nan'), 11, entity=100)
        part += grant(2, definition=999999, actor=101) + end()
        result = scoreboard([part])
        a, b = result['teams']
        p, q, _ = a['players']
        self.assertIsNone(a['kills'])
        self.assertIsNone(p['hero'])
        self.assertIsNone(p['kills'])
        self.assertEqual(len(p['items']), 1)
        self.assertIsNone(q['items'])
        self.assertEqual(q['kills'], 1)
        self.assertEqual(b['kills'], 12)

    def test_stale_span_cannot_bridge_cutoff_or_seed_from_add(self):
        parts = [section() + packet(1, 1) + attribute(9, entity=100) + end(9)]
        self.reject('gap', *parts, seconds=5)
        self.assertEqual(scoreboard(parts, seconds=1)['teams'][0]['players'][0]['kills'], 0)
        s = scoreboard(parts)
        self.assertTrue(s['gap'])
        self.assertIsNone(s['teams'][0]['kills'])
        self.assertIsNone(s['teams'][0]['players'][0]['items'])

    def test_after_gap_only_confirmed_suffix_fields_are_restored(self):
        start = section() + packet(1, 1)
        last = section(9, score=2) + attribute(9, entity=100) + end(9)
        result = scoreboard([start, last])
        self.assertTrue(result['gap'])
        self.assertIsNone(result['teams'][0]['players'][0]['kills'])
        self.assertEqual(result['teams'][0]['players'][0]['cs'], 10)
        self.assertEqual(result['teams'][1]['kills'], 12)
        self.assertEqual(scoreboard([start, section(9) + end(9)])['teams'][0]['kills'], 3)
        self.assertEqual(scoreboard([start, section(9) + end(9)], seconds=9)['teams'][0]['kills'], 3)

    def test_game_clock_cannot_bridge_unobserved_seconds(self):
        # Record time advances by one second. The next game anchor advances by six.
        pieces = [section() + packet(1, 1), section(2, game=7)]
        self.reject('gap', *pieces, seconds=4)
        self.assertEqual(scoreboard(pieces, seconds=1)['game_seconds'], 1)
        self.assertEqual(scoreboard(pieces, seconds=7)['game_seconds'], 7)
        self.assertEqual(scoreboard([section(), section(2, game=5)], seconds=4)['game_seconds'], 0)

    def test_after_gap_unknown_inventory_does_not_remove_fresh_counters(self):
        result = scoreboard([section() + grant(1, actor=101), section(9) + end(9)])
        self.assertTrue(result['gap'])
        player = result['teams'][0]['players'][1]
        self.assertIsNone(player['items'])
        self.assertEqual(player['cs'], 11)

    def test_record_order_only_and_nonrepresentable_counts(self):
        parts = [section(), section(1, game=30) + end()]
        result = scoreboard(parts)
        self.assertIsNone(result['game_seconds'])
        self.assertEqual(result['record_seconds'], 2)
        self.reject('clock', *parts, seconds=1)
        huge = scoreboard([section(score=2**55)])
        self.assertIsNone(huge['teams'][0]['players'][0]['kills'])
        self.assertIsNone(huge['teams'][0]['kills'])

    def test_preflight_counts_before_allocating_decoded_frames(self):
        for limit in ('MAX_RECORDS', 'MAX_ROSTERS', 'MAX_SPAWNS'):
            with patch.object(summary, limit, 1), patch.object(summary, 'AuditedFrames') as frames:
                self.reject('complex', section())
                frames.assert_not_called()
