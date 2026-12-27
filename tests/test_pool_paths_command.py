"""Use the same synthetic wire layouts and accounting gates as the source audit."""
import contextlib
import io
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from tests.test_companion_controls import direct, finish
from tests.test_impact_totals import S, T, header, row
from tests.test_native_inventory import packet
from vg.core.native_gold import _float32 as q
from vg.decoder_v2.companion_controls import companion_report
from vg.decoder_v2.pool_paths import main, path_report
from vg.decoder_v2.record_inspection import Inspection


def example(after=.8050001263618469, amount=None, cut=b''):
    first = (header(pool=0, observed=1.) + direct(5, 2.) + row(-.14, at=1)
             + direct(5, -1.9299999475479126) + row(-.125, at=1) + cut)
    return first, header(4, pool=0, observed=after) + finish(q(q(.14) + .125) if amount is None else amount)


class PathCommandTests(unittest.TestCase):
    def view(self, *parts):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.start = Path(folder.name, 'private-source.0.vgr')
        for i, frame in enumerate(parts):
            self.start.with_name(f'private-source.{i}.vgr').write_bytes(frame)
        return Inspection(self.start)

    def run_cli(self, *extra):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = main([str(self.start), *extra])
        for private in ('private-source', 'certainly-not-for-export', str(self.start.parent)):
            self.assertNotIn(private, out.getvalue() + err.getvalue())
        return status, out.getvalue(), err.getvalue()

    def test_command_preserves_all_denominators_on_disagreement(self):
        view = self.view(*example())
        old = companion_report(view, details=True)
        z = path_report(view, details=True)
        self.assertEqual(old, companion_report(view, details=True))
        self.assertEqual(z['status'], 'compared')
        self.assertEqual(z['source'], dict(status='exact', active=1, exact=1, inputs=2))
        group = z['groups']['control']  # sub-unit difference, frozen exposure threshold
        self.assertEqual(z['groups']['exposed']['sample'], 0)
        self.assertEqual((group['sample'], group['charged5'], group['over_primary']), (1, 1, 1))
        self.assertEqual(group['exact']['staged'], 1)
        self.assertEqual(group['exact']['residual4'], 0)
        self.assertEqual(group['outcomes']['alternative_only'], 1)
        self.assertEqual(z['groups']['other']['sample'], 5)
        d = z['withdrawals']['partial']
        self.assertEqual(d['outcomes']['reference_only'], 1)
        self.assertEqual(d['joint'], dict(n=1, reference_reference=0, reference_staged=0,
                                          staged_reference=1, staged_staged=0))
        self.assertEqual(d['head_equal'], 0)
        self.assertEqual(len(z['windows']), len(old['windows']))
        for v, w in zip(z['windows'], old['windows'], strict=True):
            for key in ('seed', 'until', 'group', 'receiver', 'gate'):
                self.assertEqual(v[key], w[key])
            if w['gate'] == 'sample':
                self.assertEqual(v['predictions']['residual4'], w['predictions']['residual4'])
        self.assertTrue(all(z[name] is None for name in
                            ('selected_path', 'applied_damage', 'applied_healing', 'shield_absorption', 'kill_credit')))

    def test_seed_trace_exact_order_ties_separate_times_and_compact_review(self):
        self.view(*example())
        code, out, err = self.run_cli()
        self.assertEqual((code, err), (0, ''))
        z = json.loads(out)
        self.assertNotIn('windows', z)
        seed, = z['review_seeds']
        code, out, err = self.run_cli('--seed', str(seed))
        self.assertEqual((code, err), (0, ''))
        detail = json.loads(out)
        x = detail.pop('selected_window')
        self.assertEqual(detail, z)
        self.assertEqual(x['receiver'], 'P4')
        self.assertEqual(x['start']['seq'], seed)
        self.assertEqual(x['end']['record_time'], 4.)
        self.assertEqual(x['start']['projected_time'], 0.)
        self.assertEqual([i['tie'] for i in x['trace']], [0, 1, 2, 3])
        self.assertEqual([i['lane'] for i in x['trace']], [5, None, 5, None])
        self.assertEqual(x['first']['seq'], x['trace'][1]['seq'])
        self.assertEqual(x['trace'][2]['predictions']['staged'][2], 2**-23)
        self.assertEqual(x['outcome'], 'alternative_only')
        self.assertEqual(x['direct']['outcome'], 'reference_only')
        code, out, err = self.run_cli('--details')
        self.assertEqual((code, err), (0, ''))
        self.assertFalse(any('trace' in w for w in json.loads(out)['windows']))

    def test_right_cut_keeps_completed_withdrawal_but_no_joint_result(self):
        dead = packet(2, 0x0430, struct.pack('>II6x', T, S))
        z = path_report(self.view(*example(cut=dead)), details=True)
        self.assertEqual(z['status'], 'no_comparison')
        self.assertEqual(z['groups']['control']['cut'], 1)
        self.assertEqual(z['withdrawals']['partial']['joint']['n'], 0)
        self.assertEqual(z['withdrawals']['partial']['outcomes']['reference_only'], 1)
        e, = [w for w in z['windows'] if w['gate'] == 'cut']
        self.assertNotIn('observed', e)
        self.assertIn(e['seed'], z['review_seeds'])

    def test_same_low_bits_other_receiver_and_non_opponents_do_not_join(self):
        a = header(pool=0, observed=1) + direct(5, 2) + row(-.14, at=1, dst=S, src=T)
        a += direct(5, -2) + row(-.14, at=1, src=6)
        z = path_report(self.view(a, header(4, pool=0, observed=q(1-q(.14))) + finish(.14)), details=True)
        self.assertEqual(z['withdrawals']['untouched']['outcomes']['both'], 1)
        self.assertEqual(z['source']['inputs'], 1)
        target, = [w for w in z['windows'] if w['direct']]
        self.assertEqual((target['group'], target['charged5'], target['writes']), ('other', 0, 3))

    def test_at_least_one_unit_separation_is_exposed(self):
        a = header(pool=0) + direct(5, 2.) + row(-2., at=1) + direct(5, -1., at=2)
        z = path_report(self.view(a, header(4, pool=0, observed=19.) + finish()))
        self.assertEqual(z['groups']['exposed']['outcomes']['both'], 1)
        self.assertEqual(z['groups']['control']['sample'], 0)
        self.assertEqual(z['withdrawals']['partial']['joint']['staged_staged'], 1)
        self.assertEqual(z['review_seeds'], [])

    def test_wrong_words_disagree_with_both_without_switching_forecasts(self):
        z = path_report(self.view(*example(after=.75, amount=2.)))
        self.assertEqual(z['source']['status'], 'mismatch')
        self.assertEqual(z['groups']['control']['outcomes']['neither'], 1)
        self.assertIsNone(z['selected_path'])
        self.assertEqual(len(z['review_seeds']), 1)

    def test_no_direct_or_header_credit_across_unsupported_writes(self):
        first = header(pool=0) + direct(5, 2.) + row(-2, at=1) + direct(1, 2., at=2) + direct(5, -1., at=3)
        z = path_report(self.view(first, header(4) + finish()))
        self.assertEqual(z['openings']['cut'], 1)
        self.assertEqual(z['withdrawals']['partial']['n'], 0)
        self.assertEqual(z['groups']['exposed']['sample'], 0)

    def test_holds_hide_partial_scores_even_after_a_valid_interval(self):
        a, b = example()
        for parts in ((a, header(4, skin=88) + finish()), (a, header(4)),
                      (a, direct(5, 1., at=4) + b), (a, header(4) + row(-1., at=4, ch=4) + finish()),
                      (a, header(4) + direct(5, float('nan'), at=4) + finish()),
                      (a + packet(2, 0x041d, bytes(13)), b)):
            with self.subTest(size=len(parts[1])):
                z = path_report(self.view(*parts), details=True)
                self.assertEqual(z['status'], 'withheld')
                self.assertTrue(z['reasons'])
                for k in ('source', 'windows', 'selected_window', 'groups', 'withdrawals', 'review_seeds'):
                    self.assertNotIn(k, z)

    def test_invalid_seed_and_changed_snapshot_print_nothing_sensitive(self):
        view = self.view(*example())
        for seed in (-1, True, 2.0, 999999, 0):
            with self.assertRaises(ValueError):
                path_report(view, seed=seed)
        for flag in ('-1', '0', '999999'):
            code, out, err = self.run_cli('--seed', flag)
            self.assertEqual((code, out), (2, ''))
            self.assertIn('seed', err)
        with patch.object(Inspection, 'recheck', side_effect=ValueError(str(self.start))):
            self.assertEqual(self.run_cli()[:2], (2, ''))
