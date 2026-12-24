"""Prove redirected CLI output remains Unicode under a legacy code page."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from tests.test_product_quickstart import make_fixture


ROOT = Path(__file__).resolve().parents[1]


class CliEncodingTests(unittest.TestCase):
    def test_cli_outputs_utf8_when_inherited_console_encoding_is_cp1252(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            make_fixture(root)
            replay = root / 'replays/demo.0.vgr'
            env = {**os.environ, 'PYTHONIOENCODING': 'cp1252', 'PYTHONUTF8': '0'}
            def run(*args):
                proc = subprocess.run([sys.executable, '-B', *map(str, args)], cwd=ROOT,
                                      env=env, capture_output=True, text=True,
                                      encoding='utf-8', timeout=60)
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                return proc.stdout
            output = root / 'reports/한글.json'
            for module in ('vg.decoder_v2.decode_match', 'vg.core.vgr_parser'):
                self.assertIn('한글', run('-m', module, replay, '-o', output))
                self.assertTrue(json.loads(output.read_text(encoding='utf-8')))
            self.assertIn('─', run('-m', 'vg.analysis.batch_report', root / 'replays'))
            result = run(ROOT / 'vg/research/dictionary.py', 'search', '--opcode', '0449')
            self.assertTrue(any('\uac00' <= ch <= '\ud7a3' for ch in result))
