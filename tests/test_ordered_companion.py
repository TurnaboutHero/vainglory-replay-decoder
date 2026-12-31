"""Synthetic packets only. The test label is a byte sequence, never an action."""
import contextlib
import io
import json
from pathlib import Path
import struct
import tempfile
import unittest

from vg.analysis.ordered_companion import main, report


def row(t, op, body):
    return struct.pack('>fIH', t, len(body) + 2, op) + body


def spawn(key, t=0, section=0):
    p = bytearray(746 if section else 750)
    struct.pack_into('>III', p, 0, 100, 0, key)
    p[15] = 1 if key <= 3 else 2
    return row(t, 0x03f3, p)


def header(t=0, section=0, skip=None):
    mode = b'*GameMode_HF_Ranked*'
    digest = row(t, 0x046f, mode.ljust(64, b'\0') + struct.pack('>fB', t, 0))
    return digest + b''.join(spawn(k, t, section) for k in range(1, 7) if k != skip)


def register(key, t=1):
    return row(t, 0x03f2, struct.pack('>III114x', 301, 0, key))


def candidate(t=1, first=1, selector=206, token=500):
    return row(t, 0x043e, struct.pack('>IIeIH6x', first, 2, 0.1, token, selector))


def target(t=1, key=1, tag=8, end=0):
    return row(t, 0x0440, struct.pack('>IHII', key, tag, 0xffffffff, end))


def filler(t=1):
    return row(t, 0x041d, bytes(14))


def end(t=3):
    return row(t, 0x0452, bytes(6)) + row(t, 0x048d, bytes(1614)) + row(t, 0x03f1, bytes(6))


def check(*parts):
    return report(enumerate(parts), details=True)


class CompanionRows(unittest.TestCase):
    def test_same_group_different_token_not_another_first(self):
        h = header() + candidate() + target() + candidate(token=501) + filler() + end()
        detail = check(h)
        a, b = detail['trials']
        self.assertEqual(a['actual'], 'exact')
        self.assertFalse(a['second_exact'])
        self.assertTrue(b['repeat'])
        self.assertFalse(b['repeated_id'])
        self.assertEqual(b['actual'], 'absent')
        self.assertEqual(detail['arms']['206_repeat']['ordered'], 1)

    def test_full_first_reference_and_selector_separate_bursts(self):
        h = header() + register(65537) + candidate() + target()
        h += candidate(first=65537) + target(key=65537) + candidate(selector=806) + target(tag=13)
        a, b, c = check(h + end())['trials']
        self.assertTrue(b['repeated_type'])
        self.assertTrue(all(not v['repeat'] and v['actual'] == 'exact' for v in (a, b, c)))

    def test_removal_and_explicit_reuse_same_time(self):
        h = header() + register(42) + candidate(first=42) + target(key=42)
        h += row(1, 0x040b, struct.pack('>I2x', 42)) + candidate(first=42)
        h += register(42) + candidate(first=42) + target(key=42)
        out = check(h + end())
        self.assertEqual(out['counts']['unbound_source'], 1)
        self.assertEqual([x['repeat'] for x in out['trials']], [False, False])

    def test_only_prior_declarations_count(self):
        a = header(skip=1) + candidate() + spawn(1, 1) + candidate() + target()
        z = check(a + register(44) * 2 + candidate(first=44) + filler() + end())
        self.assertEqual(z['counts']['unbound_source'], 2)
        self.assertEqual(z['arms']['206_first']['ordered'], 1)

    def test_group_and_section_boundaries_reset_prefix(self):
        a = header() + candidate() + target() + candidate(1.0625) + target(1.0625)
        b = header(1.0625, 1) + candidate(1.0625) + target(1.0625) + end()
        z = check(a, b)['trials']
        self.assertTrue(z[1]['in_interval'])
        self.assertEqual([v['repeat'] for v in z], [False, False, False])

    def test_no_search_past_wrong_immediate_row(self):
        for bad, expected in [(target(key=2), 'other'), (target(tag=13), 'other'),
                              (target(end=1), 'other'), (filler(), 'absent')]:
            r = check(header() + candidate() + bad + target() + end())
            self.assertEqual(r['trials'][0]['actual'], expected)
            self.assertEqual(r['counts']['linked_targets'], 0)
        a = check(header() + candidate() + target(2) + end())['trials'][0]
        self.assertTrue(a['other_tick'])
        self.assertEqual(a['actual'], 'absent')

    def test_absence_prediction_not_credited_for_any_adjacent_other(self):
        r = check(header() + candidate() + target() + candidate() + target(key=3) + end())
        self.assertEqual(r['arms']['206_repeat']['ordered'], 0)
        r = check(header() + candidate() + target() + candidate() + target() + end())
        self.assertEqual(r['arms']['206_repeat']['baseline'], 1)
        self.assertEqual(r['arms']['206_repeat']['ordered'], 0)

    def test_cut_and_unmodelled_types_do_not_become_negatives(self):
        r = check(header() + candidate(selector=500) + target(tag=7) + candidate() + end())
        self.assertEqual(r['counts']['cut'], 1)
        self.assertEqual(r['counts']['other_selector'], 1)
        self.assertEqual(r['trials'], [])

    def test_incomplete_or_invalid_stream(self):
        for data in [b'', header(), header() + end(7), header() + end()[:-1],
                     header() + row(2, 0x0440, bytes(10)) + end(),
                     header() + register(1) + end(), header(skip=3) + end()]:
            self.assertEqual(check(data)['status'], 'withheld')

    def test_cli_privacy_and_missing_sections(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / 'test-family.0.vgr'
            p.write_bytes(header() + candidate() + target() + end())
            with contextlib.redirect_stdout(io.StringIO()) as buf:
                self.assertEqual(main([str(p)]), 0)
            out = json.loads(buf.getvalue())
            self.assertIsNone(out['game_meaning'])
            self.assertNotIn('trials', out)
            self.assertNotIn('test-family', buf.getvalue())
            p.with_name('test-family.2.vgr').write_bytes(end())
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main([str(p)]), 2)
