"""All inputs here are generated packets and local aliases."""

import json
from pathlib import Path
import struct
import tempfile
import unittest

from tests.test_native_inventory import anchor, packet, grant, consume, stack
from tests.test_native_roster import roster
from tests.test_native_stats import attribute, resource
from tests.test_player_state_service import recording, state_snapshot
from vg.core.replay_input import ReplayInputError
from vg.core.replay_output import ReplayOutputError
from vg.decoder_v2.record_inspection import Inspection


class InspectionTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.start = Path(folder.name, 'secret.0.vgr')

    def load(self, *parts):
        for i, data in enumerate(parts):
            self.start.with_name(f'secret.{i}.vgr').write_bytes(data)
        return Inspection(self.start)

    def test_fresh_same_time_updates_are_field_specific(self):
        x = self.load(recording() + attribute(1, 1, mode=1) + attribute(1, 1)
                      + attribute(1, 2, mode=1) + resource(1, 25.5, 6, mode=1) + packet(1, 0xeeee))
        self.assertEqual(list(x.select(tick=1)), [3, 4, 5, 6, 7])
        self.assertEqual(list(x.select(group='unchanged')), [3, 5, 6])
        self.assertEqual(list(x.select(group='opaque')), [7])
        self.assertEqual(list(x.select(reference='P1', opcodes=[0x041c])), [3, 4, 5])
        self.assertEqual(list(x.select(start=4, stop=7, kind='attribute_operand')), [4, 5])
        row = x.row(4, snapshot=True)
        self.assertEqual(row['before']['P1']['kills']['value'], 1)
        self.assertEqual(row['after']['P1']['kills']['value'], 2)
        self.assertTrue(row['after']['P1']['kills']['fresh'])
        self.assertFalse(row['after']['P1']['deaths']['fresh'])
        self.assertEqual(row['after']['P1']['deaths']['source'], 2)
        self.assertFalse(x.state.fields.seek(6)['P1']['net_worth']['fresh'])
        self.assertTrue(x.state.fields.seek(6)['P1']['gold_balance']['fresh'])
        self.assertFalse(x.state.fields.seek(7)['P1']['kills']['fresh'])
        self.assertEqual(x.state.fields.seek(7)['P1']['kills']['source'], 5)

    def test_relative_no_ops_keep_the_prior_source_even_in_a_tie(self):
        data = (recording(counters=(1, 2, 0, 4))
                + attribute(1, 0) + resource(1, 0, 6) + resource(1, -1, 11)
                + attribute(1, 1, mode=1) + attribute(1, 1))
        x = self.load(data)
        for seq, key in [(3, 'kills'), (4, 'gold_balance'), (5, 'assists')]:
            row = x.row(seq, snapshot=True)
            self.assertTrue(row['fields'])
            self.assertFalse(row['writes'])
            self.assertFalse(row['after']['P1'][key]['fresh'])
            self.assertEqual(row['after']['P1'][key]['source'], 2)
        self.assertEqual(list(x.select(group='unchanged')), [6])
        self.assertTrue(x.state.fields.seek(6)['P1']['kills']['fresh'])
        self.assertEqual(x.state.fields.seek(7)['P1']['kills']['value'], 2)
        self.assertEqual(x.summary()['coverage']['state_fields']['nonrefreshing_operation'], 3)

    def test_hidden_or_ignored_grants_do_not_measure_the_visible_inventory(self):
        x = self.load(recording() + grant(1, 526) + grant(1, 458, 0xffffffff)
                      + grant(1, 458, 2002) + stack(1, instance=2002, quantity=1))
        self.assertEqual(list(x.select(opcodes=[0x043d])), [3, 4, 5])
        for n, source in [(3, 2), (4, 2), (6, 5)]:
            self.assertFalse(x.row(n)['writes'])
            self.assertEqual(x.state.fields.seek(n)['P1']['items']['source'], source)
        self.assertEqual(len(x.state.fields.seek(5)['P1']['items']['value']), 1)
        self.assertEqual(list(x.select(group='unchanged', state_field='items')), [])

    def test_gap_withholds_carried_and_relative_updates_until_an_actual_base(self):
        x = self.load(recording() + packet(16, 0xeeee) + attribute(16, 0)
                      + attribute(17, 1, mode=1) + packet(18, 9) + attribute(19, 1))
        self.assertEqual(x.state.fields.seek(3, before=True), {})
        self.assertEqual(x.state.fields.seek(4), {})
        self.assertEqual(x.row(5)['writes'], [['P1', 'kills', 5, 1, 'set', 'baseline']])
        self.assertEqual(x.row(7)['writes'], [['P1', 'kills', 7, 2, 'add', 'changed']])
        self.assertNotIn('deaths', x.state.fields.seek(7)['P1'])
        self.assertEqual(x.summary()['coverage']['state_fields']['unbased_operation'], 1)

    def test_same_snapshot_is_a_check_not_a_reset_or_item_purchase(self):
        x = self.load(recording() + attribute(1, 3) + state_snapshot(time=2))
        got = x.state.fields.seek(4)['P1']
        self.assertEqual(got['kills']['value'], 4)
        self.assertFalse(got['kills']['fresh'])
        self.assertEqual(got['deaths']['operation'], 'checkpoint')
        self.assertEqual(got['items']['operation'], 'checkpoint')
        self.assertEqual(got['items']['relation'], 'unchanged')
        self.assertEqual(x.state.fields.counts['checkpoint_disagreement'], 1)

    def test_inventory_resumes_only_from_full_same_instance_order_and_quantity(self):
        items = [(458, 123, 1)]
        for check in ([], [(458, 124, 1)], [(458, 123, 0)]):
            x = self.load(recording(items=items) + state_snapshot(time=6, items=check))
            self.assertNotIn('items', x.state.fields.seek(3)['P1'])
        x = self.load(recording(items=items) + state_snapshot(time=6, items=items))
        observed = x.state.fields.seek(3)['P1']['items']
        self.assertEqual(observed['operation'], 'checkpoint')
        self.assertEqual(observed['relation'], 'baseline')
        self.assertEqual(observed['value'][0]['quantity'], 1)
        self.assertNotIn('instance_id', str(observed))

    def test_review_marks_order_only_separately_from_different_item_entries(self):
        items = [(458, 222, 1), (458, 444, 1)]
        x = self.load(recording(items=items) + state_snapshot(1, items=items[::-1])
                      + state_snapshot(2, items=items[:1] + [(458, 444, 0)]))
        self.assertEqual(list(x.select(group='review')), [3, 4])
        self.assertEqual(list(x.select(group='review', state_field='items')), [3, 4])
        self.assertEqual(list(x.select(group='review', state_field='kills')), [])
        self.assertEqual(x.row(3)['notes'], [['items', 'inventory_order']])
        self.assertEqual(x.row(4)['notes'], [['items', 'inventory_entries']])
        self.assertEqual(x.state.fields.seek(4)['P1']['items']['source'], 2)

    def test_late_invalid_field_never_leaks_provisional_player_state(self):
        x = self.load(recording() + attribute(1, 2) + attribute(2, 3, layer=3))
        for i, state in x.state.fields.steps():
            self.assertNotIn(('P1', 'kills'), state)
        self.assertIn('net_worth', x.row(2, snapshot=True)['after']['P1'])
        self.assertEqual(x.row(4)['fields'][3]['value'], 3)

    def test_late_roster_never_backdates_a_player_state(self):
        x = self.load(anchor() + state_snapshot() + attribute(0, 1) + roster(7, b'private'))
        self.assertFalse(x.state.fields.seek(2))
        self.assertFalse(x.state.xp.trace)
        self.assertEqual(x.values(2)[0], 'A1')
        row = x.state.fields.seek(3)['P1']['kills']
        self.assertFalse(row['fresh'])
        self.assertEqual((row['source'], row['visible'], row['value']), (2, 3, 2))

    def test_mixed_or_truncated_inputs_still_expose_typed_wire_never_state(self):
        for tail in [anchor(3, 1), b'', anchor(3, 103) + b'\x00\x01']:
            x = self.load(recording(), tail)
            self.assertFalse(x.state.fields.at)
            self.assertFalse(x.state.profiles)
            self.assertIsNone(x.row(0)['projected_time'])
            self.assertEqual(x.row(2)['kind'], 'hero_snapshot')
        x = self.load(packet(0, 2) + b'\x01', b'')
        self.assertEqual(len(x.book), 1)
        self.assertEqual(x.summary()['coverage']['unframed'], 1)

    def test_supported_holdings_and_gold_match_linear_checkpoints(self):
        raw = (recording() + grant(1) + stack(1, quantity=0) + consume(1)
               + resource(2, 20, 6) + resource(3, -10, 6))
        x = self.load(raw)
        self.assertEqual(x.state.fields.seek(4)['P1']['items']['value'][0]['quantity'], 0)
        self.assertEqual(x.state.fields.seek(5)['P1']['items']['value'], [])
        self.assertEqual(x.state.fields.seek(7)['P1']['net_worth']['value'], 120.5)
        for i, expected in x.state.fields.steps():
            actual = x.state.fields.seek(i)
            self.assertEqual(expected, {(k, f): (v['value'], v['source'])
                                        for k, row in actual.items() for f, v in row.items()})
        self.assertEqual(b''.join(bytes.fromhex(x.row(i, raw=True)['wire_hex']) for i in x.select()), raw)

    def test_exact_buff_reference_words_link_only_to_strictly_prior_numeric_matches(self):
        def buff(a, b, width=34):
            return packet(0, 0x043f, struct.pack('>II', a, b) + bytes(width - 8))
        x = self.load(anchor() + buff(7, 11) + roster(7, b'private') + state_snapshot()
                      + buff(7, 0xffffffff) + buff(7, 11, 38) + packet(0, 0x043e, bytes(22)))
        self.assertEqual(x.row(1)['kind'], 'buff_reference_words')
        self.assertNotIn('prior_spawn', x.row(1)['fields'][0])
        self.assertNotIn('prior_spawn', x.row(3)['fields'][1])
        self.assertEqual(x.row(4)['fields'][0]['prior_spawn'], 3)
        self.assertEqual(x.values(4), ['P1', 'sentinel'])
        self.assertEqual(x.row(4)['unparsed'], [[8, 34]])
        self.assertEqual(x.row(5)['fields'], [])
        self.assertEqual(x.row(6)['fields'], [])
        self.assertEqual(x.summary()['buff_references']['first_ref'],
                         {'prior_spawn': 1, 'unresolved': 1})
        mixed = self.load(recording(), anchor(1, 1) + buff(7, 11))
        self.assertFalse(mixed.book.clock.valid)
        self.assertNotIn('prior_spawn', mixed.row(4)['fields'][0])
        self.assertIsNone(mixed.summary()['buff_references'])

    def test_privacy_determinism_and_source_mutation_guard(self):
        ident = 0xabcdef01
        raw = (anchor() + roster(ident, b'PRIVATE') + state_snapshot(actor=ident)
               + packet(1, 0x0430, struct.pack('>II6s', ident, 0xffffffff, b'secret')))
        x = self.load(raw)
        self.assertEqual(x.values(3), ['P1', 'sentinel'])
        data = json.dumps([x.summary(), *[x.row(i, snapshot=True) for i in x.select()]], allow_nan=False)
        for token in ('PRIVATE', 'secret', str(ident), x.book.scope, str(self.start)):
            self.assertNotIn(token, data)
        self.start.write_bytes(raw[:-1])
        with self.assertRaises(ReplayOutputError):
            x.recheck()
        self.start.with_name('secret.00.vgr').write_bytes(raw)
        with self.assertRaises(ReplayInputError):
            Inspection(self.start)
