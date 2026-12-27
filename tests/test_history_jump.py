"""History navigation is a separate, opt-in capability of the local viewer."""

from pathlib import Path
import tempfile
import unittest

from tests.test_history_data import fixture
from vg.decoder_v2.match_timeline import decode_timeline
from vg.decoder_v2.timeline_view import render_timeline


class HistoryJumpTests(unittest.TestCase):
    def test_alias_and_view_rules_are_local_to_history_reports(self):
        with tempfile.TemporaryDirectory() as tmp:
            start, _ = fixture(Path(tmp), 'synthetic', label='Display-Probe')
            doc = decode_timeline(start)
        plain = render_timeline(doc, include_growth=True)
        comparison = render_timeline(doc, include_growth=True, linked_player=True)
        history = render_timeline(doc, include_growth=True, history_jump=True)
        self.assertNotIn('openHistoryPoint', plain + comparison)
        self.assertNotIn('openComparisonPoint', plain + history)
        self.assertIn('openComparisonPoint', comparison)
        self.assertIn('openHistoryPoint', history)
        for page in (plain, comparison, history):
            self.assertNotIn('synthetic.0.vgr', page)
            self.assertNotIn('Display-Probe', page)
        for flags in ({}, {'include_flow': True}, {'include_growth': True, 'linked_player': True}):
            with self.assertRaises(ValueError):
                render_timeline(doc, history_jump=True, **flags)
