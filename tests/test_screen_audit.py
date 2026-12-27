"""End-to-end synthetic scoreboard checks without optional OCR packages."""
import copy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

try:
    from PIL import Image, ImageDraw
except ImportError:
    Image = None

from tests.test_match_timeline import end
from tests.test_native_inventory import anchor, packet
from tests.test_native_roster import roster
from tests.test_native_stats import attribute
from tests.test_player_state_service import state_snapshot
from vg.tools import screen_audit as audit


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def recording(n, *, duplicates=False, change=False, end_count=1, gap=False):
    mode = b"*GameMode_HF_Ranked*" if n == 3 else b"*GameMode_5v5_Ranked*"
    data = anchor(0, 0, mode)
    for i in range(2 * n):
        name = b"duplicate" if duplicates else f"test_name_{i}".encode()
        data += roster(70000 + i, name, team=1 + i // n)
        data += state_snapshot(actor=70000 + i, counters=(i, 1, 2, 3 + i), gold=(0, i * 50))
    if not gap:
        data += packet(1, 1) + packet(2.1, 1)
        if change:
            data += attribute(2.5, 1, entity=70000)
        data += packet(2.9, 1) + packet(3, 1)
    data += packet(7, 1) + end(7) * end_count
    return data


def draw_board(path, n, mid=False):
    picture = Image.new("RGB", (800, 360), "black")
    d = ImageDraw.Draw(picture)
    d.text((340, 20), "0:02" if mid else "VICTORY 0:07", "white")
    if mid:
        d.text((250, 320), "SURRENDER              CLOSE", "white")
    for i in range(2*n):
        d.text((20+400*(1-i//n), 60+45*(i % n)), f"test_name_{i}    {i}/1/2    {3+i}", "white")
    picture.save(path)


def fill(doc, n, *, mid=False):
    doc.update(transcription_method="manual_visual", attestation=dict.fromkeys(audit.ATTEST, True),
               stage="mid_scoreboard" if mid else "final_screen", clock="0:02" if mid else "0:07",
               terminal_cue=None if mid else "victory_banner", in_play_controls=mid,
               screen_side_to_native_team_id=dict(blue=2, orange=1))
    for j, row in enumerate(doc["players"]):
        i = (j+n) % (2*n)
        row.update(name=f"test_name_{i}", kills=i, deaths=1, assists=2, cs=i+3)
    return doc


@unittest.skipIf(Image is None, "optional Pillow not installed")
class ScreenAuditTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.replay = self.root / "private-case.0.vgr"
        self.media = self.root / "private-capture.png"
        self.form = self.root / "private-review.json"

    def start(self, n=3, mid=False, **options):
        self.replay.write_bytes(recording(n, **options))
        draw_board(self.media, n, mid)
        self.args = dict(stage="mid_scoreboard" if mid else "final_screen",
                         clock="0:02" if mid else "0:07", source="synthetic")
        self.pin = audit.freeze(self.replay, self.media, self.form, **self.args)["plan_sha256"]
        return fill(json.loads(self.form.read_bytes()), n, mid=mid)

    def call(self, doc, **kwargs):
        self.form.write_text(json.dumps(doc), encoding="utf-8")
        opts = dict(self.args, plan_sha256=self.pin, review_sha256=sha(self.form)) | kwargs
        report = audit.check(self.replay, self.media, self.form, **opts)
        self.validate(report)
        return report

    def validate(self, report):
        for k in ("private-case", "test_name_", str(self.root), "native_actor_id", "replay_scope",
                  "source_sha256", "prediction_sha256"):
            self.assertNotIn(k, json.dumps(report))
        self.assertFalse(report["accepted_for_index"])
        self.assertFalse(report["match_authenticated"])
        self.assertFalse(report["verified_server_tick"])
        for totals in [report["totals"], *report["fields"].values()]:
            self.assertEqual(totals["compared"], totals["equal"] + totals["unequal"])
            self.assertEqual(totals["withheld"],
                             totals["unavailable"] + totals["not_observed"] + totals["rejected"])
            self.assertEqual(totals["expected"], totals["compared"] + totals["withheld"])
        for key, value in report["totals"].items():
            self.assertEqual(value, sum(x[key] for x in report["fields"].values()))

    def test_user_cli_blind_5v5_repeated_and_no_output_alias(self):
        n = 5
        draw_board(self.media, n)
        self.replay.write_bytes(recording(n))
        before = sha(self.replay), sha(self.media)

        def run(cmd, *extra, status=0):
            result = subprocess.run([sys.executable, "-B", "-m", "vg.tools.screen_audit", cmd,
                                     self.replay, self.media, self.form, "--stage", "final_screen",
                                     "--clock", "0:07", "--source", "synthetic", *extra],
                                    cwd=Path(__file__).resolve().parents[1], capture_output=True,
                                    timeout=60, text=True)
            self.assertEqual(result.returncode, status, (result.stdout, result.stderr))
            self.assertEqual(result.stderr, "")
            return json.loads(result.stdout)

        pin = run("freeze")["plan_sha256"]
        self.assertNotIn("test_name_", self.form.read_text())
        self.assertTrue(all(v is None for r in json.loads(self.form.read_bytes())["players"]
                            for k, v in r.items() if k in audit.FIELDS))
        run("freeze", status=2)
        doc = fill(json.loads(self.form.read_bytes()), n)
        doc["players"].reverse()
        self.form.write_text(json.dumps(doc))
        passed = ("--plan-sha256", pin, "--review-sha256", sha(self.form))
        report = run("check", *passed)
        self.validate(report)
        self.assertEqual(report, run("check", *passed))
        self.assertEqual(report["totals"]["equal"], 40)
        self.assertEqual(report["independent_review"], "synthetic")
        self.form.write_text(json.dumps(doc) + "\n")
        self.assertEqual(run("check", *passed, status=2)["reason"], "review_digest")
        self.assertEqual(before, (sha(self.replay), sha(self.media)))

    def test_independent_counts_3v3_mismatch_and_explicit_null(self):
        doc = self.start()
        doc["players"][0]["kills"] = 0
        doc["players"][1]["cs"] = None
        report = self.call(doc)
        self.assertEqual(report["status"], "mismatch")
        self.assertEqual(report["totals"]["compared"], 23)
        self.assertEqual(report["totals"]["equal"], 22)
        self.assertEqual(report["fields"]["kills"]["unequal"], 1)
        self.assertEqual(report["fields"]["cs"]["not_observed"], 1)
        for row in doc["players"]:
            row["kills"] = int(row["name"].split("_")[-1])
            row["cs"] = None
        partial = self.call(doc)
        self.assertEqual(partial["status"], "partial")
        self.assertEqual(partial["totals"]["compared"], 18)
        self.assertEqual(partial["fields"]["cs"]["compared"], 0)

    def test_reject_untrusted_manual_or_screen_cues_but_keep_all_fields(self):
        doc = self.start()
        for field, replacement in (
            ("stage", "mid_scoreboard"), ("clock", "0:06"), ("clock", "0:60"),
            ("clock", None), ("terminal_cue", "surrender"), ("in_play_controls", True),
            ("transcription_method", "ocr"), ("plan_sha256", "0" * 64),
            ("screen_side_to_native_team_id", {"blue": 2, "orange": True}),
            ("screen_side_to_native_team_id", {"blue": 1, "orange": 2}),
            ("players", doc["players"][1:]), ("players", doc["players"] * 2),
        ):
            with self.subTest(field=field, replacement=str(replacement)[:18]):
                report = self.call(doc | {field: replacement})
                self.assertEqual(report["status"], "rejected")
                self.assertEqual(report["totals"]["rejected"], 24)
        for field in audit.ATTEST:
            review = copy.deepcopy(doc)
            review["attestation"][field] = 1
            self.assertEqual(self.call(review)["reason"], "independent_review")

    def test_malformed_missing_duplicate_and_ambiguous_rows(self):
        doc = self.start()
        for replacement in ({"name": "TEST_NAME_4"}, {"name": ""}, {"name": "foreign"},
                            {"screen_side": "orange"}, {"row": True}, {"row": 2},
                            {"row": 0}, {"kills": -1}, {"deaths": 0.0}, {"assists": True},
                            {"cs": "0"}, {"cs": 2**31}, dict.fromkeys(audit.FIELDS)):
            with self.subTest(replacement=replacement):
                review = copy.deepcopy(doc)
                review["players"][0].update(replacement)
                self.assertEqual(self.call(review)["status"], "rejected")
        del doc["players"][0]["cs"]
        self.assertEqual(self.call(doc)["reason"], "field_shape")

    def test_duplicate_json_keys_rejected_even_when_digest_matches(self):
        self.start()
        self.form.write_text('{"schema":0,"schema":1}')
        report = audit.check(self.replay, self.media, self.form, **self.args,
                             plan_sha256=self.pin, review_sha256=sha(self.form))
        self.validate(report)
        self.assertEqual(report["status"], "rejected")

    def test_wrong_media_and_wrong_match_no_substitution(self):
        doc = self.start()
        self.assertEqual(self.call(doc, plan_sha256="0"*64)["reason"], "plan_digest")
        self.assertEqual(self.call(doc, source="retained")["reason"], "plan_digest")
        self.media.write_bytes(self.media.read_bytes()+b"new")
        self.assertEqual(self.call(doc)["reason"], "plan_digest")
        draw_board(self.media, 3)
        self.replay.write_bytes(recording(3, change=True))
        self.assertEqual(self.call(doc)["reason"], "plan_digest")
        self.replay.with_name("private-case.2.vgr").write_bytes(b"unused")
        self.assertEqual(self.call(doc)["status"], "rejected")

    def test_blank_image_duplicate_identity_missing_end_and_wrong_time(self):
        doc = self.start()
        Image.new("RGB", (800, 360), "black").save(self.media)
        self.assertEqual(self.call(doc)["reason"], "blank_screen")
        draw_board(self.media, 3)
        self.assertEqual(self.call(doc, clock="0:06")["reason"], "terminal_clock")
        for count in (0, 2):
            self.replay.write_bytes(recording(3, end_count=count))
            self.assertEqual(self.call(doc)["reason"], "terminal_record")
        self.replay.write_bytes(recording(3, duplicates=True))
        self.assertEqual(self.call(doc)["reason"], "ambiguous_name")

    def test_mid_scoreboard_withholds_changed_cell_without_substituting_eof(self):
        doc = self.start(mid=True, change=True)
        report = self.call(doc)
        self.assertEqual(report["basis"], "stable_bracket_only")
        self.assertEqual(report["totals"]["equal"], 23)
        self.assertEqual(report["fields"]["kills"]["unavailable"], 1)
        self.assertEqual(self.call(doc | {"terminal_cue": "victory_banner"})["reason"], "screen_cues")
        self.assertEqual(self.call(doc | {"in_play_controls": False})["reason"], "screen_cues")
        self.replay.write_bytes(recording(3, gap=True))
        self.assertEqual(self.call(doc)["reason"], "clock_coverage")

    def test_aliases_protected(self):
        self.start()
        before = sha(self.media), sha(self.replay)
        for forbidden in (self.media, self.replay, self.root/"private-case.1.vgr"):
            with self.assertRaises((ValueError, OSError)):
                audit.freeze(self.replay, self.media, forbidden, **self.args)
        self.assertEqual(before, (sha(self.media), sha(self.replay)))


if __name__ == "__main__":
    unittest.main()
