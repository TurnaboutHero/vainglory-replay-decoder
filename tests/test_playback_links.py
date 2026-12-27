"""Section-local binding equivalence and replay state at exact record boundaries."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from tests.test_impact_totals import S, T, header, row
from tests.test_native_inventory import packet
from tests.test_spawn_links import START, destroy, signal, spawn
from vg.decoder_v2.record_inspection import Inspection
from vg.decoder_v2.record_playback import Playback
from vg.decoder_v2.spawn_links import spawn_report


class Fragments(unittest.TestCase):
    def view(self, *sections):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for n, data in enumerate(sections):
            Path(tmp.name, f'private-local.{n}.vgr').write_bytes(data)
        return Inspection(Path(tmp.name, 'private-local.0.vgr'), combat=True)


class LinkTests(Fragments):
    def test_full_actor_word_and_cut_before_destroy(self):
        v = self.view(header() + spawn() + signal() + signal(peer=T, op=0x0430, width=14)
                      + destroy() + signal(2) + spawn(3) + signal(4))
        old = spawn_report(v, record=START)
        c = Playback(v, stride=2)
        self.assertIsNone(c.reference_hold)
        self.assertEqual(c.refs[START], ('register', START, old['detail']['peer_at']['seq']))
        self.assertEqual(c.refs[START + 1], ('signal', START, c.refs[START][2]))
        self.assertNotEqual(c.refs[START+2][2], c.refs[START][2])
        self.assertEqual(c.state(START+3, before=True)['registrations'][START], START+1)
        self.assertNotIn(START, c.state(START+3)['registrations'])
        self.assertIsNone(c.refs[START+4][1])
        self.assertEqual(c.refs[START+5][0], 'reused')
        self.assertIsNone(c.refs[START+6][1])
        self.assertEqual(old, spawn_report(v, record=START))
        self.assertEqual(c.verify()['checked'], len(v.book))

    def test_header_only_and_pool_candidates_use_distinct_locations(self):
        v = self.view(header() + row(at=2) + packet(2, 0xffff, b'unchanged'),
                      header(4) + row(at=5))
        c = Playback(v, stride=3)
        alias = v.state.xp.players[T]
        direct = c.state(START)['players'][alias]['header_primary']
        estimate = c.state(START)['players'][alias]['pool_candidate']
        self.assertEqual(direct['value'], [20., 20.])
        self.assertEqual(estimate['value'], [18., 0., 0., 20.])
        self.assertEqual(estimate['relation'], 'computed')
        self.assertFalse(estimate['fresh'])
        self.assertEqual((estimate['visible'], estimate['source']), (START, direct['source']))
        self.assertEqual(c.state(START + 1)['players'][alias]['pool_candidate'], estimate)
        boundary = c.locate(section=1)
        for side in (True, False):
            state = c.state(boundary, before=side)
            self.assertFalse(state['registrations'])
            fields = state['players'].get(alias, {})
            self.assertNotIn('pool_candidate', fields)
            self.assertNotIn('header_primary', fields)
        for i in range(len(v.book)):
            for before in (True, False):
                old = v.combat.seek(i, before)
                have = c.state(i, before=before)['players']
                values = {k: entry['pool_candidate']['value'] for k, entry in have.items()
                          if entry.get('pool_candidate', {}).get('value') is not None}
                self.assertEqual(values, {k: [*r['value'], r['capacity']] for k, r in old.items()})
        self.assertEqual(c.verify()['checked'], len(v.book))

    def test_failed_later_section_discards_provisional_links(self):
        for tail in (header(4, skin=33), header(4, omit=T), header(4, mode=b'*unknown*')):
            v = self.view(header() + spawn() + signal(), tail)
            c = Playback(v)
            self.assertTrue(c.reference_hold)
            self.assertEqual(c.refs, {})
            self.assertFalse(c.state(START)['registrations'])
            self.assertFalse(any(k.endswith('.header_primary') for d in c.edits.values() for k in d))

    def test_global_combat_stop_and_local_history_do_not_recover(self):
        v = self.view(header() + row(at=1) + packet(2, 0x041e, b'!') + row(at=3))
        c = Playback(v)
        self.assertEqual(c.breaks[START+1], 'pool_cut')
        self.assertTrue(c.reference_hold)
        self.assertFalse(v.combat.seek(START+1, True))
        for seq in (START+1, START+2):
            self.assertFalse(any(k.endswith('.pool_candidate') for k in c._addresses(seq, True)
                                 if isinstance(k, str)))
        self.assertEqual(c.verify()['checked'], len(v.book))

    def test_no_backdating_marked_activity_and_direct_header_sample_only(self):
        v = self.view(header() + row(at=1))
        c = Playback(v)
        alias = v.state.xp.players[S]
        n = c.state(START)['players'][alias]['header_primary']['source']
        self.assertIn('triple', c.samples[n])
        self.assertFalse(c.samples[n]['triple']['position_verified'])
        self.assertNotIn('triple', c.samples.get(START, {}))
        self.assertNotIn('header_primary', c.state(n, before=True)['players'].get(alias, {}))

    def test_no_raw_links_survive_a_record_gap(self):
        v = self.view(header() + spawn() + signal(8))
        c = Playback(v)
        self.assertEqual(c.reference_hold, 'record_gap')
        self.assertNotIn(START, c.refs)
        self.assertEqual(c.state(START + 1, before=True), dict(registrations={}, players={}))
        self.assertEqual(c.verify()['checked'], START+2)
