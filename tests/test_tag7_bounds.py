"""Synthetic margins for the opt-in aggregate check, no game data."""
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from vg.analysis.tag7_bounds import check, main


def example(total=6, roster=4, tag7=3, n=2, exact=2, input_roster=0):
    part = dict(n=n, exact=exact, absent=n-exact, roster=input_roster)
    scores = dict(overall=part, **{"206_all": part, "206_first": part, "206_repeat": {},
                                 "806_all": {}, "806_first": {}, "806_repeat": {}})
    counts = dict(targets=total, roster_target=roster, candidates=n, fixed_suffix=total,
                  little_endian_bound=0, known_tag=exact, linked_targets=exact, unbound_target=0)
    data = dict(schema="vgr.ordered_companion.v1", layout=5, status="observed", records=48,
                trial_sha256="a"*64, game_meaning=None, scores=scores, counts=counts)
    c = dict(tag7=tag7, tag8=exact, tag13=0, previous_043e=4, previous_same_first=5,
             seen_first=total, second_or_later=1)
    direct = dict(trial_sha256="a"*64, n=n, counts=dict(counts), contrast=c)
    return {"private-label": data}, {"private-label": direct}


class TestTag7(unittest.TestCase):
    def test_disjoint_rows_tighten_but_do_not_identify_a_tag(self):
        b = check(*example())[0]["bounds"]
        self.assertEqual(b["roster_naive"], [1, 3])
        self.assertEqual(b["roster"], [3, 3])
        self.assertEqual(b["other_roster_excluding_exact"], [1, 1])
        self.assertEqual(b["previous_043e"], [1, 2])
        self.assertEqual(b["previous_both"], [0, 2])
        self.assertEqual(b["earlier_equal_0440"], [0, 1])

    def test_unknown_arm_overlap_remains_an_interval(self):
        b = check(*example(n=4, input_roster=2))[0]["bounds"]
        self.assertEqual(b["roster"], [1, 3])

    def test_opposite_direction_not_forced_to_roster(self):
        b = check(*example(roster=2, input_roster=2))[0]["bounds"]
        self.assertEqual(b["roster"], [0, 0])

    def test_exposure_empty(self):
        self.assertEqual(check(*example(tag7=0))[0]["status"], "empty")

    def test_inconsistent_disjoint_and_missing_cells(self):
        with self.assertRaises(ValueError):
            check(*example(tag7=5))
        with self.assertRaises(ValueError):
            check(*example(roster=5))
        for key, value in [("tag8", 1), ("tag7", -1), ("previous_043e", 1),
                           ("seen_first", True), ("previous_same_first", 7)]:
            x, y = example()
            y["private-label"]["contrast"][key] = value
            with self.assertRaises(ValueError):
                check(x, y)
        x, y = example()
        del y["private-label"]["contrast"]["tag7"]
        with self.assertRaises(ValueError):
            check(x, y)

    def test_cli_receipt_mismatch_and_duplicate_keys(self):
        x, y = example()
        with tempfile.TemporaryDirectory() as d:
            a, b = Path(d)/"a.json", Path(d)/"b.json"
            def run(expected):
                stdout = io.StringIO()
                with contextlib.redirect_stdout(stdout):
                    rc = main([str(a), str(b)])
                self.assertEqual(rc, expected)
                self.assertNotIn("private-label", stdout.getvalue())
                return json.loads(stdout.getvalue())
            a.write_text(json.dumps(x), encoding="utf8")
            b.write_text(json.dumps(y), encoding="utf8")
            self.assertIsNone(run(0)["rows"][0]["game_meaning"])
            y["private-label"]["trial_sha256"] = "b"*64
            b.write_text(json.dumps(y), encoding="utf8")
            self.assertEqual(run(2)["status"], "withheld")
            b.write_text('{"x": 1, "x": 2}', encoding="utf8")
            self.assertEqual(run(2)["status"], "withheld")


if __name__ == "__main__":
    unittest.main()
