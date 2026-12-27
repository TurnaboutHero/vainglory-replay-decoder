"""Exercise public spawn-link entry points and recording boundaries with invented rows."""
import contextlib
import io
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from tests.test_impact_totals import S, header
from tests.test_native_inventory import packet
from tests.test_spawn_links import START, UNIT, destroy, move, signal, spawn
from vg.core.vgr_records import iter_records
from vg.decoder_v2.record_inspection import Inspection
from vg.decoder_v2.spawn_links import main, spawn_report


class LocationChecks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name, 'do-not-print.0.vgr')
        self.part = self.path.with_name('do-not-print.1.vgr')

    def run_cli(self, *args, fail=False):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            result = main([str(self.path), *args])
        self.assertNotIn('do-not-print', out.getvalue() + err.getvalue())
        if fail:
            self.assertEqual(result, 2)
            self.assertFalse(out.getvalue())
            self.assertTrue(err.getvalue())
            return
        self.assertEqual(result, 0)
        self.assertFalse(err.getvalue())
        return json.loads(out.getvalue())

    def test_recorded_and_projected_position_roundtrip_and_packing(self):
        first = header() + spawn() + signal() + move()
        second = header(4) + spawn(4, width=122) + signal(4, op=0x043f, width=34)
        self.path.write_bytes(first)
        self.part.write_bytes(second)
        view = Inspection(self.path)
        original = view.summary()
        expected = self.run_cli('--record', str(START))
        self.assertEqual(expected, spawn_report(view, record=START))
        self.assertEqual(original, view.summary())
        d = expected['detail']
        for point in (d['at'], d['peer_at'], d['tag']['first_use'], d['next']['at']):
            n = view.book.locate(point['section'], point['offset'])
            self.assertEqual(n, point['seq'])
            self.assertEqual(view.book.position(n).projected_time, point['projected_time'])
        self.part.unlink()
        self.path.write_bytes(first + second)
        self.assertEqual(expected, self.run_cli('--record', str(START), '--packed'))

    def test_retired_and_later_rebound_motion_return_only_preceding_rows(self):
        self.path.write_bytes(header() + move(1) + spawn() + move(1) + destroy(2) + move(2)
                              + spawn(3, unit=98) + move(4))
        first = self.run_cli()
        for n, status, index in [(0, 'missing', None), (2, 'first', 1),
                                 (4, 'retired', None), (6, 'reassigned', 5)]:
            with self.subTest(n=n):
                result = self.run_cli('--event', str(START + n))
                self.assertEqual(result['counts'], first['counts'])
                event = result['event']
                self.assertEqual(event['at']['seq'], START + n)
                ref, = event['references']
                self.assertEqual(ref['status'], status)
                if index is not None:
                    self.assertEqual(ref['spawn']['seq'], START + index)
                    self.assertEqual(ref['prior_peer'], 'P1')
                else:
                    self.assertIsNone(ref['spawn'])
                    self.assertIsNone(ref['prior_peer'])

    def test_event_does_not_resurrect_a_retired_subject_or_peer(self):
        self.path.write_bytes(header() + spawn(unit=41, tag=62) + spawn(2, 41) + destroy(2, 41)
                              + signal(3, 41) + destroy(3) + signal(4, S))
        x = self.run_cli('--event', str(START + 3))['event']['references']
        self.assertEqual([d['status'] for d in x], ['bound', 'closed'])
        self.assertIsNone(x[0]['prior_peer'])
        end, = self.run_cli('--event', str(START + 4))['event']['references']
        self.assertEqual(end['spawn']['seq'], START + 1)
        lst = self.run_cli('--event', str(START + 5))['event']['references']
        self.assertEqual([d['status'] for d in lst], ['closed', 'bound'])
        self.assertEqual(lst[1]['actor'], 'P1')

    def test_projectile_roles_preserve_duplicates_and_ignore_the_pair_key(self):
        for opcode, length, offset in [(0x040d, 22, 14), (0x040e, 30, 26), (0x040f, 46, 42)]:
            data = bytearray(length)
            struct.pack_into('>II', data, 0, UNIT, UNIT)
            data[offset:offset+2] = bytes([61, 61])
            if length == 22:
                data[offset+2] = 255
            self.path.write_bytes(header() + spawn() + packet(1, opcode, data))
            v = self.run_cli('--event', str(START + 1))
            refs = v['event']['references']
            self.assertEqual(len(refs), 3 if length == 22 else 2)
            self.assertEqual([r['offset'] for r in refs[:2]], [offset, offset+1])
            self.assertEqual([r['spawn']['seq'] for r in refs[:2]], [START, START])
            self.assertEqual(v['counts'][f'tag.first.{opcode:04x}'], 1)
            if length == 22:
                self.assertEqual(refs[-1]['status'], 'sentinel')

    def test_compact_collision_is_quarantined_even_after_one_destroy(self):
        self.path.write_bytes(header() + spawn() + spawn(unit=22) + destroy(2) + move(3))
        ref, = self.run_cli('--event', str(START + 3))['event']['references']
        self.assertEqual(ref['status'], 'ambiguous')
        self.assertIsNone(ref['actor'])

    def test_tied_handoff_and_sentinel_tag(self):
        self.path.write_bytes(header() + spawn() + destroy(2) + spawn(2, unit=22) + move(3))
        self.assertEqual(self.run_cli('--event', str(START + 3))['event']['references'][0]['status'],
                         'ambiguous')
        self.path.write_bytes(header() + spawn(tag=255) + move(2, 255))
        self.assertEqual(self.run_cli('--event', str(START + 1))['event']['references'][0]['status'],
                         'sentinel')

    def test_tag_does_not_cross_sections_or_infer_a_unit_from_the_future(self):
        self.path.write_bytes(header() + spawn() + move())
        self.part.write_bytes(header(3) + move(3) + spawn(3, width=122))
        v = self.run_cli('--event', str(START + 2 + len(list(iter_records(header(3))))))
        self.assertEqual(v['event']['references'][0]['status'], 'missing')

    def test_negative_and_invalid_selection_and_on_disk_mutation(self):
        self.path.write_bytes(header() + spawn() + move())
        for flag, value in [('--record', '-1'), ('--event', '1000000'), ('--event', str(START)),
                            ('--record', str(START+1))]:
            self.run_cli(flag, value, fail=True)
        with self.assertRaises(ValueError):
            spawn_report(Inspection(self.path), record=START, event=START+1)
        with patch.object(Inspection, 'recheck', side_effect=OSError('sensitive input')):
            self.run_cli(fail=True)

    def test_conflicting_hero_identity_does_not_leak_previous_section_output(self):
        self.path.write_bytes(header() + spawn() + signal())
        self.part.write_bytes(header(4, skin=99))
        v = self.run_cli()
        self.assertEqual(v['status'], 'withheld')
        self.assertFalse(v['counts'])
        self.assertFalse(v['examples'])

    def test_same_header_collision_differs_from_a_later_repeat(self):
        self.path.write_bytes(header() + spawn() + signal())
        for when, outcome in [(3, 'cut'), (4, 'equal')]:
            self.part.write_bytes(header(3) + spawn(3, width=122) + spawn(when))
            v = self.run_cli('--record', str(START))
            self.assertEqual(v['detail']['next']['status'], outcome)

    def test_first_section_allows_late_long_hero_only_from_its_own_row(self):
        # First-section construction can follow other rows at a later stamp.
        # Roster membership alone does not backfill an earlier spawn.
        raw = header()
        tail = list(iter_records(raw))[-1]
        self.assertEqual(tail.opcode, 0x03f3)
        actor = struct.unpack_from('>I', tail.payload, 8)[0]
        self.path.write_bytes(raw[:tail.offset] + spawn(1, actor) + packet(2, 0x03f3, bytes(tail.payload))
                              + spawn(2, actor, unit=21, tag=62) + signal(3, actor, unit=21))
        r = self.run_cli('--record', str(START-1))
        self.assertEqual(r['status'], 'observed')
        self.assertEqual(r['detail']['binding'], 'missing')
        self.assertEqual(r['counts']['long.binding.roster'], 1)
        self.assertEqual(r['counts']['long.signal.equal'], 1)
        self.assertEqual(r['counts']['long.signal.withheld'], 1)

    def test_short_checkpoint_cannot_be_used_as_first_construction(self):
        raw = header()
        tail = list(iter_records(raw))[-1]
        self.path.write_bytes(raw[:tail.offset] + packet(0, 0x03f3, bytes(tail.payload[:746])) + spawn())
        self.assertEqual(self.run_cli()['status'], 'withheld')

    def test_signal_status_and_later_are_distinct_for_every_width(self):
        for op, width in ((0x043e, 22), (0x043f, 38)):
            data = header() + spawn() + signal(1, 0xffffffff, op=op, width=width)
            self.path.write_bytes(data + signal(1) + signal(2))
            c = self.run_cli()['counts']
            self.assertEqual(c['long.signal.tied.different'], 1)
            self.assertEqual(c['long.later.equal'], 1)
            self.assertEqual(c['long.signal.different'], c['long.nonreserved'])

    def test_no_self_repair_after_unrelated_tag_release(self):
        self.path.write_bytes(header() + spawn() + destroy(2) + spawn(3, tag=62) + move(4, 62))
        y = self.run_cli('--event', str(START+3))
        self.assertEqual(y['event']['references'][0]['status'], 'ambiguous')

    def test_unknown_clock_is_not_an_estimated_time(self):
        first = header() + spawn() + signal()
        second = header(4)
        # Keep ordered record stamps, invalidate only the game-time mapping.
        anchor = next(r for r in iter_records(second) if r.opcode == 0x046f)
        altered = bytearray(second)
        struct.pack_into('>f', altered, anchor.offset + 10 + 64, 20.0)
        self.path.write_bytes(first)
        self.part.write_bytes(altered)
        y = self.run_cli('--record', str(START))
        self.assertEqual(y['status'], 'observed')
        self.assertFalse(y['mapped'])
        self.assertIsNone(y['detail']['at']['projected_time'])
        self.assertEqual(y['detail']['at']['record_time'], 1.0)
