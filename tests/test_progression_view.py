"""The advancement inspector is opt-in and exports only attributed, scoped data."""

import json
from pathlib import Path
import re
import tempfile
import unittest

from tests.test_native_roster import anchor, roster
from tests.test_progression_evidence import close, grant, hero, step
from tests.test_record_view import unpack
from vg.decoder_v2.record_inspection import Inspection
from vg.decoder_v2.record_view import PAGE, package, render
from vg.decoder_v2.timeline_view import _digest


class ProgressionViewTests(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.p = Path(t.name) / 'do-not-surface.0.vgr'
        self.q = self.p.with_name('do-not-surface.1.vgr')
        self.p.write_bytes(anchor() + roster(7, name=b'local-private') + hero() + step(1)
                           + close(1) * (PAGE - 7))
        self.q.write_bytes(anchor(2, game=102) + hero(2, xp=2, ranks=(0, 0, 1)) +
                           step(2) + grant(2) + close(3))

    def test_checkpoint_crossing_wire_pages_has_both_predictors_and_exact_links(self):
        x = Inspection(self.p, progression=True)
        package_data = package(x)
        sparse = unpack(package_data['advancement'])
        self.assertEqual(sparse['changes'], x.training.changes)
        self.assertEqual(sparse['skills'], x.training.skills)
        self.assertIsNone(sparse['barrier'])
        self.assertEqual(dict(sparse['rows']), x.training.rows)
        last = len(x.book) - 1
        self.assertGreaterEqual(last, PAGE)
        row = dict(sparse['rows'])[last]['checks'][0]
        self.assertLess(row['source'], PAGE)
        self.assertEqual(row['ranks']['wide_tick_sources'], [PAGE])
        self.assertEqual(row['ranks']['step_sources'], [])
        self.assertEqual(unpack(package_data['pages'][1])[0][0], ['P1', 8])
        for secret in (self.p.stem, 'local-private', 'opaque'.encode().hex(), x.book.scope):
            self.assertNotIn(secret, json.dumps(sparse))

    def test_gap_barrier_survives_encoding(self):
        self.q.write_bytes(anchor(11, game=111) + hero(11) + close(12))
        x = Inspection(self.p, progression=True)
        sparse = unpack(package(x)['advancement'])
        self.assertEqual(sparse['barrier'], PAGE - 3)
        self.assertTrue(dict(sparse['rows'])[PAGE - 3]['review'])
        self.assertFalse(x.training.seek(PAGE - 3, before=True)['skills'])

    def test_old_payloads_unchanged_and_new_source_is_self_contained(self):
        for flag in (False, True):
            self.assertNotIn('advancement', package(Inspection(self.p, evidence=flag)))
        x = Inspection(self.p, progression=True)
        x.state.profiles[0]['hero'] = '</script><script>danger()</script>'
        html = render(x)
        self.assertIn('스킬 · XP 검증', html)
        for forbidden in ('.innerHTML', 'unsafe-inline', self.p.stem, 'local-private', '<script>danger()'):
            self.assertNotIn(forbidden, html)
        self.assertIn("default-src 'none'", html)
        for tag in ('script', 'style'):
            body, = re.findall('<' + tag + '>(.*?)</' + tag + '>', html, re.DOTALL)
            self.assertIn('sha256-' + _digest(body), html)
