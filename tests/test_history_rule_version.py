"""Check what stored timeline metadata establishes about decoder rules."""

from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from vg.decoder_v2 import history_db, history_ingest, history_storage
from vg.decoder_v2.comparison_stats import build_game
from vg.decoder_v2.history_data import _game


def stored_record(path):
    """Construct one numeric endpoint using only local, synthetic counters."""
    support = dict(counters='supported', gold='supported', items='supported')
    players = [dict(key=f'P{i + 1}', team=1 + i // 3, hero=None, support=support) for i in range(6)]
    numbers = dict(kills=3, deaths=3, assists=2, minion_kills=17, net_worth=750, items=[])
    doc = dict(schema_version=history_ingest.DECODER, support_status='supported',
               coverage={'starts_at_section_zero': True}, team_size=3, team_status='supported',
               team_order=[1, 2], players=players, team_series=[], end_request={'status': 'queued_request'},
               clock=dict(status='accepted', ticks=[[0, s, s] for s in range(0, 61, 5)], projection_reversals=0),
               changes=[dict(player=p['key'], tick=0, values=numbers) for p in players],
               winner=None, duration_seconds=None)
    game = build_game(doc, None, None)
    endpoint = _game(game, doc, players, False)
    del endpoint['id']
    descriptor = dict(signature='00', evidence={},
                      values={k: game[k] for k in ('mode', 'size', 'winner', 'version', 'stage',
                                                   'status', 'screen_checks')})
    with history_storage.connect(path, write=True) as db:
        db.execute('INSERT INTO recordings(scope,parsed_at,decoder,private_names,descriptor,endpoint) '
                   'VALUES (?,?,?,0,?,?)', ('s', '2000-01-01T00:00:00Z', doc['schema_version'],
                                            history_storage.encode(descriptor), history_storage.encode(endpoint)))
        db.execute('INSERT INTO sections VALUES (1,0,1,?)', ('0' * 64,))
        db.execute('INSERT INTO timelines VALUES (?,?,?,?)', (1, *history_storage.pack(doc)))
        history_storage.project(db, 1, endpoint, descriptor)
        history_storage.seal(db, 1)


class Terminal(io.StringIO):
    def isatty(self):
        return True


class HistoryRuleVersion(unittest.TestCase):
    def invoke(self, path, action, *args, terminal=True):
        out, err = io.StringIO(), Terminal() if terminal else io.StringIO()
        with redirect_stderr(err), redirect_stdout(out):
            code = history_db.main([action, '--db', str(path), *args])
        self.assertEqual(code, 0)
        return out.getvalue(), err.getvalue()

    def test_reuse_is_not_a_fresh_decode(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'synthetic.db'
            target = Path(tmp) / 'index.json'
            stored_record(path)
            original = hashlib.sha256(path.read_bytes()).digest()
            with history_storage.connect(path) as db, patch.object(history_ingest, '_decode') as decode:
                result = history_ingest._snapshot_id(db, None, SimpleNamespace(scope='s'), None, set(), False)
                self.assertEqual(result, (1, 'reused'))
                decode.assert_not_called()
                check = history_db.verify(db, source_scope='s')
                self.assertTrue(check['verified'])
                self.assertEqual(check['recording']['status'], 'included')
                self.assertTrue(history_db._needs_rule_notice('recover', dict(check, reused=1)))
                self.assertFalse(history_db._needs_rule_notice('recover', dict(check, reused=0)))
            verified, note = self.invoke(path, 'verify')
            self.assertTrue(json.loads(verified)['verified'])
            self.assertEqual(self.invoke(path, 'verify', terminal=False), (verified, ''))
            totals, coverage_note = self.invoke(path, 'summary')
            self.assertEqual(json.loads(totals)['counts']['included'], 1)
            _, export_note = self.invoke(path, 'export', '--format', 'json', '-o', str(target))
            metrics = json.loads(target.read_text(encoding='utf-8'))['games'][0]['players'][0]['metrics']
            self.assertEqual([metrics[k] for k in ('kills', 'deaths', 'assists', 'minion_kills', 'net_worth')],
                             [3, 3, 2, 17, 750])
            self.assertEqual(hashlib.sha256(path.read_bytes()).digest(), original)
            for message in (note, coverage_note, export_note):
                self.assertIn('decoder rule version is unknown', message)
                self.assertIn('separate new database', message)

    def test_empty_store_has_no_old_results(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'empty.db'
            for action in ('init', 'verify', 'summary'):
                _, note = self.invoke(path, action)
                self.assertEqual(note, '')

    def test_withheld_recovery_keeps_its_own_guidance(self):
        skipped = dict(reused=1, recording={'status': 'excluded'})
        self.assertFalse(history_db._needs_rule_notice('recover', skipped))
        self.assertTrue(history_db._needs_rule_notice('ingest', {'reused': 1}))
        self.assertFalse(history_db._needs_rule_notice('ingest', {'reused': 0}))

    def test_recovery_help_keeps_source_review_and_distinguishes_rule_version(self):
        output = io.StringIO()
        with redirect_stdout(output), self.assertRaises(SystemExit) as stop:
            history_db.main(['recover', '--help'])
        self.assertEqual(stop.exception.code, 0)
        help_text = ' '.join(output.getvalue().split())
        for term in ('Never derive a trusted reference', 'Exit 3', 'decoder rule version is unknown'):
            self.assertIn(term, help_text)

    def test_history_detail_discloses_missing_revision(self):
        page = Path(history_db.__file__).with_name('history_assets') / 'page.html'
        text = page.read_text(encoding='utf-8')
        self.assertTrue('해독기 규칙 버전 미확인' in text and '별도 새 DB' in text)
