"""Exercise the opt-in paired comparison on invented section streams."""
import contextlib
import io
import json
from pathlib import Path
import struct
import tempfile
import unittest

from tests.test_companion_controls import direct, finish
from tests.test_impact_totals import S, T, header, row
from tests.test_native_inventory import packet
from tests.test_pool_paths_command import example
from vg.core.native_gold import _float32 as q
from vg.core.vgr_records import iter_records
from vg.decoder_v2.pool_paths import main, path_report
from vg.decoder_v2.record_inspection import Inspection


def middle(b=q(1.93000007), capacity=20., at=2.):
    data = bytearray(header(at, pool=0, observed=q(.93)))
    for r in iter_records(data):
        if r.opcode == 0x03f3 and struct.unpack_from('>I', r.payload, 8)[0] == T:
            struct.pack_into('>f', r.payload, 346, b)
            struct.pack_into('>f', r.payload, 46, capacity)
    return bytes(data)


def bridge(*, start=None, join=None, stop=None, before=b'', after=b''):
    _, c = example()
    return (start or header(pool=0, observed=1.) + direct(5, 2.) + row(-.14, at=1),
            (join or middle()) + before + direct(5, -1.93, at=3) + row(-.125, at=3) + after,
            stop or c)


class PairedCommandTests(unittest.TestCase):
    def view(self, *frames):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.p = Path(d.name, 'sensitive-local-name.0.vgr')
        for i, frame in enumerate(frames):
            self.p.with_name(f'sensitive-local-name.{i}.vgr').write_bytes(frame)
        return Inspection(self.p)

    def cli(self, *options):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(main([str(self.p), *options]), 0)
        self.assertEqual(err.getvalue(), '')
        for term in ('sensitive-local-name', 'certainly-not-for-export', str(self.p.parent)):
            self.assertNotIn(term, out.getvalue())
        return json.loads(out.getvalue())

    def report(self, *frames):
        return path_report(self.view(*frames), paired=True, details=True)['pairs']

    def test_optional_schema_and_default_outputs(self):
        a = self.view(*example())
        old = path_report(a, details=True)
        paired = path_report(a, details=True, paired=True)
        got = self.cli('--paired', '--details')
        self.assertEqual(got, json.loads(json.dumps(paired)))
        pairs = got.pop('pairs')
        self.assertTrue(got['schema_version'].endswith('.paired.v1'))
        got['schema_version'] = old['schema_version']
        paired.pop('pairs')
        paired['schema_version'] = old['schema_version']
        self.assertEqual(paired, old)
        self.assertEqual(got, self.cli('--details'))
        self.assertIsNone(got['selected_path'])
        self.assertFalse(any(got[k] is not None for k in
                             ('applied_damage', 'applied_healing', 'shield_absorption', 'kill_credit')))
        self.assertEqual(pairs['first']['partial']['joint'], dict(RR=0, RS=0, SR=1, SS=0))
        self.assertEqual(pairs['first']['partial']['opposed'], 1)
        self.assertNotIn('rows', self.cli('--paired')['pairs'])

    def test_crossing_retains_prefix_despite_a_different_middle_header(self):
        first = self.report(*bridge())
        entry, = first['rows']
        self.assertEqual(entry['arm'], 'cross')
        self.assertEqual(entry['joint'], ['SR'])
        self.assertEqual(entry['middle_hits'], ['S', 'B'])
        self.assertEqual(entry['reset']['R'], entry['before']['S'])
        self.assertNotEqual(entry['reset']['R'], entry['withdrawal'])
        self.assertLess(entry['grant'], entry['middle'])
        self.assertLess(entry['middle'], entry['debit'])
        self.assertEqual(first['cross']['partial']['triple']['SR'], 1)
        self.assertEqual(first['cross']['partial']['reset']['R'], 0)
        self.assertEqual(first['cross']['partial']['direct']['R'], 1)
        seed = self.cli('--paired', '--seed', str(entry['seed']))
        self.assertEqual(seed['pairs']['rows'], json.loads(json.dumps([entry])))
        self.assertEqual(seed['selected_window']['seed'], entry['seed'])
        other, = self.report(*bridge(join=middle(.25)))['rows']
        self.assertEqual(other['before'], entry['before'])
        self.assertEqual(other['masked'], entry['masked'])
        self.assertEqual(other['middle_hits'], [])
        self.assertEqual(other['joint'], ['SR'])
        self.assertEqual(other['reset']['R'], .25)

    def test_bridge_cannot_resume_after_a_cut_or_an_intervening_set(self):
        for before in (direct(5, 2., at=2, mode=1), direct(5, 1., at=2), direct(1, 1., at=2),
                       packet(2, 0x0430, struct.pack('>II6x', T, S))):
            p = self.report(*bridge(before=before))
            self.assertFalse(any(r['arm'] == 'cross' for r in p['rows']))
            self.assertEqual(sum(p['cross']['status'].values()), 1)

    def test_debit_kept_after_a_later_cut_but_no_joint(self):
        p = self.report(*bridge(after=direct(1, 1., at=3)))
        entry, = p['rows']
        self.assertIn('R', entry['direct_hits'])
        self.assertNotIn('header_hits', entry)
        self.assertNotIn('masked', entry)
        self.assertIsNone(entry['end'])
        t = p['cross']['partial']
        self.assertEqual((t['n'], t['paired']), (1, 0))
        self.assertEqual(sum(t['joint'].values()), 0)
        self.assertEqual(sum(t['triple'].values()), 0)

    def test_changed_capacity_is_not_joined(self):
        p = self.report(*bridge(join=middle(capacity=21.)))
        self.assertEqual(p['cross']['status'], {'capacity': 1})
        self.assertEqual(p['rows'], [])
        p = self.report(*bridge(stop=middle(capacity=21., at=4) + finish()))
        self.assertEqual(p['cross']['partial']['n'], 1)
        self.assertEqual(p['cross']['partial']['paired'], 0)

    def test_first_and_later_openings_do_not_share_a_denominator(self):
        a = header(pool=0, observed=1.) + direct(5, 3.) + direct(5, -3.)
        a += direct(5, 2.) + row(-.14, at=1) + direct(5, -1.93)
        p = self.report(a, header(4, pool=0, observed=q(.93)) + finish(.14))
        self.assertEqual(p['first']['untouched']['n'], 1)
        self.assertEqual(p['first']['partial']['n'], 0)
        self.assertEqual(p['later']['partial']['n'], 1)
        self.assertEqual(len(p['rows']), 2)
        self.assertLess(p['rows'][0]['debit'], p['rows'][1]['grant'])

    def test_no_crossing_over_a_second_boundary_or_between_actors(self):
        first = bridge()[0]
        d = packet(2, 0x041d, struct.pack('>IfBB4x', S, -1.93, 5, 0))
        p = self.report(first, middle() + d, header(4, pool=0) + direct(5, -1.93, at=4) + finish())
        self.assertEqual(p['rows'], [])
        self.assertEqual(p['cross']['status'], {'no_direct': 1})

    def test_no_partial_release_from_globally_held_recording(self):
        for data in [bridge(stop=header(4, skin=99) + finish()), bridge(stop=header(4)),
                     bridge(before=direct(5, float('nan'), at=3)),
                     bridge(stop=header(4) + row(ch=5, at=4) + finish())]:
            result = path_report(self.view(*data), paired=True, details=True)
            self.assertEqual(result['status'], 'withheld')
            self.assertNotIn('pairs', result)
            self.assertNotIn('windows', result)

    def test_prefix_candidates_do_not_depend_on_either_scored_value(self):
        a, b, c = bridge()
        first = self.report(a, b, c)
        found, = first['prefix_differences']
        self.assertEqual(found['arm'], 'cross')
        self.assertEqual(found['direction'], 'higher')
        self.assertEqual(found['seed'], first['rows'][0]['seed'])
        self.assertEqual(set(found), {'seed', 'grant', 'debit', 'direction', 'arm'})
        bad = middle(.25) + direct(5, -.5, at=3) + row(-.125, at=3)
        later = self.report(a, bad, header(4, pool=0, observed=.1) + finish())
        self.assertEqual(later['prefix_differences'], [found])
        self.assertEqual(later['rows'][0]['joint'], [])
        self.assertEqual(self.cli('--paired')['pairs']['prefix_differences'], [found])

    def test_censored_reasons_and_timing_are_separate(self):
        a = self.report(*bridge(after=direct(1, 1., at=3)))
        b = self.report(*bridge(stop=middle(capacity=21., at=4) + finish()))
        c = self.report(*bridge())
        for p, reason in [(a, 'cut'), (b, 'capacity'), (c, 'sample')]:
            v, = p['rows']
            self.assertEqual(v['end_status'], reason)
            self.assertEqual(p['cross']['partial']['ends'], {reason: 1})
            self.assertEqual(v['at']['record_time'], 3.)
            self.assertEqual(v['at']['projected_time'], 3.)
            self.assertLessEqual(0, v['at']['tie'])
            self.assertEqual(v['at']['section'], 1)
