"""V5 is opt-in and retains private state and stable ordinals when filtering."""
import gzip
import json
import math
from pathlib import Path
import tempfile
import unittest

from tests import test_combat_cli
from tests.test_combat_evidence import action, close, player, signed
from tests.test_native_roster import anchor, roster
from tests.test_packed_sections import block
from tests.test_status_windows import edit, mark, owners
from vg.analysis.record_fields import layout, project, wire_fields
from vg.core.vgr_records import iter_records
from vg.decoder_v2.record_inspection import Inspection


def status_sample():
    return (anchor() + roster(7, b'HIDDEN_LABEL') + player() + owners() +
            mark(0, timer=6) + mark(0, 71, kind=31) + edit(.5, 0x443, 5, key=71) +
            signed() + mark(1.5, 52, width=22, timer=8) + mark(1.5, 53, width=38, kind=35) +
            edit(1.75, 0x446, key=53) + signed(2, source=9) + action(2, source=9) + close(2.5),
            anchor(4, 104) + player(4, width=746) + owners(4) + mark(4, timer=5.5) +
            mark(4, 71, kind=31, count=4, timer=6) + close(4.5))


class StatusCli(unittest.TestCase):
    call = test_combat_cli.CombatCli.call

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name, 'synthetic.0.vgr')
        self.part = self.path.with_name('synthetic.1.vgr')
        first, second = status_sample()
        self.path.write_bytes(first)
        self.part.write_bytes(second)

    def test_old_profiles_are_unchanged_and_status_filters_require_opt_in(self):
        for flags in ((), ('--field-evidence',), ('--progression-evidence',), ('--combat-evidence',)):
            self.assertNotIn('status_evidence', self.call(*flags))
            self.call(*flags, '--group', 'status-anchor', fail=True)
        old = Inspection(self.path, combat=True)
        current = Inspection(self.path, status=True)
        self.assertEqual(old.combat.rows, current.combat.rows)
        self.assertEqual(old.combat.summary(), current.combat.summary())
        self.assertEqual(current.summary()['schema_version'], 'decoder_v2.record_inspection.v5')
        self.assertEqual(old.summary()['schema_version'], 'decoder_v2.record_inspection.v4')
        with self.assertRaises(ValueError):
            list(old.select(group='source-review'))
        for i in old.select():
            a, b = old.row(i, snapshot=True), current.row(i, snapshot=True)
            for name in ('seq', 'tick', 'tie', 'timestamp_bits', 'offset', 'before', 'after',
                         'combat', 'combat_after', 'combat_before', 'link', 'advancement'):
                self.assertEqual(a.get(name), b.get(name))
        self.assertLess(old.summary()['coverage']['typed_payload_bytes'],
                        current.summary()['coverage']['typed_payload_bytes'])

    def test_exact_ordinal_index_reference_and_closing_row(self):
        def rows(*args):
            return self.call('--status-evidence', *args)['rows']

        for key, expected in [('status-anchor', [5, 6, 9, 10, 19, 20]), ('status-edit', [7]),
                              ('status-marker', [11]), ('status-check', [21]), ('status-renewal', [21]),
                              ('status-quantity', [21]), ('status-mismatch', [21]), ('source-input', [12]),
                              ('delayed-source', [13]), ('source-singleton', [13]), ('source-review', [13]),
                              ('hp-step', [8, 12])]:
            with self.subTest(group=key):
                self.assertEqual([r['seq'] for r in rows('--group', key)], expected)
        opening, = rows('--record', 5)
        key = next(f['value'] for f in opening['fields'] if f['name'] == 'status_key')
        self.assertTrue(key.startswith('B'))
        self.assertEqual([r['seq'] for r in rows('--ref', key)], [5, 19])
        end, = rows('--group', 'status-check', '--section', 1)
        check = end['status_evidence']['window'][0]
        self.assertEqual((check['opening'], check['repeat'], check['timer']['from']), (5, 19, 9))
        self.assertTrue(check['timer']['close'])
        death, = rows('--group', 'source-review')
        self.assertEqual(death['tie'], 1)
        self.assertEqual(death['status_evidence']['source']['first'], 12)
        self.assertEqual(death['combat']['source_check']['crossing'], 8)

    def test_packed_offsets_and_split_ordinals_observe_the_same_window(self):
        first = block() + owners() + mark(0) + edit(1, 0x443, 7)
        second = block(4) + owners(4) + mark(4, count=7) + close(4.5)
        packed = self.path.with_name('packed.0.vgr')
        packed.write_bytes(first + second)
        self.path.write_bytes(first)
        self.part.write_bytes(second)
        raw = Inspection(packed, packed=True, status=True)
        split = Inspection(self.path, status=True)
        self.assertEqual(raw.status.summary(), split.status.summary())
        self.assertEqual(raw.status.rows, split.status.rows)
        seq, = raw.select(group='status-quantity')
        check, = raw.row(seq)['status_evidence']['window']
        self.assertTrue(check['quantity']['equal'])
        here = raw.row(seq)['file_offset']
        self.assertEqual(here, len(first) + split.row(seq)['offset'])
        self.assertEqual(raw.locate_file(here), seq)
        packed.write_bytes((first + second)[:-1])
        with self.assertRaises(ValueError):
            Inspection(packed, packed=True, status=True)

    def test_marker_contradictions_and_absent_keys_are_discoverable(self):
        self.path.write_bytes(anchor() + owners() + mark(0) + mark(0, 52, kind=99) + edit(1, 0x445))
        self.part.write_bytes(anchor(4, 104) + owners(4) + mark(4) + close(4.5))
        x = Inspection(self.path, status=True)
        self.assertEqual(list(x.select(group='status-presence-miss')), [10])
        self.assertEqual(list(x.select(group='status-marker-repeat')), [10])
        self.assertFalse(list(x.select(group='status-mismatch')))

    def test_stream_omits_private_and_invalid_clock_suppresses_links(self):
        dest = self.path.with_name('public.jsonl.gz')
        self.call('--status-evidence', '--format', 'jsonl', '--group', 'status-check', '-o', dest)
        with gzip.open(dest, 'rt', encoding='utf-8') as f:
            body = f.read()
        self.assertFalse(any(s in body for s in ('wire_hex', 'HIDDEN_LABEL', self.path.name)))
        self.assertIn('"window"', body)
        for second in [anchor(4, 10) + owners(4), status_sample()[1] + b'x']:
            self.part.write_bytes(second)
            model = Inspection(self.path, status=True)
            self.assertEqual(model.summary()['status_evidence']['unavailable'], 'invalid_record_order')
            self.assertEqual(list(model.select(group='status-anchor')), [])
            self.assertTrue(model.row(5)['fields'])

    def test_exact_layout_half_bits_and_opaque_tails(self):
        for raw, offset in [(mark(0, width=22), 16), (mark(0, width=38), 18), (mark(0), 18),
                            (edit(1, 0x441, math.nan), 12), (edit(1, 0x443, 7), 12),
                            (edit(1, 0x445), 12), (edit(1, 0x446), 12), (edit(1, 0x447, 1), 12)]:
            rec = next(iter_records(raw))
            form = rec.opcode, len(rec.payload)
            desc = layout(*form, status=True)
            self.assertEqual(desc['unparsed'], [[offset, form[1]]])
            self.assertEqual(desc['projection'], 'wire_candidate')
            values = project(rec, wire_fields(form, status=True), lambda *args: 'local', status=True)
            json.dumps(values, allow_nan=False)
            if form[0] == 0x441:
                self.assertIsNone(values[-1])
            if form[0] in (0x43e, 0x43f):
                self.assertEqual(values[2], 0x4900)
                self.assertEqual(values[4], 23)
        for form in ((0x43e, 16), (0x43e, 38), (0x43f, 22), (0x443, 13), (0x446, 15)):
            self.assertEqual(wire_fields(form, status=True), ())
