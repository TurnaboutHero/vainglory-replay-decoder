"""Fail-closed checks for a retained 1x interval and offline OCR candidates."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tests.test_screen_audit import Image, recording
from vg.decoder_v2.player_state import decode_player_state
from vg.tools import screen_trace_check as trace


def frame(i, *, second=None):
    return dict(index=i, time_ms=1000*i, ready=True, stage="replay_hud",
                hud_second=i if second is None else second,
                playhead_second=i if second is None else second,
                sha256=hashlib.sha256(str(i).encode()).hexdigest())


def guard(rows, target=2, speed="sequential-1x"):
    report = trace.trace_guard(rows, target, context=speed)
    if (report["readable"] + report["unreadable"] != report["clock_fields"]
            or report["clock_fields"] != len(rows)*2 or report["can_score_capture"] is not False):
        raise AssertionError("bad trace denominator or promotion")
    return report


class TraceTests(unittest.TestCase):
    def test_success_never_authenticates(self):
        report = guard([frame(1), frame(2), frame(3)])
        self.assertEqual(report["status"], "diagnostic_only")
        self.assertEqual(report["target_observations"], 1)
        self.assertEqual(report["concordant_pairs"], 3)

    def test_skip_target_and_order_do_not_interpolate(self):
        r = guard([frame(1), frame(2, second=4), frame(5, second=5)])
        self.assertEqual(r["status"], "rejected")
        self.assertEqual(r["target_observations"], 0)
        self.assertEqual(r["reasons"],
                         dict(skipped_seconds=1, missing_acquisitions=2, sampling_gap=1,
                              target_not_observed=1))

    def test_time_duplicate_missing_wrong_stage_and_clock_guards(self):
        for field, value, why in (
            ("index", 1, "out_of_order_or_duplicate"), ("time_ms", 1000, "non_increasing_time"),
            ("sha256", frame(1)["sha256"], "duplicate_frame"), ("ready", 1, "not_ready"),
            ("ready", None, "readiness_unattested"), ("hud_second", 0, "clock_reversal"), ("playhead_second", None, "unreadable_clock"),
            ("hud_second", 3, "clock_disagreement"), ("stage", "final_screen", "wrong_stage"),
        ):
            with self.subTest(field=field):
                result = guard([frame(1), frame(2) | {field: value}])
                self.assertEqual(result["status"], "rejected")
                self.assertIn(why, result["reasons"])
        for context in ("post-seek", "sequential-5x", "unknown"):
            self.assertIn("not_sequential_1x", guard([frame(1), frame(2)], speed=context)["reasons"])
        for field, value in (("index", False), ("time_ms", 1.5), ("playhead_second", True),
                             ("hud_second", -1), ("sha256", "bad")):
            with self.assertRaises(ValueError):
                guard([frame(1), frame(2) | {field: value}])


@unittest.skipIf(Image is None, "optional Pillow not installed")
class CandidateTests(unittest.TestCase):
    def setUp(self):
        self.image = Image.new("RGB", (800, 360), "grey")
        self.grid = dict(schema_version="vg.screen-kda-grid.v1", image_size=[800, 360], rows=3,
                         left=dict(first_box=[223, 80, 300, 100], row_step=60),
                         right=dict(first_box=[623, 80, 700, 100], row_step=60))
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        replay = root / "synthetic.0.vgr"
        replay.write_bytes(recording(3))
        self.players = decode_player_state(replay).players

    @staticmethod
    def table(*, missing=(), conflict=False, footer=False, wrong=False):
        def token(x, y, text):
            return "\t".join(["5", "1", "1", "1", "1", "1", str(x*2-36), str(y*2-8),
                              "72", "16", "97", text])

        rows = ["header", token(400, 15, "VICTORY"), token(400, 30, "0:07")]
        for i in range(6):
            x, y = (0 if i < 3 else 400), 90 + 60*(i%3)
            if i not in missing:
                idx = 1-i if conflict and i in (0, 1) else i
                if wrong and i in (0, 3):
                    idx = 3-i
                rows.append(token(x+80, y, f"test_name_{idx}"))
            rows.append(token(x+260, y, "1/1/2"))
        if footer:
            rows.extend([token(120, 325, "SURRENDER"), token(640, 325, "CLOSE")])
        return "\n".join(rows)

    def run_candidate(self, a, b, *, second=7, noisy=False):
        readings = [f"{i}/1/2" for i in range(6)]
        if noisy:
            readings[0] = "0/1/2 0/1/2"
            readings[2] = "9/1/2"
        with patch.object(trace, "tesseract", side_effect=[a, b, *readings]):
            report = trace.candidate(self.image, self.players, second, self.grid)
        self.assertEqual(report["independent_fields"], 0)
        self.assertNotIn("test_name_", json.dumps(report))
        for part in ("diagnostic_only", "baseline"):
            d = report[part]
            self.assertEqual(d["expected"], 24)
            self.assertEqual(d["compared"]+d["withheld"], 24)
            self.assertEqual(d["equal"]+d["unequal"], d["compared"])
        return report

    def test_secondary_only_resolves_exact_names_missing_primary(self):
        r = self.run_candidate(self.table(missing=(2, 4)), self.table())
        self.assertEqual(r["baseline"]["compared"], 12)
        self.assertEqual(r["diagnostic_only"]["compared"], 18)
        self.assertEqual(r["fields"]["cs"]["not_observed"], 6)
        self.assertEqual(r["status"], "candidate_only")

    def test_two_different_names_in_one_row_withheld(self):
        r = self.run_candidate(self.table(), self.table(conflict=True))
        self.assertEqual(r["status"], "rejected")
        self.assertEqual(r["exact_unique"], 4)
        self.assertEqual(r["diagnostic_only"]["compared"], 12)

    def test_wrong_side_timing_or_screen(self):
        wrong = self.table(wrong=True)
        footer = self.table(footer=True)
        for result in (self.run_candidate(wrong, wrong),
                       self.run_candidate(footer, footer),
                       self.run_candidate(self.table(), footer),
                       self.run_candidate(self.table(), self.table().replace('0:07', '0:09')),
                       self.run_candidate(self.table(), self.table(), second=6)):
            self.assertEqual(result["status"], "rejected")
            self.assertEqual(result["diagnostic_only"]["withheld"], 24)

    def test_ambiguous_kda_withheld_unequal_preserved(self):
        r = self.run_candidate(self.table(), self.table(), noisy=True)
        self.assertEqual(r["diagnostic_only"]["unequal"], 1)
        self.assertEqual(r["diagnostic_only"]["compared"], 15)
        self.assertEqual(r["fields"]["kills"]["not_observed"], 1)
        self.assertEqual(r["fields"]["kills"]["unequal"], 1)

    def test_cell_ocr_never_repairs_a_clock(self):
        for text, expected in (("1:02", 62), ("1:62", None), ("1:023", None),
                               ("1:02\n1:02", None), ("", None)):
            with patch.object(trace, "tesseract", return_value=text):
                self.assertEqual(trace.read_clock(self.image, (0, 0, 30, 20)), expected)
        with patch.object(trace, "tesseract", side_effect=["1:02", "1:03"]):
            self.assertIsNone(trace.read_clock(self.image, (0, 0, 30, 20)))
        with self.assertRaises(ValueError):
            trace.read_clock(self.image, (0, 0, 900, 300))


if __name__ == "__main__":
    unittest.main()
