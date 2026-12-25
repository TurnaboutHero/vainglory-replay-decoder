"""An opt-in inspection profile, using only artificial inputs."""
import gzip
import json
import math
from pathlib import Path
import tempfile
import unittest

from tests import test_combat_cli
from tests.test_combat_evidence import player
from tests.test_native_roster import anchor, roster
from tests.test_packed_sections import block
from tests.test_status_transitions import with_pair
from tests.test_status_windows import end, mark, owners
from vg.analysis.record_fields import layout, project, wire_fields
from vg.core.vgr_records import iter_records
from vg.decoder_v2.record_inspection import Inspection


def transition_sample(reverse=False, *, packed=False):
    first = block() if packed else anchor() + roster(7, b'HIDDEN_LABEL') + player()
    second = block(4) if packed else anchor(4, 104) + player(4, width=746)
    first += (owners() + with_pair(mark(0, peer=8, timer=4), 1.25, -.25)
              + mark(0, 61, kind=32, timer=.5) + mark(0, 71, kind=33, timer=1)
              + mark(1, 52, peer=8, width=38, timer=4)
              + mark(1, 62, width=22, kind=32) + mark(1, 72, width=22, kind=33)
              + mark(2, 63, width=22, kind=32) + mark(3, 53, width=38, timer=4))
    second += (owners(4) + with_pair(mark(4, peer=8, timer=1 if reverse else 3), 1.25, -.25)
               + mark(4, 61 if reverse else 62, kind=32, timer=8) + mark(4, 71, kind=33, timer=7)
               + end(5))
    return first, second


class TransitionCli(unittest.TestCase):
    call = test_combat_cli.CombatCli.call

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name, 'synthetic.0.vgr')
        self.part = self.path.with_name('synthetic.1.vgr')
        self.install()

    def install(self, reverse=False):
        a, b = transition_sample(reverse)
        self.path.write_bytes(a)
        self.part.write_bytes(b)

    def test_v6_keeps_v5_sidecars_all_older_state_and_ordinals(self):
        a = Inspection(self.path, status=True)
        b = Inspection(self.path, transitions=True)
        self.assertEqual(a.status.summary(), b.status.summary())
        self.assertEqual(a.status.rows, b.status.rows)
        original = self.call('--status-evidence')
        extra = self.call('--transition-evidence')
        self.assertTrue(extra['schema_version'].endswith('.v6'))
        self.assertTrue(original['schema_version'].endswith('.v5'))
        self.assertNotIn('transition_evidence', original)
        for k in set(original) - {'variants', 'coverage', 'schema_version'}:
            self.assertEqual(original[k], extra[k], k)
        expected = sum(form in ((0x43f, 34), (0x43f, 38))
                       for form in map(b.book.forms.__getitem__, b.book.codes))
        self.assertEqual(extra['coverage']['typed_payload_bytes'],
                         original['coverage']['typed_payload_bytes'] + 8 * expected)
        self.assertEqual(original['coverage']['typed_records'], extra['coverage']['typed_records'])
        for n in a.select():
            before, after = a.row(n, snapshot=True), b.row(n, snapshot=True)
            for k in ('seq', 'tick', 'tie', 'offset', 'before', 'after', 'status_evidence',
                      'combat', 'combat_before', 'combat_after', 'advancement', 'link'):
                self.assertEqual(before.get(k), after.get(k))
            if n != len(a.book) - 1:
                self.assertNotIn('transition_evidence', after)
        self.assertEqual(extra['transition_evidence']['counts']['windows'], 3)

    def test_filters_include_only_closed_rows_and_can_find_harm(self):
        def selected(key):
            return self.call('--transition-evidence', '--group', key)['rows']

        for name in ('key-switch', 'timer-peer', 'transition-held', 'transition-hurt'):
            self.call('--status-evidence', '--group', name, fail=True)
            with self.assertRaises(ValueError):
                list(Inspection(self.path, status=True).select(group=name))
        record, = selected('key-switch')
        self.assertEqual([record], selected('timer-peer'))
        self.assertEqual([record], selected('transition-held'))
        self.assertEqual([record], selected('status-renewal'))
        self.assertFalse(selected('transition-hurt'))
        self.install(True)
        end_row, = selected('transition-hurt')
        a, b, edge = end_row['transition_evidence']
        self.assertTrue(a['timing']['before'])
        self.assertFalse(a['timing']['after'])
        self.assertTrue(b['key']['before'])
        self.assertFalse(b['key']['after'])
        self.assertEqual(edge['key']['reason'], 'edge')
        self.assertEqual(record['seq'], end_row['seq'])

    def test_split_and_packed_summary_match_and_jsonl_is_private(self):
        a, b = transition_sample(packed=True)
        self.path.write_bytes(a)
        self.part.write_bytes(b)
        left = self.call('--transition-evidence')
        packed = self.path.with_name('packed.0.vgr')
        packed.write_bytes(a + b)
        self.path = packed
        right = self.call('--transition-evidence', '--packed')
        self.assertEqual(left['transition_evidence'], right['transition_evidence'])
        output = self.path.with_name('index.jsonl.gz')
        self.call('--transition-evidence', '--packed', '--group', 'key-switch',
                  '--format', 'jsonl', '-o', output)
        summary, line = gzip.decompress(output.read_bytes()).splitlines()
        self.assertEqual(json.loads(summary)['type'], 'summary')
        self.assertNotIn(b'HIDDEN_LABEL', summary)
        self.assertEqual(len(json.loads(line)['transition_evidence']), 3)
        self.assertNotIn(b'HIDDEN_LABEL', line)
        self.assertNotIn(str(self.path.parent).encode(), line)
        self.assertNotIn(b'"raw"', line)
        self.assertEqual(packed.read_bytes(), a + b)

    def test_exact_layout_only_and_nonfinite_is_missing(self):
        for width in (34, 38):
            old = layout(0x43f, width, status=True)
            new = layout(0x43f, width, transitions=True)
            self.assertEqual(new['fields'][:-2], old['fields'])
            self.assertEqual(new['unparsed'], [[26, width]])
            rec, = iter_records(with_pair(mark(0, width=width), math.inf, -0.25))
            fields = wire_fields((0x43f, width), transitions=True)
            vals = project(rec, fields, lambda *_: 'local', transitions=True)
            self.assertEqual(vals[-2:], [None, -.25])
            with self.assertRaises(ValueError):
                project(rec, fields, lambda *_: 'local', status=True)
        for form in ((0x43e, 22), (0x43f, 22), (0x43f, 36), (0x43e, 38)):
            self.assertEqual(layout(*form, status=True), layout(*form, transitions=True))
