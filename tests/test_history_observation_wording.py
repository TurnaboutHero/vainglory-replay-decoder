"""Pairing is compatible with partial data and an unknown result. No image is read."""

from contextlib import closing, redirect_stdout
from io import StringIO
from pathlib import Path
import sqlite3
import unittest

from vg.decoder_v2 import history_db, history_storage
from vg.decoder_v2.comparison_inputs import _annotation
from vg.decoder_v2.comparison_stats import Withheld, build_game, summarize
from vg.decoder_v2.history_data import _game


class ObservationWording(unittest.TestCase):
    def test_linked_counters_do_not_imply_a_winner(self):
        # Model digest membership only, without supplying any image or OCR output.
        players = [dict(key=f'P{i + 1}', team=1 + i // 3, hero=None, support={'counters': 'supported'})
                   for i in range(6)]
        zeros = dict(kills=0, deaths=0, assists=0)
        doc = dict(schema_version='decoder_v2.match_timeline.v1', support_status='partial',
                   coverage={'starts_at_section_zero': True}, team_size=3, team_status='supported',
                   team_order=[1, 2], players=players, team_series=[], end_request={'status': 'queued_request'},
                   clock=dict(status='accepted', ticks=[[0, 0, 0]], projection_reversals=0),
                   changes=[dict(player=p['key'], tick=0, values=zeros) for p in players])
        obs = dict(stage='final', screen_sha256='a' * 64,
                   rows=[dict(player=p['key'], side=('blue' if p['team'] == 1 else 'orange'), **zeros)
                         for p in players])
        with self.assertRaisesRegex(Withheld, 'screen_missing'):
            _annotation({'s': obs}, 's', set())
        linked = _annotation({'s': obs}, 's', {obs['screen_sha256']})
        with self.assertRaisesRegex(Withheld, 'screen_mismatch'):
            build_game(doc, 'M001', None, dict(linked, rows=linked['rows'][:-1]))
        game = build_game(doc, 'M001', None, linked)
        self.assertEqual((game['status'], game['screen_checks']['kills']), ('partial', 6))
        self.assertIsNone(game['winner'])
        self.assertEqual(summarize([game])[0]['known_winners'], 0)
        endpoint = _game(game, doc, players, False)
        with closing(sqlite3.connect(':memory:')) as db:
            history_storage._migrate(db, new=True, write=True)
            descriptor = dict(signature='00', evidence={'screen_sha256': linked['screen_sha256']},
                              values={k: game[k] for k in ('stage', 'size', 'mode', 'status', 'version',
                                                           'winner', 'screen_checks')})
            row = db.execute(
                'INSERT INTO recordings(scope,parsed_at,decoder,private_names,descriptor,endpoint) '
                'VALUES (?,?,?,0,?,?)', ('s', '', doc['schema_version'], history_storage.encode(descriptor),
                                         history_storage.encode(endpoint)))
            history_storage.project(db, row.lastrowid, endpoint, descriptor)
            summary = history_db.summary(db)
        self.assertEqual((summary['screen_paired'], summary['counts']['partial']), (1, 1))
        self.assertEqual(summary['coverage']['player.kills']['screen_checked'], 6)
        self.assertEqual(summary['coverage']['team.kills']['derived'], 2)
        self.assertIsNone(summary['unique_match_count'])
        claimed = dict(linked, winner_side='blue', winner_basis='documented_screen_side')
        game = build_game(doc, 'M001', None, claimed)
        endpoint = _game(game, doc, players, False)
        self.assertEqual(endpoint['screen_winner_team'], 1)
        self.assertIsNone(endpoint['winner'])
        self.assertIsNone(endpoint['server_result'])

    def test_summary_help_explains_the_count(self):
        output = StringIO()
        with redirect_stdout(output), self.assertRaises(SystemExit) as stop:
            history_db.main(['summary', '--help'])
        self.assertEqual(stop.exception.code, 0)
        help_text = ' '.join(output.getvalue().split())
        for term in ('screen_paired', 'partial', 'does not establish OCR success', 'independent screen review'):
            self.assertIn(term, help_text)

    def test_reports_identify_supplied_values(self):
        root = Path(history_db.__file__).parent
        for asset, label in [('history_assets/history.js', '팀 · 검토자 입력'),
                             ('comparison_assets/viewer.js', '입력 기준 승률'),
                             ('hero_assets/controls.js', '검토자 입력과 기록'),
                             ('evidence_assets/viewer.js', '검토자 입력')]:
            with self.subTest(asset=asset):
                self.assertTrue(label in (root / asset).read_text(encoding='utf-8'), label)
        page = (root / 'comparison_assets/page.html').read_text(encoding='utf-8')
        self.assertFalse('승리 진영을 독립적으로 확인했고' in page)
        self.assertIn('판독의 독립성은 별도로 확인', page)
