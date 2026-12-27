"""No fabricated catch-up operation between two direct observations."""

import contextlib
import io
import json
from pathlib import Path
import struct
import tempfile
import unittest

from tests.test_native_roster import anchor, packet, roster
from tests.test_native_stats import attribute, resource
from tests.test_progression_evidence import hero, grant, run, close, step
from vg.decoder_v2.inspect_records import main
from vg.decoder_v2.record_inspection import Inspection


def snapshot(t, *, counters=(0, 0, 0, 0), **kw):
    data = bytearray(hero(t, **kw))
    struct.pack_into('>4f', data, 10 + 298, *counters)
    return bytes(data)


def cs(t, actor=7, mode=0):
    return resource(t, 1, index=14, entity=actor, mode=mode)


class WindowTests(unittest.TestCase):
    def test_two_direct_changes_with_no_operand_keep_the_values_and_previous_tick(self):
        x = run(anchor() + snapshot(0) + close(1),
                snapshot(2, counters=(0, 0, 0, 1), ranks=(0, 1, 0)) + close(3))
        self.assertNotIn('unexplained', x.rows[3])
        row = x.rows[4]
        self.assertTrue(row['unexplained'])
        check, = row['checks']
        self.assertEqual((check['previous'], check['source'], check['through']), (1, 3, 3))
        self.assertEqual(check['without_operand'],
                         {'from': 0, 'changes': {'minion_kills': [0, 1], 'rank_words': [[0, 0, 0], [0, 1, 0]]}})
        self.assertEqual(x.summary()['without_operand']['changed'], {'minion_kills': 1, 'rank_words': 1})
        self.assertEqual(x.summary()['xp_profile'], 'ambiguous')
        self.assertEqual(x.summary()['rank_profile'], 'contradiction')

    def test_an_operand_anywhere_including_either_boundary_suppresses_the_finding(self):
        a, b = snapshot(0), snapshot(2, counters=(0, 0, 0, 1))
        for left, right in ((cs(0) + a, b), (a + cs(0), b), (a + cs(1), b),
                            (a, cs(2) + b), (a, b + cs(2, mode=1))):
            x = run(left, right + close(3))
            self.assertNotIn('minion_kills', x.summary()['without_operand']['compared'])
            self.assertNotIn('unexplained', x.rows[3])
        for t in (0, 2):
            x = run(a + (grant(t) if t == 0 else b''),
                    hero(2, ranks=(0, 0, 1)) + (grant(t) if t == 2 else b'') + close(3))
            self.assertNotIn('rank_words', x.summary()['without_operand']['compared'])
            self.assertNotIn('unexplained', x.rows[3])

    def test_next_tick_other_address_and_other_actor_do_not_cover_the_interval(self):
        for mid in (cs(1, 99), resource(1, 1, index=6, entity=7), attribute(1, 1, index=41)):
            x = run(hero() + mid, snapshot(2, counters=(0, 0, 0, 1)) + cs(3))
            self.assertEqual(x.summary()['without_operand']['changed'], {'minion_kills': 1})
            self.assertNotIn('review', x.rows[3])
        # A previous write eventually leaves the two inclusive boundary groups.
        x = run(hero() + cs(1), hero(2) + close(3), snapshot(4, counters=(0, 0, 0, 1)) + close(5))
        self.assertEqual(x.summary()['without_operand']['compared']['minion_kills'], 1)

    def test_level_request_covers_threshold_and_remaining_xp_even_if_it_might_fail(self):
        req = packet(0x0434, struct.pack('>II6x', 7, 1), 1)
        x = run(hero(xp=9) + req, hero(2, level=2, xp=4, required=20) + close(3))
        self.assertEqual(x.summary()['xp_profile'], 'contradiction')
        self.assertFalse(x.summary()['without_operand']['changed'])
        y = run(hero(xp=9), hero(2, level=2, xp=4, required=20) + close(3))
        self.assertEqual(y.summary()['without_operand']['changed'],
                         {'xp_progress': 1, 'base_required': 1, 'base_level': 1})

    def test_invalid_counters_and_unclosed_checks_never_create_a_finding(self):
        for bad in (float('nan'), float('inf'), -1, .5):
            x = run(snapshot(0, counters=(bad, bad, bad, bad)), hero(1) + close(2))
            self.assertFalse(x.summary()['without_operand']['changed'])
            self.assertNotIn('kills', x.summary()['without_operand']['compared'])
            json.dumps(x.rows, allow_nan=False)
        for x in (run(hero(), hero(1, xp=2)), run(hero(), hero(1, xp=2) + close(3), gaps={2}),
                  run(hero() + step(1, float('inf')), hero(2, xp=2) + close(3))):
            self.assertFalse(x.summary()['without_operand']['compared'])

    def test_layers_mixed_fields_and_stopped_ranks(self):
        # Even a different layer is a possible address. Avoid absence claims.
        x = run(hero() + attribute(1, 2, index=41, layer=1) + grant(1, slot=15),
                snapshot(2, counters=(1, 2, 3, 0), ranks=(0, 1, 1)) + close(3))
        self.assertEqual(x.summary()['without_operand']['changed'], {'deaths': 1, 'assists': 1})
        self.assertNotIn('rank_words', x.summary()['without_operand']['compared'])

    def test_cli_filter_does_not_depend_on_a_time_threshold_or_infer_kills(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'm.0.vgr'
            path.write_bytes(anchor() + roster(7) + hero())
            path.with_name('m.1.vgr').write_bytes(anchor(.125, game=100.125) +
                                                  snapshot(.125, counters=(1, 0, 0, 1)) + close(.25))
            x = Inspection(path, progression=True)
            self.assertEqual(list(x.select(group='unexplained')), [5])
            self.assertEqual(list(x.select(group='progression-review')), [])
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(main([str(path), '--progression-evidence', '--group', 'unexplained']), 0)
            row, = json.loads(out.getvalue())['rows']
            event = row['advancement']
            self.assertEqual(event['checks'][0]['without_operand']['changes'],
                             {'kills': [0, 1], 'minion_kills': [0, 1]})
            self.assertNotIn('target', json.dumps(event))
            self.assertFalse(row['writes'])
