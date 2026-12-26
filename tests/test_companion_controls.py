"""Public reader exercised on invented fragments. No client or real player data."""
import contextlib
import io
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from tests.test_impact_totals import S, T, header, marker, request, row, snapshot
from tests.test_native_inventory import packet
from vg.decoder_v2.companion_controls import companion_report, main
from vg.decoder_v2.record_inspection import Inspection


def direct(lane, value, *, at=1., mode=0):
    return packet(at, 0x041d, struct.pack('>IfBB4x', T, value, lane, mode))


def finish(amount=2.):
    return marker(5) + snapshot((amount, amount, 0., 0.), at=6) + request(6)


def fragments():
    return (header(pool=0) + direct(4, 5.) + row(-2, at=2) + row(1, at=2) + direct(4, -3., at=3),
            header(4, pool=0, observed=20) + finish())


class CompanionCommandTests(unittest.TestCase):
    def path(self, *frames):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        for i, data in enumerate(frames):
            (root / f'local-example.{i}.vgr').write_bytes(data)
        return root / 'local-example.0.vgr'

    def read(self, *frames):
        view = Inspection(self.path(*frames))
        result = companion_report(view, details=True)
        view.recheck()
        return result

    def test_source_and_destination_are_independent(self):
        r = self.read(*fragments())
        self.assertEqual(r['status'], 'compared')
        src, = r['sources']
        self.assertTrue(src['original_exact'])
        self.assertFalse(src['omit_flat']['exact'])
        self.assertFalse(src['net_pair']['exact'])
        self.assertEqual(src['net_pair']['changed'], 1)
        self.assertEqual(r['inputs'], {'paired': 1})
        link, = r['pairs']
        self.assertEqual((link['source'], link['receiver']), ('P1', 'P4'))
        self.assertLess(link['negative'], link['positive'])
        self.assertEqual(r['groups']['exposed']['sample'], 1)
        entry, = [x for x in r['windows'] if x['group'] == 'exposed']
        self.assertEqual(entry['openings'][0]['ordered'], 3.)
        self.assertIn('residual4', entry['exact'])
        self.assertEqual(r['direct']['4']['partial']['both'], 1)
        self.assertTrue(all(r[k] is None for k in
                            ('applied_damage', 'applied_healing', 'shield_absorption', 'kill_credit')))

    def test_no_silent_change_to_source_when_a_response_fits_better(self):
        r = self.read(fragments()[0], header(4, pool=0) + finish(1.))
        self.assertEqual(r['source_status'], 'mismatch')
        src, = r['sources']
        self.assertFalse(src['original_exact'])
        self.assertTrue(src['net_pair']['exact'])

    def test_multiple_and_out_of_order_writes_cannot_supply_a_pair(self):
        for stream in (row(-2, at=2) + row(1, at=2) + direct(0, 1, at=2),
                       row(1, at=2) + row(-2, at=2),
                       row(-2, at=2) + row(1, at=2, src=2)):
            z = self.read(header() + stream, header(4) + finish())
            self.assertEqual(z['inputs'], {'ambiguous': 1})
            self.assertEqual(z['pairs'], [])
            self.assertEqual(z['sources'][0]['net_pair']['changed'], 0)

    def test_absence_and_other_receivers_in_a_group(self):
        first = header() + row(-2, at=2) + row(1, dst=6, at=2) + row(1, at=3)
        self.assertEqual(self.read(first, header(4) + finish())['inputs'], {'alone': 1})
        next_one = header() + row(-2, at=2) + row(1, dst=6, at=2) + row(1, at=2)
        self.assertEqual(self.read(next_one, header(4) + finish())['inputs'], {'paired': 1})

    def test_negative_in_final_group_still_included_in_source(self):
        first = header() + marker() + row(-2) + snapshot((2, 2, 0, 0)) + request() + row(1)
        z = self.read(first)
        self.assertEqual(z['source_status'], 'exact')
        self.assertEqual(z['inputs'], {'censored': 1})
        self.assertEqual(z['groups']['exposed']['missing'], 1)
        self.assertEqual(z['status'], 'no_comparison')

    def test_lifetime_and_capacity_cuts_keep_opponent_operands(self):
        for op in (direct(1, 5., at=2), direct(4, 2., at=2, mode=2),
                   packet(2, 0x0430, struct.pack('>II6x', T, S)),
                   packet(2, 0x041c, struct.pack('>I18x', T))):
            first = header() + row(-2, at=2) + op + row(-2, at=3)
            z = self.read(first, header(4) + finish(4.))
            self.assertEqual(z['inputs'], {'censored': 1, 'unmodeled': 1})
            self.assertEqual(z['groups']['exposed']['cut'], 1)
            self.assertTrue(z['sources'][0]['original_exact'])
            self.assertFalse(z['groups']['exposed']['sample'])

    def test_real_next_header_can_support_either_model_or_neither(self):
        for end, tag in [(2**-22, 'residual_only'), (0., 'rival_only'), (2., 'neither')]:
            first = header(pool=2 + 2**-22) + row(-2, at=1) + row(-16, at=2)
            later = header(4, pool=end, observed=4.) + finish(18.)
            z = self.read(first, later)
            self.assertEqual(z['groups']['exposed']['contrasts']['legacy'][tag], 1)
            self.assertEqual(z['groups']['exposed']['contrasts']['legacy']['different'], 1)

    def test_malformed_seed_is_held_and_cannot_be_defaulted_to_zero(self):
        z = self.read(header(pool=-3.) + row(-2, at=1), header(4) + finish())
        self.assertEqual(z['unseeded'], 1)
        self.assertEqual(z['inputs'], {'unmodeled': 1})
        self.assertEqual(z['status'], 'no_comparison')
        self.assertEqual(z['groups']['control']['sample'], 0)

    def test_validation_errors_never_leak_partial_comparisons(self):
        for frames in ((header() + row(-2, at=1), header(4, skin=99) + finish()),
                       (header() + row(-2, at=1), header(4) + marker(5) + request(6)),
                       (header() + row(-2, ch=4, at=1), header(4) + finish()),
                       (header() + row(-2, at=1) + direct(4, float('nan'), at=2), header(4) + finish())):
            z = self.read(*frames)
            self.assertEqual(z['status'], 'withheld')
            self.assertTrue(z['reasons'])
            self.assertNotIn('sources', z)
            self.assertNotIn('groups', z)

    def test_writer_before_current_header_is_not_reassigned_to_a_previous_section(self):
        # A real cut already closed the previous receiver. A writer before a
        # fresh header must still be rejected rather than silently disappearing.
        prior = header() + row(-2, at=1) + direct(1, 0., at=2)
        z = self.read(prior, direct(4, 5., at=4) + header(4) + finish())
        self.assertEqual(z['status'], 'withheld')
        self.assertEqual(z['reasons'], ['write_before_header'])

    def test_missing_section_and_unsupported_variant_do_not_yield_a_partial_fit(self):
        a, b = fragments()
        p = self.path(a, b)
        p.with_name('local-example.1.vgr').rename(p.with_name('local-example.2.vgr'))
        z = companion_report(Inspection(p))
        self.assertEqual(z['status'], 'withheld')
        z = self.read(a + packet(3, 0x041d, bytes(13)), b)
        self.assertEqual(z['reasons'], ['unsupported_width'])

    def test_two_equal_opponents_at_same_stamp_are_never_deduplicated(self):
        a = header() + row(-2, at=1) + row(-2, at=1) + row(1, at=1)
        r = self.read(a, header(4) + finish(4.))
        self.assertEqual(r['inputs'], {'ambiguous': 2})
        src, = r['sources']
        self.assertTrue(src['original_exact'])
        self.assertTrue(src['net_pair']['exact'])
        self.assertEqual(src['omit_flat']['changed'], 2)
        self.assertEqual(r['groups']['exposed']['separated'], 2)

    def test_interleaved_pairs_have_separate_receivers_and_channels(self):
        a = (header() + row(-2, at=2) + row(-3, 2, at=2, dst=6) +
             row(1, at=2, dst=6) + row(3, at=2))
        b = header(4) + marker(5) + snapshot((5, 2, 0, 3), at=6) + request(6)
        z = self.read(a, b)
        self.assertEqual(z['inputs'], {'paired': 2})
        self.assertEqual(z['sources'][0]['net_pair']['changed'], 2)
        self.assertEqual(z['source_status'], 'exact')
        self.assertEqual([p['receiver'] for p in z['pairs']], ['P4', 'P6'])

    def test_earlier_valid_pair_still_has_an_unknown_next_header(self):
        z = self.read(fragments()[0], header(4, pool=-1.) + finish())
        self.assertEqual(z['inputs'], {'paired': 1})
        self.assertEqual(z['groups']['exposed']['missing'], 1)
        self.assertEqual(z['direct']['4']['partial']['both'], 1)
        self.assertEqual(z['status'], 'no_comparison')

    def test_changing_the_future_does_not_change_the_forecast_or_source_inputs(self):
        start, end = fragments()
        one = self.read(start, end)
        other = self.read(start, header(4, observed=6, pool=8) + finish(3.))
        self.assertEqual(one['inputs'], other['inputs'])
        self.assertEqual(one['pairs'], other['pairs'])
        for a, b in zip(one['windows'], other['windows'], strict=True):
            self.assertEqual(a['openings'], b['openings'])
            self.assertEqual(a.get('predictions'), b.get('predictions'))
            self.assertEqual(a['group'], b['group'])

    def test_packed_versus_numbered(self):
        source = self.path(b''.join(fragments()))
        code, text, error = self.run_cli(source, '--packed', '--details')
        self.assertEqual((code, error), (0, ''))
        self.assertEqual(json.loads(text), json.loads(json.dumps(self.read(*fragments()))))

    def test_no_transfer_between_equal_timestamps_in_separate_sections(self):
        first = header() + row(-2, at=4)
        later = header(4, pool=2) + row(1, at=4) + finish()
        z = self.read(first, later)
        self.assertEqual(z['inputs'], {'alone': 1})
        self.assertFalse(z['pairs'])
        self.assertTrue(z['sources'][0]['net_pair']['exact'])

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main([str(a) for a in args])
        return code, out.getvalue(), err.getvalue()

    def test_cli_is_read_only_and_compact_by_default(self):
        p = self.path(*fragments())
        code, text, error = self.run_cli(p)
        self.assertEqual((code, error), (0, ''))
        summary = json.loads(text)
        self.assertNotIn('windows', summary)
        self.assertNotIn('pairs', summary)
        code, text, error = self.run_cli(p, '--details')
        self.assertEqual((code, error), (0, ''))
        full = json.loads(text)
        self.assertTrue(full.pop('windows'))
        self.assertTrue(full.pop('pairs'))
        self.assertEqual(summary, full)
        self.assertNotIn('local-example', text)
        self.assertNotIn('certainly-not-for-export', text)
        self.assertNotIn(str(p.parent), text)
        self.assertEqual(p.read_bytes(), fragments()[0])

    def test_change_after_open_or_invalid_path_has_no_stdout(self):
        p = self.path(*fragments())
        with patch.object(Inspection, 'recheck', side_effect=ValueError('private error')):
            for path in (p, p.parent / 'private-name'):
                code, text, error = self.run_cli(path)
                self.assertEqual((code, text), (2, ''))
                self.assertNotIn('private', error)
