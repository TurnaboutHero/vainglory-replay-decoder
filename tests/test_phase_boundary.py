"""Invented bindings, timestamp ties, first versus repeated 0478 and censoring."""
import contextlib
import io
import json
from pathlib import Path
import struct
import tempfile
import unittest

from tests.test_impact_totals import header, marker, packet, request, snapshot
from vg.decoder_v2.phase_boundary import main, report


def obj(t=0, key=24, code=349, width=126):
    return packet(t, 0x03f2, struct.pack('>III', code, 0, key) + bytes(width - 12))


def p(t, key=24, value=10, tag=2):
    return packet(t, 0x0478, struct.pack('>IfB5x', key, value, tag))


def c(t, key=24, lane=0, tag=3):
    return packet(t, 0x042c, struct.pack('>IBB', key, lane, tag))


def tail(t=13):
    return marker(t) + snapshot(at=t) + request(t)


def shaped(start, stop, end=13):
    return header() + obj() + start + c(4, 25) + c(8, 25) + stop + tail(end)


def windows(*sections):
    return report(enumerate(sections), details=True)['windows']


class PhaseBoundary(unittest.TestCase):
    def test_distinct_prefixes_and_first_row_not_a_repeat(self):
        a, b = windows(shaped(p(0) + c(0, tag=0) + p(1) + c(1, lane=1), c(11)))
        self.assertTrue(a['immediate'])
        self.assertFalse(a['repeat'] or a['prior_c'] or a['hit'])
        self.assertTrue(b['repeat'] and b['prior_c'] and b['hit'])
        self.assertEqual(b['raw_next']['shape'], 'c_other')
        self.assertEqual(b['response']['lag'], 10)

    def test_no_lookahead_or_low_word_aliasing(self):
        _, b, z = windows(shaped(p(0, value=0, tag=1) + c(0, 65560) + p(1),
                                 c(10, lane=1) + p(11, value=0, tag=3)))
        self.assertTrue(b['repeat'] and b['hit'])
        self.assertFalse(b['prior_c'])
        self.assertEqual(b['any_reference']['lag'], 3)
        self.assertEqual(z['status'], 'terminal')

    def test_do_not_search_past_the_first_eligible_event(self):
        for early, late in ((c(1), b''), (b'', c(11, tag=2)), (b'', p(11)), (b'', c(10.49))):
            b = windows(shaped(p(0) + c(0) + p(1) + early, late + c(11)))[1]
            self.assertFalse(b['hit'])
        for when in (10.5, 11.5):
            self.assertTrue(windows(shaped(p(0) + c(0) + p(1), c(when)))[1]['hit'])

    def test_close_even_on_a_tied_response_and_reset_only_after_removal(self):
        remove = packet(11, 0x040b, struct.pack('>Ixx', 24))
        r = windows(shaped(p(0) + c(0) + p(1), c(11) + remove + obj(11) + p(11)))
        self.assertEqual(r[1]['status'], 'removed')
        self.assertFalse(r[2]['repeat'] or r[2]['prior_c'])
        self.assertEqual(windows(shaped(p(0), c(10), 10.5))[0]['status'], 'terminal')

    def test_require_header_continuity_without_new_lifetime(self):
        a = header() + obj() + p(0) + c(0) + p(1)
        b = c(8, 25) + c(11) + tail()
        t = windows(a, header(4) + obj(4, width=122) + b)[1]
        self.assertTrue(t['hit'] and t['response']['cross'])
        for replacement in (b'', obj(4, width=122, code=350), obj(4)):
            u = windows(a, header(4) + replacement + p(4) + b)
            self.assertNotIn('hit', u[1])
            self.assertEqual(u[2]['status'], 'unbound')

    def test_unseen_forms_are_not_successes(self):
        d = windows(shaped(p(0, 27) + p(1, value=15), c(11)))
        self.assertEqual([z['status'] for z in d], ['unbound', 'unsupported'])
        for part in (header() + p(0), header() + p(0) + tail(),
                     header() + packet(1, 0x0478, bytes(15)) + tail(3)):
            self.assertEqual(report([(0, part)])['status'], 'withheld')

    def test_opt_in_entry_point_no_path_or_names(self):
        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(io.StringIO()) as buf:
            path = Path(folder) / 'unused-name.0.vgr'
            path.write_bytes(shaped(p(0) + c(0) + p(1), c(11)))
            self.assertEqual(main([str(path)]), 0)
        text = buf.getvalue()
        data = json.loads(text)
        self.assertNotIn('unused-name', text)
        self.assertNotIn('certainly-not-for-export', text)
        self.assertNotIn('windows', data)
        self.assertIsNone(data['game_meaning'])
        self.assertEqual(data['arms']['repeat_positive']['joint_hits'], 1)
