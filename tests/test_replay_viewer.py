"""Hand-written assertions, independent of the rendered HTML and reader output."""
import base64
from contextlib import redirect_stderr
import hashlib
import io
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tests.test_native_inventory import anchor, packet
from tests.test_native_roster import roster
from tests.test_native_stats import attribute, resource
from tests.test_player_state_service import recording, state_snapshot
from tests.viewer_example import example
from vg.decoder_v2.record_playback import viewer


MODULE = 'vg.decoder_v2.record_playback.viewer'


def unpack(page):
    return json.loads(re.search(r'<script id="data" type="application/json">([^<]*)</script>', page)[1])


class ViewerTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'private source.0.vgr'
        self.out = Path(tmp.name) / 'new viewer.html'
        self.path.write_bytes(example())

    def export(self, *args):
        result = subprocess.run([sys.executable, '-B', '-m', MODULE, self.path, *args, '-o', self.out],
                                capture_output=True, timeout=45)
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, b'', b''))
        return self.out.read_text(encoding='utf-8')

    def project(self, content, tail=None):
        self.path.write_bytes(content)
        if tail:
            self.path.with_name('private source.1.vgr').write_bytes(tail)
        cursor = viewer.Playback(viewer.Inspection(self.path, evidence=True))
        return viewer.model(cursor, 0, verify=True)

    def test_module_cli_manual_counter_examples_and_same_value_write(self):
        data = unpack(self.export('--tick', '3', '--tie', '1', '--verify', '--synthetic'))
        self.assertEqual(self.path.read_bytes(), example())
        self.assertEqual(data['focus']['record'], 6)
        self.assertEqual(data['groups'][3:5], [[5, '0', 121.5, 36.5], [8, '0', 122.5, 37.5]])
        self.assertEqual(data['verification']['checked'], 16)
        self.assertEqual(data['verification']['scope'], 'index_only')
        self.assertEqual(data['summary']['schema'], 'decoder_v2.record_playback.v1')
        self.assertEqual(data['timeline']['schema'], 'decoder_v2.match_timeline.v1')
        self.assertEqual([row[0] for row in data['timeline']['changes']], [3, 4, 5, 6, 8, 9, 10, 11, 12])
        rows = data['rows']
        self.assertNotIn('0', rows)
        for n, key, expected in [('3','P1.',[3,1,7,42,350,1150]), ('4','P2.',[0,2,5,0,0,700])]:
            self.assertEqual([rows[n][key + name][1] for name in (
                'kills', 'deaths', 'assists', 'minion_kills', 'gold_balance', 'net_worth')], expected)
        self.assertEqual(rows['5']['P1.kills'], [5, 4, 'set', 'changed'])
        self.assertEqual(rows['6']['P1.kills'], [6, 5, 'set', 'changed'])
        self.assertEqual(rows['7']['P2.kills'], [7, 0, 'set', 'unchanged'])
        self.assertEqual(rows['14']['P2.minion_kills'], [14, None, 'checkpoint_conflict', 'unavailable'])
        self.assertFalse(data['summary']['capture_verified'])
        self.assertFalse(data['position_verified'])
        self.assertNotIn('samples', data)

    def test_repeated_inventory_zero_quantity_empty_and_gold(self):
        rows = self.project(example())['rows']
        self.assertEqual([item['quantity'] for item in rows[3]['P1.items'][1]], [1, 1])
        self.assertEqual(rows[4]['P2.items'][1], [])
        self.assertEqual(rows[11]['P2.items'][1][0]['quantity'], 0)
        self.assertEqual(rows[12]['P2.items'][1], [])
        self.assertEqual(rows[8]['P1.gold_balance'][1], 425.25)
        self.assertEqual(rows[8]['P1.net_worth'][1], 1225.25)

    def test_privacy_and_offline_csp(self):
        page = self.export()
        data = unpack(page)
        for value in ('SYNTHETIC-A', 'SYNTHETIC-B', 'UNEXPOSED', 'private source', str(self.path.parent),
                      'native_actor_id', 'instance_id', 'payload_hex', 'file_path'):
            self.assertNotIn(value, page)
        self.assertFalse(data['synthetic'])
        self.assertEqual(page.count('<script'), 2)
        self.assertIn("connect-src 'none'", page)
        for tag in ['style', 'script']:
            code = re.search(r'<' + tag + r'>(.*?)</' + tag + '>', page, re.S)[1]
            encoded = base64.b64encode(hashlib.sha256(code.encode()).digest()).decode()
            self.assertIn(f"{tag}-src 'sha256-{encoded}'", page)
        data['summary']['players'][0]['hero'] = '</script><script>untrusted()</script>'
        escaped = viewer.render(data)
        self.assertEqual(escaped.count('<script'), 2)
        self.assertEqual(unpack(escaped), data)

    def test_input_protection_and_bad_addresses(self):
        self.out.write_bytes(b'keep')
        for args in (['-o', self.out], ['-o', self.path], ['-o', self.out.with_suffix('.VGR')],
                     ['--record', '16'], ['--record', '-1'], ['--tick', '3', '--tie', '3'],
                     ['--tick', '12'], ['--tie', '0'], ['--record', '0', '--tick', '0']):
            if '-o' not in args:
                args = args + ['-o', self.out.with_name('absent.html')]
            with self.subTest(args=args), redirect_stderr(io.StringIO()):
                try:
                    code = viewer.main([str(self.path), *map(str, args)])
                except SystemExit as exc:
                    code = exc.code
                self.assertEqual(code, 2)
        self.assertEqual(self.path.read_bytes(), example())
        self.assertEqual(self.out.read_bytes(), b'keep')
        self.assertEqual(set(self.path.parent.iterdir()), {self.path, self.out})

    def test_late_association_source_is_distinct_from_visibility(self):
        data = self.project(anchor(0, 0) + state_snapshot() + attribute(1) + roster(7, time=2))
        self.assertEqual(set(data['rows']), {3})
        self.assertEqual(data['rows'][3]['P1.kills'], [2, 2, 'linked', 'baseline'])
        self.assertEqual(data['rows'][3]['P1.deaths'][0], 1)

    def test_gap_cannot_resurrect_a_timeline_value(self):
        data = self.project(recording() + attribute(8) + attribute(9, 4, mode=1))
        self.assertEqual(data['breaks'][3], 'gap')
        self.assertNotIn(3, data['rows'])
        self.assertEqual(data['timeline']['held'], 1)
        self.assertEqual(data['rows'][4]['P1.kills'][1], 4)

    def test_blocked_sections_withhold_state_and_untrusted_clock(self):
        self.path.with_name('private source.2.vgr').write_bytes(anchor(130, 45))
        data = unpack(self.export('--record', '5'))
        self.assertIn('missing_sections', data['summary']['state_blockers'])
        self.assertFalse(data['rows'])
        self.assertIsNone(data['timeline'])
        self.assertTrue(all(g[3] is None for g in data['groups']))

    def test_unmapped_and_reversed_projection_keep_source_order(self):
        data = self.project(recording(), anchor(1, 120) + packet(2, 0xffff))
        self.assertEqual(data['summary']['clock'], 'record_order_only')
        self.assertTrue(all(g[3] is None for g in data['groups']))
        data = self.project(anchor(0, 0) + packet(2, 0xffff), anchor(2, 1.5) + packet(4, 0xffff))
        self.assertEqual(data['groups'][1:3], [(1,'0',2,2), (2,'1',2,1.5)])
        self.assertEqual(data['summary']['reversals'], 1)

    def test_unsupported_field_never_leaks_prior_writes(self):
        data = self.project(recording() + resource(1, float('nan'), index=6))
        self.assertEqual(data['summary']['players'][0]['support']['gold'], 'unsupported_state')
        self.assertFalse(any('P1.gold_balance' in edit for edit in data['rows'].values()))
        self.assertEqual(data['rows'][2]['P1.kills'][1], 1)

    def test_independent_contract_disagreements_prevent_publication(self):
        for field in ('clock', 'roster', 'tick', 'value', 'order'):
            timeline = viewer.decode_timeline(self.path)
            if field == 'clock':
                timeline['clock']['ticks'][3][2] = 999
            elif field == 'roster':
                timeline['players'][0]['key'] = 'P8'
            elif field == 'tick':
                timeline['changes'][2]['tick'] = 0
            elif field == 'value':
                timeline['changes'][2]['values']['kills'] = 9
            else:
                timeline['changes'][2:4] = reversed(timeline['changes'][2:4])
            with self.subTest(field=field), patch.object(viewer, 'decode_timeline', return_value=timeline), \
                    redirect_stderr(io.StringIO()) as err:
                self.assertEqual(viewer.main([str(self.path), '-o', str(self.out)]), 2)
                self.assertIn('withheld', err.getvalue())
                self.assertFalse(self.out.exists())

    def test_staged_output_rechecks_sources(self):
        render = viewer.render
        def change_in_between(data):
            self.path.write_bytes(anchor())
            return render(data)
        with patch.object(viewer, 'render', side_effect=change_in_between), redirect_stderr(io.StringIO()):
            self.assertEqual(viewer.main([str(self.path), '-o', str(self.out)]), 2)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_counter_above_js_safe_integer_keeps_exact_digits(self):
        data = self.project(recording() + attribute(1, 2**60, mode=1))
        self.assertEqual(data['rows'][3]['P1.kills'][1], str(2**60))
