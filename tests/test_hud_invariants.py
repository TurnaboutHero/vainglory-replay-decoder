"""Clock checks against explicit enumeration of small, synthetic timelines."""

from itertools import product

from tests.test_hud_clock import HudCase, seam, tick
from tests.test_native_roster import roster
from tests.test_packed_sections import block
from vg.decoder_v2.hud_clock import HudClock
from vg.decoder_v2.record_inspection import Inspection


class ClockInvariants(HudCase):
    def test_nonzero_first_projection_preserves_outside_reason(self):
        data = seam(0, 3.75) + self.data[len(seam(0, 0)):]
        c = self.make(data + tick(.5) + tick(2))
        for second in range(4):
            self.assertEqual(c.window(second)['reasons'], ['outside_coverage'])
        self.assertEqual(c.window(4)['status'], 'conditional')
        self.assertEqual(c.window(4)['left']['record_time'], 0)

    def test_first_name_filled_before_spawn_never_changes_alias_count(self):
        head = seam(0, 0)
        body = self.data[len(head):]
        c = self.make(head + roster(self.actor, b'') + body + tick(1) + tick(2))
        self.assertEqual(len(c.teams), 6)
        self.assertEqual(c.window(1)['fields']['P1']['kills']['stable_value'], 0)

    def test_packed_probe_agrees_with_numbered_recording(self):
        first = block() + tick(1) + tick(1.75)
        second = block(2) + tick(3)
        self.start.write_bytes(first + second)
        packed = HudClock(Inspection(self.start, packed=True)).window(1)
        self.assertEqual(packed['status'], 'conditional')
        self.assertEqual(packed, self.make(first, second).window(1))

    def test_compare_prefix_index_against_literal_edge_intersection(self):
        # A fold may affect neither endpoint and still bisect a probe.
        for d1, d2 in product((-.75, 0, .5, 1.25), repeat=2):
            parts = (self.data + tick(.75) + tick(1.25),
                     seam(1.5, 1.5 + d1) + tick(2.25) + tick(2.75),
                     seam(3, 3 + d2) + tick(4) + tick(5.25))
            c = self.make(*parts)
            p = [0, .75, 1.25, 1.5+d1, 2.25+d1, 2.75+d1, 3+d2, 4+d2, 5.25+d2]
            for s in range(4):
                with self.subTest(first=d1, second=d2, probe=s):
                    edge = any(min(p[j - 1], p[j]) < s + 1 and max(p[j - 1], p[j]) >= s
                               and shift for j, shift in ((3, d1), (6, d2 - d1)))
                    present = any(s <= value < s + 1 for value in p)
                    w = c.window(s)
                    self.assertEqual(w['status'] == 'conditional', present and not edge)
                    if present and not edge:
                        self.assertEqual(w['left']['tick'], max(j for j, v in enumerate(p) if v <= s))
                        self.assertEqual(w['last']['tick'], max(j for j, v in enumerate(p) if v < s + 1))
                        self.assertFalse(w['can_score_capture'])
