"""Synthetic user inputs for the installed history recovery command."""

from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tests.test_growth_export import recording
from tests.test_match_timeline import end
from tests.test_native_inventory import anchor
from vg.core.stat_evidence import frame_scope
from vg.decoder_v2.history_db import main
from vg.decoder_v2.history_sources import stage_file


class RecoveryCommandTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.source = self.root / 'inbox'
        self.source.mkdir()
        self.db = self.root / 'private.sqlite3'
        self.spool = self.root / 'copies'
        self.start = self.source / 'owner-only.0.vgr'
        self.tail = self.source / 'owner-only.1.vgr'
        # This reference is fixed before writing or changing the input directory.
        self.first = recording()[0][:-len(end(189))]
        self.last = anchor(189, 189, b'*GameMode_HF_Ranked*') + end(189)
        self.reference = frame_scope([(0, self.first), (1, self.last)])
        self.start.write_bytes(self.first)

    def recover(self, output, *options, code=0, source=None):
        args = ['recover', source or self.source, '--db', self.db, '--spool', self.spool,
                '-o', self.root / output, *options]
        with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
            status = main(list(map(str, args)))
        self.assertEqual(status, code, err.getvalue())
        self.assertFalse(out.getvalue() and err.getvalue())
        msg = err.getvalue() if code == 2 else out.getvalue()
        for token in (str(self.root), 'owner-only', 'private.sqlite3', 'sha256:', 'Same'):
            self.assertNotIn(token, msg)
        result = json.loads(msg)
        self.assertTrue(result['next_step'])
        return result

    def test_no_independent_reference_or_review_holds_before_writing(self):
        self.tail.write_bytes(self.last)
        result = self.recover('unused.html', code=2)
        self.assertEqual(result['error'], 'source_review_required')
        self.assertIn('--reviewed-export', result['next_step'])
        self.assertIn('--expected-source-scope', result['next_step'])
        self.assertIn('independent', result['next_step'])
        self.assertFalse(self.db.exists() or self.spool.exists() or (self.root / 'unused.html').exists())

    def test_pinned_retry_checks_current_input_before_reusing_a_copy(self):
        pin = ['--expected-source-scope', self.reference]
        for value, reason in [('invalid', 'invalid_source_scope'), (self.reference, 'source_scope_mismatch')]:
            result = self.recover('unused.html', '--expected-source-scope', value, code=2)
            self.assertEqual(result['error'], reason)
        self.assertFalse(self.db.exists() or self.spool.exists())
        self.tail.write_bytes(self.last)
        result = self.recover('full.html', *pin, source=self.start)
        self.assertEqual(result['source_check'], 'ordered_bytes_match')
        self.assertTrue(result['db_verified'])
        self.assertEqual(result['counts']['included'], 1)
        self.tail.write_bytes(self.last + b'x')
        self.assertEqual(self.recover('changed.html', *pin, code=2)['error'], 'source_scope_mismatch')
        self.assertFalse((self.root / 'changed.html').exists())
        self.assertEqual(next(self.spool.glob('*/part.1.vgr')).read_bytes(), self.last)

    def test_missing_end_retry_same_folder_and_repeated_input(self):
        flag = '--reviewed-export'
        first = self.recover('short.html', flag, code=3)
        self.assertEqual(first['recording']['reason'], 'missing_end')
        self.assertEqual(first['counts']['included'], 0)
        self.assertTrue((self.root / 'short.html').is_file())
        self.tail.write_bytes(self.last)
        result = self.recover('full.html', flag)
        self.assertEqual(result['source_check'], 'manual_review_only')
        self.assertEqual(result['sources'], 1)
        self.assertEqual(result['counts']['included'], 1)
        self.assertEqual(result['counts']['excluded'], 1)
        self.assertEqual(result['recording']['id'], 'M002')
        self.assertEqual(result['name_mode'], 'aliases')
        html = (self.root / 'full.html').read_text(encoding='utf-8')
        data = html.split('<script id="history-data" type="application/json">')[1].split('</script>')[0]
        game, = json.loads(data)['games']
        self.assertTrue(all(p['display_name'] is None for p in game['players']))
        again = self.recover('again.html', flag)
        self.assertEqual((again['inserted'], again['reused'], again['new_copy']), (0, 1, False))
        self.assertEqual(again['counts'], result['counts'])
        self.tail.unlink()
        older = self.recover('older.html', flag, code=3)
        self.assertEqual(older['counts']['included'], 1)
        self.assertEqual(older['recording'], first['recording'])
        self.assertEqual(len(list(self.spool.glob('*/.history-seal.json'))), 2)
        self.assertEqual(self.start.read_bytes(), self.first)

    def test_no_write_for_ambiguous_inputs_or_unsafe_destinations(self):
        extra = self.source / 'other.0.vgr'
        extra.write_bytes(self.first)
        flag = '--reviewed-export'
        self.assertEqual(self.recover('x.html', flag, code=2)['error'], 'single_export_required')
        extra.unlink()
        gap = self.source / 'owner-only.2.vgr'
        gap.write_bytes(self.last)
        self.assertEqual(self.recover('x.html', flag, code=2)['error'], 'replay_gap')
        gap.unlink()
        original = self.root / 'keep.html'
        original.write_bytes(b'keep')
        self.assertEqual(self.recover('keep.html', flag, code=2)['error'], 'new_output_required')
        self.assertEqual(original.read_bytes(), b'keep')
        self.assertEqual(self.recover('inbox/x.html', flag, code=2)['error'], 'separate_locations')
        self.assertEqual(self.recover('missing/x.html', flag, code=2)['error'], 'private_folder_required')
        self.assertFalse(self.db.exists() or self.spool.exists())

    def test_explicit_start_protects_its_folder_before_any_write(self):
        self.tail.write_bytes(self.last)
        nested = self.source / 'subdir'
        nested.mkdir()
        original_db, original_spool = self.db, self.spool
        cases = [
            ('inbox/report.html', self.db, self.spool),
            ('inbox/subdir/report.html', self.db, self.spool),
            ('report.html', self.source / 'history.db', self.spool),
            ('report.html', self.db, self.source / 'copies'),
        ]
        alias = self.root / 'alias'
        try:
            alias.symlink_to(self.source, target_is_directory=True)
        except (NotImplementedError, OSError):
            pass  # File, directory and nested cases still run without symlink privileges.
        else:
            cases.append(('alias/report.html', self.db, self.spool))
        original = set(self.root.rglob('*'))
        for output, database, spool in cases:
            with self.subTest(output=output, database=database, spool=spool):
                self.db, self.spool = database, spool
                result = self.recover(output, '--reviewed-export', source=self.start, code=2)
                self.assertEqual(result['error'], 'separate_locations')
                self.assertEqual(set(self.root.rglob('*')), original)
                self.assertEqual(self.start.read_bytes(), self.first)
                self.assertEqual(self.tail.read_bytes(), self.last)
        self.db, self.spool = original_db, original_spool
        ok = self.recover('report.html', '--reviewed-export', source=self.start)
        self.assertEqual(ok['counts']['included'], 1)

    def test_only_the_selected_copy_is_imported_even_with_an_unrelated_damaged_copy(self):
        stage_file(self.spool, self.start)
        next(self.spool.glob('*/part.0.vgr')).write_bytes(b'broken')
        self.tail.write_bytes(self.last)
        result = self.recover('single.html', '--reviewed-export', source=self.start)
        self.assertEqual((result['sources'], result['counts']['total'], result['counts']['included']), (1, 1, 1))
        self.assertEqual(self.recover('again.html', code=2)['error'], 'source_review_required')
        self.assertFalse((self.root / 'again.html').exists())

    def test_symlink_loop_errors_are_anonymous(self):
        try:
            self.spool.symlink_to(self.spool, target_is_directory=True)
        except (NotImplementedError, OSError):
            self.skipTest('directory symlinks unavailable')
        self.assertEqual(self.recover('x.html', '--reviewed-export', code=2)['error'], 'invalid_spool')
        self.spool = self.spool / 'nested'
        self.assertEqual(self.recover('x.html', '--reviewed-export', code=2)['error'], 'private_folder_required')
        self.assertFalse(self.db.exists() or (self.root / 'x.html').exists())

    def test_retry_after_report_failure_keeps_the_store_and_rechecks_the_seal(self):
        self.tail.write_bytes(self.last)
        with patch('vg.decoder_v2.history_db.stage_payload', side_effect=OSError('owner-only')):
            failed = self.recover('first.html', '--reviewed-export', code=2)
        self.assertIn('retry', failed['next_step'])
        self.assertTrue(self.db.is_file())
        self.assertFalse((self.root / 'first.html').exists())
        again = self.recover('retry.html', '--reviewed-export')
        self.assertEqual(again['reused'], 1)
        next(self.spool.glob('*/part.1.vgr')).write_bytes(b'changed')
        self.assertEqual(self.recover('x.html', '--reviewed-export', code=2)['error'], 'invalid_seal')
        self.assertFalse((self.root / 'x.html').exists())
