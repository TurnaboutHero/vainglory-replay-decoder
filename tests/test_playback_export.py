"""Synthetic API, old/new CLI isolation, output safety and offline reader contract."""
from contextlib import redirect_stderr, redirect_stdout
import base64
import gzip
import hashlib
import io
import json
from pathlib import Path
import re
import shutil
import struct
import subprocess
from tempfile import TemporaryDirectory
import unittest

from vg.decoder_v2.inspect_records import main as old_main
from vg.decoder_v2.record_inspection import Inspection
from vg.decoder_v2.record_playback import Playback
from vg.decoder_v2.record_playback.__main__ import main
from vg.decoder_v2.record_playback.report import render


def record(t, opcode=0xf00d, payload=b''):
    return struct.pack('>fIH', t, 2 + len(payload), opcode) + payload


def anchor(t, game):
    return record(t, 0x046f, struct.pack('>64sfB', b'*GameMode_HF_Test*', game, 0))


def call(path, *options, entry=main):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        try:
            code = entry([str(path), *map(str, options)])
        except SystemExit as exc:
            code = exc.code
    return code, out.getvalue(), err.getvalue()


def archive(html):
    payload = re.search(r'<script id="pack" [^>]+>([^<]+)</script>', html)[1]
    return gzip.decompress(base64.b64decode(payload, validate=True))


class Exports(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.path = self.base / 'do-not-disclose.0.vgr'
        self.inert = b'</script><script>private_label()</script>'
        self.core = (anchor(5, 1) + record(5.25) + record(6, payload=self.inert)
                     + record(6, payload=b'abcdef') + record(6.75) + record(7))
        self.path.write_bytes(self.core)

    def ok(self, *args):
        code, out, err = call(self.path, *args)
        self.assertEqual((code, err), (0, ''))
        self.assertNotIn('do-not-disclose', out)
        self.assertNotIn('private_label', out)
        return json.loads(out)

    def test_input_not_changed_unselected_rows_preserved(self):
        control = call(self.path, '--record', 2, entry=old_main)
        self.assertEqual(control[0], 0)
        res = self.ok('--tick', 2, '--tie', 1, '--step', 'record', '--move', -1, '--verify')
        self.assertEqual(res['record'], 2)
        self.assertEqual(res['frame']['group'], [2, 4])
        self.assertEqual(res['frame']['position']['index'], 2)
        self.assertEqual(res['frame']['position']['payload_length'], len(self.inert))
        self.assertEqual(res['verification']['checked'], 6)
        self.assertIsNone(res['summary']['winner'])
        self.assertEqual(self.path.read_bytes(), self.core)
        self.assertEqual(control, call(self.path, '--record', 2, entry=old_main))

    def test_raw_and_projection_differ_even_when_held(self):
        r = self.ok('--record-second', 6)
        self.assertEqual(r['windows'][0]['runs'], [[2, 4, 2, 5]])
        self.assertFalse(r['windows'][0]['can_score_capture'])
        self.assertEqual(r['selected_coverage']['records'], 3)
        self.assertEqual(r['selected_coverage']['framed_bytes'], 36 + len(self.inert))
        self.assertEqual(r['selected_coverage']['residual_bytes'], 6 + len(self.inert))
        proj = self.ok('--projected-second', 2, '--span', 2)
        w = proj['windows'][0]
        self.assertEqual(w['runs'], r['windows'][0]['runs'])
        self.assertIn('unresolved_roster', w['reasons'])
        self.assertEqual(w['status'], 'withheld')
        self.assertIsNone(w['prefixes'])
        self.assertEqual(proj['selected_coverage']['records'], 4)
        self.assertEqual(self.ok('--record-second', 1)['selected_coverage']['records'], 0)

    def test_frame_clock_guard_and_timer_report_separate(self):
        o = self.ok('--section', 0, '--index', 2, '--timer-evidence', '--progression-evidence')
        self.assertEqual(o['frame']['position']['record_time'], 6)
        self.assertEqual(o['frame']['position']['projected_time'], 2)
        self.assertFalse(o['elapsed_check']['can_score_capture'])
        self.assertEqual(o['summary']['profile'], 'progression')
        self.assertNotIn('elapsed_check', self.ok('--section', 0))

    def test_reject_invalid_queries_rather_than_clamping(self):
        for args in [
            ('--record', -1), ('--record', 6), ('--record', 1, '--tie', 0),
            ('--tick', 2, '--tie', 2), ('--tick', 2, '--index', 1),
            ('--section', 0, '--index', 6), ('--section', 9),
            ('--move', 1), ('--step', 'group'), ('--step', 'record', '--move', -1),
            ('--record-second', -1), ('--projected-second', 2**31 - 1, '--span', 2),
            ('--timer-evidence',), ('--html',), ('--record', 0, '--span', 2),
            ('--projected-second', 1, '--span', 0), ('--record-second', 2, '--span', 121),
            ('--record', 1, '--section', 0), ('--packed',)
        ]:
            with self.subTest(args=args):
                code, out, err = call(self.path, *args)
                self.assertEqual(code, 2)
                self.assertFalse(out)
                self.assertNotIn(str(self.path), err)
        self.assertEqual(self.path.read_bytes(), self.core)

    def test_output_is_exclusive_and_has_no_raw_mode(self):
        out = self.base/'slice.json'
        self.assertEqual(call(self.path, '--record', 1, '-o', out)[:2], (0, ''))
        body = out.read_bytes()
        for bad in (out, self.path, self.base/'NEW.VGR', self.base/'do-not-disclose.4.vgr'):
            self.assertEqual(call(self.path, '-o', bad)[0], 2)
        self.assertEqual(call(self.path, '--raw')[0], 2)
        self.assertEqual(out.read_bytes(), body)
        self.assertEqual(self.path.read_bytes(), self.core)
        self.assertEqual(set(self.base.iterdir()), {out, self.path})

    def test_symlinks_not_followed(self):
        dest = self.base/'out.html'
        link = self.base/'link.0.vgr'
        try:
            dest.symlink_to(self.path)
            link.symlink_to(self.path)
        except OSError as exc:
            self.skipTest(type(exc).__name__)
        self.assertEqual(call(self.path, '--html', '-o', dest)[0], 2)
        self.assertEqual(call(link)[0], 2)
        self.assertEqual(self.path.read_bytes(), self.core)

    def test_offline_pack_data_and_content_policy(self):
        out = self.base/'view.html'
        self.assertEqual(call(self.path, '--html', '--verify', '--compact-refs',
                              '--record-second', '6', '-o', out), (0, '', ''))
        html = out.read_text(encoding='utf-8')
        self.assertIn("connect-src 'none'", html)
        self.assertEqual(html.count('<script'), 2)
        for tag in ('script', 'style'):
            text = re.search(r'<' + tag + r'>(.*?)</' + tag + r'>', html, re.S)[1]
            h = base64.b64encode(hashlib.sha256(text.encode()).digest()).decode()
            self.assertIn(tag + "-src 'sha256-" + h + "'", html)
        raw = archive(html)
        for secret in [b'private_label', self.inert.hex().encode(), b'do-not-disclose', str(self.base).encode()]:
            self.assertNotIn(secret, raw)
        data = json.loads(raw)
        self.assertEqual(data['verification']['checked'], 6)
        self.assertEqual(data['parts'][0]['section'], '0')
        self.assertEqual(len(data['codes']), 6)
        self.assertEqual(data['focus']['selected_coverage']['records'], 3)
        self.assertNotIn('innerHTML', html)
        self.assertNotIn('eval(', html)
        self.assertNotIn('fetch(', html)
        self.assertNotIn('src="http', html)

    def test_hostile_label_is_inert_and_deterministic(self):
        cursor = Playback(Inspection(self.path, evidence=True))
        cursor.view.state.profiles = [dict(key='P1', hero=self.inert.decode(), team=1, name='discard')]
        a = render(cursor, {'record': 2})
        self.assertEqual(a, render(cursor, {'record': 2}))
        self.assertNotIn('private_label', a)
        self.assertEqual(a.count('<script'), 2)
        self.assertEqual(json.loads(archive(a))['summary']['players'],
                         [dict(key='P1', hero=self.inert.decode(), team=1)])

    def test_empty_truncated_and_missing_sections_are_structural(self):
        self.path.write_bytes(b'')
        r = self.ok('--verify')
        self.assertEqual(r['summary']['records'], 0)
        self.assertIn('framing', r['summary']['state_blockers'])
        self.assertEqual(call(self.path, '--html', '-o', self.base/'empty.html')[0], 2)
        self.path.write_bytes(self.core + b'bad')
        r = self.ok('--record', 5, '--compact-refs')
        self.assertEqual(r['summary']['unframed'], 3)
        self.assertEqual(r['frame']['after']['players'], {})
        self.path.write_bytes(self.core)
        (self.base/'do-not-disclose.2.vgr').write_bytes(anchor(8, 4))
        r = self.ok('--section', 2)
        self.assertEqual(r['record'], 6)
        self.assertEqual(r['summary']['missing'], [[1, 1]])
        self.assertIn('missing_sections', r['summary']['state_blockers'])

    def test_bad_timestamp_cannot_reenter_the_ledger(self):
        self.path.write_bytes(record(0) + record(float('nan')) + record(1))
        r = self.ok('--verify')
        self.assertEqual(r['summary']['incomplete'][0]['reason'], 'nonfinite_time')
        self.assertEqual(r['verification']['checked'], 1)
        self.assertEqual(r['summary']['unframed'], 20)

    def test_json_offsets_and_same_stamp_cross_section(self):
        (self.base/'do-not-disclose.1.vgr').write_bytes(anchor(7, 3) + record(7))
        r = self.ok('--tick', 5, '--tie', 1)
        self.assertEqual(r['record'], 7)
        self.assertEqual(r['frame']['position']['offset'], len(anchor(7, 3)))
        self.assertEqual(self.ok('--record-second', 7)['windows'][0]['groups'], 2)

    def test_corrupt_memo_fails_even_if_final_value_would_recover(self):
        cur = Playback(Inspection(self.path, evidence=True), stride=2)
        cur._checkpoints[1]['P1.kills'] = 1
        with self.assertRaisesRegex(ValueError, 'checkpoint divergence'):
            cur.verify()

    def test_exact_section_bytes_and_packed_file_addresses(self):
        from tests.test_packed_sections import block
        first = block() + record(4, payload=b'abc')
        tail = block(4) + record(5, 0x03f1, bytes(6))
        self.path.write_bytes(first + tail)
        point = len(first)
        a = self.ok('--packed', '--file-offset', point)
        b = self.ok('--packed', '--section', 1, '--offset', 0)
        self.assertEqual(a, b)
        self.assertTrue(a['summary']['packed'])
        self.assertEqual(a['sections'][1]['file_start'], point)
        self.assertEqual(a['frame']['file_offset'], point)
        self.assertEqual(a['frame']['position']['offset'], 0)
        self.assertEqual(self.ok('--packed', '--file-offset', point, '--move', -1, '--step', 'record')
                         ['frame']['file_offset'], point - 13)
        for args in [('--section', 1, '--index', 0, '--offset', 0),
                     ('--file-offset', point - 1), ('--file-offset', point + 1),
                     ('--file-offset', len(first + tail)), ('--offset', 0)]:
            with self.subTest(args=args):
                self.assertEqual(call(self.path, '--packed', *args)[0], 2)
        self.path.write_bytes(first)
        (self.base / 'do-not-disclose.1.vgr').write_bytes(tail)
        self.assertEqual(call(self.path, '--file-offset', point)[0], 2)
        n = self.ok('--section', 1, '--offset', 0)
        self.assertEqual(n['frame']['position'], a['frame']['position'])
        self.assertIsNone(n['frame']['file_offset'])
        self.assertEqual(call(self.path, '--section', 0, '--offset', point)[0], 2)

    def test_combat_selection_and_conditional_state_are_separate(self):
        from tests.test_impact_totals import header, row
        from tests.test_spawn_links import START
        self.path.write_bytes(header() + row(at=1))
        weak = self.ok('--record', START)
        strong = self.ok('--record', START, '--combat-evidence')
        self.assertEqual(strong['summary']['profile'], 'combat')
        self.assertNotIn('certainly-not-for-export', json.dumps(strong))
        self.assertFalse(strong['summary']['capture_verified'])
        affected = [k for k, fields in strong['frame']['after']['players'].items()
                    if fields.get('pool_candidate', {}).get('visible') == START]
        self.assertEqual(len(affected), 1)
        for k in affected:
            self.assertNotIn('pool_candidate', weak['frame']['after']['players'][k])
            old = strong['frame']['before']['players'][k]['pool_candidate']
            new = strong['frame']['after']['players'][k]['pool_candidate']
            self.assertEqual((old['value'][0], new['value'][0]), (20, 18))
            self.assertEqual(old['source'], new['source'])
            self.assertEqual(new['relation'], 'computed')

    @unittest.skipUnless(shutil.which('node'), 'requires Node for the standalone reader model')
    def test_offline_reader_agrees_with_python_in_reverse_order(self):
        from tests.test_impact_totals import header, row
        from tests.test_spawn_links import destroy, signal, spawn
        from vg.decoder_v2.record_playback.report import payload

        # A checkpoint inside a long equal-time group. The other fixtures
        # include an invalid resource input, a gap and a projection reversal.
        cases = [
            (header() + spawn() + signal() + record(1.25) * 525 + destroy() + row(), header(4)),
            (header() + row(at=1) + record(2, 0x041e, b'?') + record(2) + record(9),),
            (anchor(0, 0) + record(1) + record(2), anchor(2, 1) + record(3) + record(4)),
        ]
        for idx, sections in enumerate(cases):
            with self.subTest(case=idx):
                path = self.base / f'case{idx}.0.vgr'
                for i, part in enumerate(sections):
                    path.with_name(f'case{idx}.{i}.vgr').write_bytes(part)
                c = Playback(Inspection(path, combat=True), compact=True, stride=13)

                def state(n, before):
                    return sorted(c._addresses(n, before).items(), key=lambda item: str(item[0]))

                rows = []
                for n in reversed(range(len(c.book))):
                    pos = c.book.position(n)
                    rows.append([n, str(pos.section), pos.index, pos.offset, pos.tick, pos.tie,
                                 state(n, True), state(n, False)])
                windows = [c.axis.window(second, axis) for axis, bins in c.axis.bins.items()
                           for second in bins if second >= 0]
                program = Path(__file__).with_name('playback_model.cjs')
                traces = {k: c.trace(k) for k, ref in c.refs.items() if ref[0] == 'register'}
                inputs = dict(data=payload(c, {}), rows=rows, windows=windows, traces=traces)
                subprocess.run(['node', str(program)], input=json.dumps(inputs), text=True, check=True,
                               cwd=self.base, timeout=30)

    def test_explicit_registration_walk_is_retrospective(self):
        from tests.test_impact_totals import header
        from tests.test_spawn_links import START, spawn, signal, destroy
        self.path.write_bytes(header()+spawn()+signal()+destroy()+signal(3))
        self.assertNotIn('trace', self.ok('--record', START))
        res = self.ok('--references-to', START)
        self.assertEqual(res['trace'], [START, START+1, START+2])
        self.assertEqual(res['registration'], START)
        self.assertNotIn('frame', res)
        self.assertEqual(call(self.path, '--references-to', START + 1)[0], 2)
        self.assertEqual(call(self.path, '--references-to', START, '--record', START)[0], 2)
