import hashlib
import unittest

from vg.analysis.witness_draw import Candidate, draw


def key(n):
    return hashlib.sha256(str(n).encode()).digest()


def candidate(n, size=6, *, mode=None, ends=1, family=None, prefix=None):
    return Candidate(key(n), key(n if family is None else family), key(n if prefix is None else prefix),
                     size, mode or ('GameMode_HF_Ranked' if size == 6 else 'GameMode_5v5_Ranked'), ends)


class DrawTests(unittest.TestCase):
    def test_sampling_is_disjoint_reproducible_and_does_not_export_keys(self):
        rows = [candidate(i, 6 if i < 80 else 10) for i in range(160)]
        first = draw(rows, seed=key(0))
        second = draw(list(reversed(rows)) + [rows[7]], seed=key(0))
        self.assertEqual(first.picks, second.picks)
        self.assertEqual(second.counts['copies'], 1)
        self.assertEqual(first.counts['eligible'], 160)
        self.assertNotEqual(first.picks, draw(rows, seed=key(1)).picks)
        self.assertEqual([p.code for p in first.picks[:60]], [f'F{i:03}' for i in range(1, 61)])
        self.assertEqual([p.candidate.players for p in first.picks[60:]], [6] * 6 + [10] * 6)
        self.assertEqual(len({p.candidate.family for p in first.picks}), 72)
        self.assertEqual(set(first.summary()), {'counts', 'shortfall', 'labels'})
        self.assertEqual(first.summary()['labels'][0].keys(), {'code', 'players'})
        self.assertEqual(sum(first.shortfall.values()), 0)

    def test_censoring_precedes_draw(self):
        rows = [candidate(1), candidate(2, family=1), candidate(3, prefix=1), candidate(4),
                candidate(5, mode='GameMode_Aral_Casual'), candidate(6, ends=0), candidate(7, 10),
                candidate(8, 10, family=7), candidate(9, 6, mode='GameMode_5v5_Ranked'), candidate(10)]
        batch = draw(rows, seed=key(1), guarded_families={key(4)}, guarded_prefixes={key(10)})
        self.assertEqual([p.candidate.digest for p in batch.picks], [min(key(7), key(8))])
        self.assertEqual(batch.shortfall, dict(final=59, deep6=6, deep10=6))
        self.assertEqual(batch.counts['family_siblings'], 1)
        self.assertEqual(batch.counts['overlap'], 5)
        self.assertEqual(batch.counts['scope'], 3)

    def test_transitive_overlap_and_input_conflicts(self):
        rows = [candidate(11), candidate(12, family=11), candidate(13, prefix=12), candidate(14, family=13)]
        self.assertFalse(draw(rows, seed=key(0)).picks)
        with self.assertRaises(ValueError):
            draw([rows[0], candidate(11, ends=0)], seed=key(0))
        for invalid in (b'a', 1, None):
            with self.assertRaises(ValueError):
                draw(rows, seed=invalid)
            with self.assertRaises(ValueError):
                draw(rows, seed=key(0), guarded_prefixes=[invalid])

    def test_rank_is_stable_and_final_is_selected_before_deep(self):
        rows = [candidate(i, 6 if i < 74 else 10) for i in range(80)]
        result = draw(rows, seed=key(123))
        expected = sorted(rows, key=lambda c: hashlib.sha256(
            b'vgr-witness-draw-v1\0final\0' + key(123) + c.digest).digest())[:60]
        self.assertEqual([p.candidate for p in result.picks[:60]], expected)
        self.assertEqual(sum(result.shortfall.values()), 72 - len(result.picks))
        self.assertLess(len(result.picks), 72)
