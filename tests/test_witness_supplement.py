"""Selection is reproducible without pretending ordinals are files or games."""
import hashlib
import json
import unittest
from dataclasses import replace

from tests.test_witness_draw import candidate, key
from vg.analysis.witness_draw import draw
from vg.analysis.witness_supplement import positions, seal, resolve


class TerminalSampleTests(unittest.TestCase):
    def setUp(self):
        self.rows = [candidate(i, 10 if i % 2 else 6) for i in range(210)]
        self.rows += [candidate(1111, 10, family=1), candidate(1112, 10, prefix=5),
                      candidate(1113, 10, ends=2), candidate(1114, 10, mode='other')]
        self.guard = dict(guarded_families=[key(9)], guarded_prefixes=[key(3)])
        original = draw(self.rows, seed=key(77), **self.guard)
        self.picked = {p.code: p.candidate.digest for p in original.picks}
        self.pin = seal(self.rows, self.picked, **self.guard)
        self.remaining = self.pin.remaining

    def test_ranking_is_one_based_stable_and_distinct(self):
        for n in (0, 4, 12, 57, 83):
            result = positions(n, seed=key(88))
            ordered = sorted(range(1, n+1), key=lambda i: hashlib.sha256(
                b'vgr-5v5-supplement-v1\0' + key(88) + i.to_bytes(4, 'big')).digest())
            self.assertEqual(result, tuple(ordered[:12]))
        self.assertNotEqual(positions(83, seed=key(88)), positions(83, seed=key(89)))
        for n in (True, -1, 1.0, 2**32):
            with self.assertRaises(ValueError):
                positions(n, seed=key(88))
        with self.assertRaises(ValueError):
            positions(25, seed=b'bad')

    def test_frozen_prior_selection_not_redrawn(self):
        saved = self.picked.copy()
        result = resolve(self.rows, self.picked, expected=self.pin, seed=key(88), **self.guard)
        self.assertEqual(saved, self.picked)
        self.assertEqual(result, resolve(reversed(self.rows + self.rows), self.picked,
                                         seed=key(88), expected=self.pin, **self.guard))
        self.assertEqual(result.shortfall, {'terminal5': 0})
        self.assertEqual([p.code for p in result.picks], [f'V{i:03}' for i in range(1, 13)])
        self.assertTrue(all(p.candidate.players == 10 and p.candidate.end_requests == 1
                            and p.candidate.mode == 'GameMode_5v5_Ranked' for p in result.picks))
        original_families = {r.family for r in self.rows if r.digest in saved.values()}
        self.assertTrue(original_families.isdisjoint({p.candidate.family for p in result.picks}))
        self.assertEqual(len({p.candidate.family for p in result.picks}), 12)
        self.assertFalse({key(3), key(5), key(9)} & {p.candidate.family for p in result.picks})
        encoded = json.dumps(result.summary())
        for r in self.rows:
            self.assertNotIn(r.digest.hex(), encoded)
        keep = [r for r in self.rows if r.players == 10 and r.mode == 'GameMode_5v5_Ranked'
                and r.family not in original_families | {key(3), key(5), key(9), key(1112)}
                and r.end_requests == 1]
        eligible = sorted({r.family: r for r in sorted(keep, key=lambda r: r.digest, reverse=True)}.values(),
                          key=lambda r: r.digest)
        self.assertEqual(self.remaining, len(eligible))
        self.assertEqual([eligible[i-1] for i in positions(len(eligible), seed=key(88))],
                         [p.candidate for p in result.picks])

    def test_changes_to_the_frame_or_guard_or_prior_are_not_silently_accepted(self):
        for rows, picked, guard in [
            (self.rows[:-1], self.picked, self.guard),
            (self.rows, self.picked, {}),
            (self.rows, dict(list(self.picked.items())[1:]), self.guard),
            (self.rows + [replace(self.rows[0], end_requests=2)], self.picked, self.guard),
            (self.rows + [replace(self.rows[2], end_requests=True)], self.picked, self.guard),
            (self.rows, dict(self.picked, new=key(9911)), self.guard),
            (self.rows, dict(self.picked, duplicate=next(iter(self.picked.values()))), self.guard),
        ]:
            with self.assertRaises(ValueError):
                resolve(rows, picked, seed=key(99), expected=self.pin, **guard)
        with self.assertRaises(ValueError):
            resolve(self.rows, self.picked, seed=key(99),
                    expected=replace(self.pin, remaining=self.remaining-1), **self.guard)

    def test_no_backfill_even_when_there_are_unused_six_player_candidates(self):
        rows = [candidate(i) for i in range(90)] + [candidate(100+i, 10) for i in range(4)]
        chosen = {'existing': rows[-1].digest}
        sample = resolve(rows, chosen, expected=seal(rows, chosen), seed=key(777))
        self.assertEqual(len(sample.picks), 3)
        self.assertEqual(sample.shortfall, {'terminal5': 9})
