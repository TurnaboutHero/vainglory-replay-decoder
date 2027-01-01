"""Synthetic single-report paths and the separate multi-file receipt contract."""
from contextlib import redirect_stderr, redirect_stdout
import errno
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tests.test_growth_export import recording
from vg.core.replay_output import (
    ReportInputs, ReplayOutputError, publish_report_set, write_report_output,
)
from vg.core.report_recovery import load_receipt
from vg.decoder_v2 import history_db


class SingleReportPaths(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()

    def available(self, name):
        # Probe the actual filesystem, including any per-path limit on Windows.
        target = self.root / name
        try:
            target.touch(exist_ok=False)
        except OSError as error:
            if error.errno == errno.ENAMETOOLONG or getattr(error, 'winerror', None) == 206:
                self.skipTest('The destination itself is not supported on this filesystem')
            raise
        target.unlink()
        return target

    def test_legal_long_single_file_create_and_replace(self):
        for name in ('a' * 250 + '.json', '가' * 82 + '.json'):
            with self.subTest(length=len(os.fsencode(name))):
                target = self.available(name)
                write_report_output(ReportInputs(), target, '하나')
                self.assertEqual(target.read_text(encoding='utf-8'), '하나')
                write_report_output(ReportInputs(), target, b'two')
                self.assertEqual(target.read_bytes(), b'two')
                self.assertEqual(list(self.root.glob('*.tmp')), [])

    def test_recovery_publishes_the_first_time_and_refuses_replacement(self):
        target = self.available('가' * 82 + '.html')
        source = self.root / 'input'
        source.mkdir()
        raw = recording()[0]
        start = source / 'sample.0.vgr'
        start.write_bytes(raw)
        database = self.root / 'history.db'
        args = ['recover', str(source), '--db', str(database), '--spool',
                str(self.root / 'copies'), '--reviewed-export', '-o', str(target)]
        with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
            self.assertEqual(history_db.main(args), 0, err.getvalue())
        result = json.loads(out.getvalue())
        self.assertEqual((result['inserted'], result['reused']), (1, 0))
        self.assertTrue(result['db_verified'])
        report, store = target.read_bytes(), database.read_bytes()
        self.assertIn(b'history-data', report)
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as err:
            self.assertEqual(history_db.main(args), 2)
        self.assertEqual(json.loads(err.getvalue())['error'], 'new_output_required')
        self.assertEqual((target.read_bytes(), database.read_bytes()), (report, store))
        self.assertEqual(start.read_bytes(), raw)
        self.assertEqual(list(self.root.glob('*.tmp')), [])

    def test_staging_never_uses_its_final_name_and_keeps_old_bytes_on_failure(self):
        for name in ('result.txt', '.vgr-example.tmp', '.VGR-example.tmp'):
            with self.subTest(name=name):
                target = self.root / name
                target.write_bytes(b'previous')
                with patch('vg.core.replay_output.os.replace', side_effect=OSError) as replace:
                    with self.assertRaises(ReplayOutputError) as raised:
                        write_report_output(ReportInputs(), target, b'next')
                staged, final = replace.call_args.args
                self.assertEqual(raised.exception.code, 'publication_failed')
                self.assertEqual(final, target)
                self.assertEqual(staged.parent, target.parent)
                self.assertNotEqual(staged, final)
                self.assertFalse(staged.exists())
                self.assertEqual(final.read_bytes(), b'previous')
                with self.assertRaises(ReplayOutputError):
                    write_report_output(ReportInputs(files=(final,)), final, b'alias')
                self.assertEqual(final.read_bytes(), b'previous')

    def test_set_receipt_still_requires_the_output_name(self):
        target = self.root / 'index.json'
        receipt = self.root / 'receipt.json'
        publish_report_set(ReportInputs(), {target: 'ok'}, receipt)
        saved = load_receipt(receipt)
        entry, = saved['entries']
        self.assertTrue(Path(entry['staged']).name.startswith('.index.json.'))
        entry['staged'] = str(self.root / '.other.tmp')
        receipt.write_text(json.dumps(saved), encoding='utf-8')
        with self.assertRaises(ReplayOutputError) as raised:
            load_receipt(receipt)
        self.assertEqual(raised.exception.code, 'recovery_required')
        self.assertEqual(target.read_text(), 'ok')
