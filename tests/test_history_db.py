"""Exercise the public commands and their private-by-default error and output paths."""

from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from tests.test_history_data import fixture
from vg.decoder_v2.history_db import main


class CommandTests(unittest.TestCase):
    def setUp(self):
        owner = tempfile.TemporaryDirectory()
        self.addCleanup(owner.cleanup)
        self.root = Path(owner.name)
        self.db = self.root / 'sensitive.sqlite'
        self.start, _ = fixture(self.root, 'owner-only', label='새벽')

    def invoke(self, action, *args, code=0):
        params = [action] if action == 'stage' else [action, '--db', str(self.db)]
        with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
            status = main(params + list(map(str, args)))
        self.assertEqual(status, code, err.getvalue())
        msg = out.getvalue() or err.getvalue()
        self.assertFalse(out.getvalue() and err.getvalue())
        for value in (str(self.root), 'sensitive', 'owner-only', '새벽', 'replay_scope', 'sha256:'):
            self.assertNotIn(value, msg)
        return json.loads(msg)

    def test_public_workflow_and_private_export_is_opt_in_twice(self):
        self.assertEqual(self.invoke('init')['schema_version'], 3)
        self.assertEqual(self.invoke('ingest', self.start)['inserted'], 1)
        self.assertNotIn('새벽'.encode(), self.db.read_bytes())
        self.assertEqual(len(self.invoke('search', 'P1')['hits']), 1)
        self.assertFalse(self.invoke('search', '새')['hits'])
        self.assertEqual(self.invoke('ingest', '--private-names', self.start)['refreshed'], 1)
        with patch('sys.stdin', io.StringIO('새벽\n')):
            self.assertEqual(len(self.invoke('search')['hits']), 2)
        self.assertTrue(self.invoke('verify')['verified'])
        self.assertEqual(self.invoke('summary')['selected_by_stage'], {'recorded': 1})
        html = self.root / 'report.html'
        self.invoke('export', '-o', html)
        self.assertNotIn('새벽', html.read_text(encoding='utf-8'))
        archive = self.root / 'owner.zip'
        self.invoke('export', '--private-names', '--format', 'zip', '-o', archive)
        with ZipFile(archive) as z:
            self.assertIn('새벽'.encode(), z.read('history.json'))
            self.assertIn('matches/M001.html', z.namelist())

    def test_stage_is_explicit_and_retries_never_require_the_original(self):
        spool = self.root / 'queue'
        self.assertTrue(self.invoke('stage', '--complete', '--spool', spool, self.start)['published'])
        self.assertFalse(self.invoke('stage', '--complete', '--spool', spool, self.start)['published'])
        self.start.unlink()
        self.assertEqual(self.invoke('ingest', '--spool', spool)['inserted'], 1)
        self.assertEqual(self.invoke('ingest', '--spool', spool)['reused'], 1)

    def test_failure_is_anonymous_and_partial_returns_a_distinct_exit_code(self):
        bad = self.root / 'owner-only-bad.0.vgr'
        bad.write_bytes(b'')
        status = self.invoke('ingest', self.root, code=2)
        self.assertEqual(status['error'], 'batch_rolled_back')
        self.assertFalse(self.db.exists())
        result = self.invoke('ingest', '--allow-partial', self.root, code=3)
        self.assertEqual(result['failed'], [dict(input=1, reason='replay_empty')])
        self.assertEqual(result['inserted'], 1)
        self.assertEqual(self.invoke('ingest', '--observations', bad, self.root, code=2)['error'],
                         'pair_observations_and_screens')

    def test_export_never_overwrites_a_source_database_or_report(self):
        self.invoke('ingest', self.start)
        old = self.root / 'existing.html'
        old.write_bytes(b'previous')
        for path in (self.start, self.db, old):
            data = path.read_bytes()
            self.assertEqual(self.invoke('export', '-o', path, code=2)['error'], 'new_output_required')
            self.assertEqual(path.read_bytes(), data)
        self.db = self.start
        self.assertEqual(self.invoke('init', code=2)['error'], 'database_extension_required')

    def test_html_escapes_private_player_content(self):
        replay, _ = fixture(self.root, 'unsafe', label='</script><script>bad()</script>')
        self.invoke('ingest', '--private-names', replay)
        html = self.root / 'result.html'
        self.invoke('export', '--private-names', '-o', html)
        data = html.read_text(encoding='utf-8')
        self.assertNotIn('<script>bad()</script>', data)
        self.assertIn('Content-Security-Policy', data)
