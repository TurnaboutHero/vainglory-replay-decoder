"""Frozen screen comparisons: synthetic inputs, no client, screen grab or OCR."""
import json
from pathlib import Path
import tempfile
import unittest

try:
    from PIL import Image
except ImportError:
    Image = None

from tests.test_native_stats import anchor, packet, snapshot
from vg.tools import screen_ingest


@unittest.skipIf(Image is None, "optional Pillow not installed")
class FrozenInputTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.replay = self.directory / "test.0.vgr"
        self.replay.write_bytes(anchor(0, 100) + snapshot(0) + packet(1, 1))
        art = self.directory / "drawing.jpg"
        Image.new("RGB", (24, 18), "red").save(art)
        self.png = self.directory / "normalized.png"
        self.receipt = self.directory / "receipt.json"
        self.output = self.directory / "output.json"
        receipt = screen_ingest.ingest(self.replay, art, self.png, self.receipt, "final_screen")
        self.pred = dict(schema="vgr.local-prediction-freeze.v1", scope=receipt["replay_scope"],
                         decoder_commit="synthetic", players=[])
        self.obs = dict(schema_version="vg.final-screen-observation.v1", capture_stage="final_screen",
                        replay_scope=receipt["replay_scope"], screenshot_sha256=receipt["screenshot_sha256"],
                        provenance=dict(transcription_method="manual_visual"),
                        independently_checked_both_rosters=True, terminal_screen_confirmed=True,
                        terminal_cue="victory_banner", screen_side_to_native_team_id={"blue": 1, "orange": 2},
                        players=[])
        for i in range(10):
            scores = dict(kills=0, deaths=1, assists=1, cs=12)
            self.pred["players"].append(dict(native_actor_id=i+1, team_id=1+i//5, key=f"P{i+1}",
                                              fields=dict(kda=dict(status="supported"),
                                                          minion_kills=dict(status="supported")), **scores))
            self.obs["players"].append(dict(entity_id_be=i+1, screen_side="blue" if i < 5 else "orange",
                                             **scores))

    def compare(self):
        prediction = self.directory / "prediction.json"
        observation = self.directory / "observation.json"
        prediction.write_text(json.dumps(self.pred), encoding="utf-8")
        observation.write_text(json.dumps(self.obs), encoding="utf-8")
        return screen_ingest.compare_frozen(
            self.replay, self.png, self.receipt, prediction, observation, self.output,
            prediction_sha256=screen_ingest._sha(prediction))

    def test_team_id_must_be_an_integer(self):
        for invalid in (True, 1.0):
            with self.subTest(value=repr(invalid)):
                self.output = self.directory / f"team-{type(invalid).__name__}.json"
                self.pred["players"][0]["team_id"] = invalid
                with self.assertRaises(ValueError):
                    self.compare()
                self.assertFalse(self.output.exists())

    def test_report_labels_cannot_collide(self):
        self.pred["players"][0]["key"] = "P2"
        with self.assertRaises(ValueError):
            self.compare()
        self.assertFalse(self.output.exists())

    def test_report_labels_cannot_be_blank(self):
        self.pred["players"][0]["key"] = "  "
        with self.assertRaises(ValueError):
            self.compare()
        self.assertFalse(self.output.exists())

    def test_negative_prediction_is_not_an_observed_disagreement(self):
        self.pred["players"][0]["kills"] = -1
        self.pred["players"][1]["cs"] = -1
        result = self.compare()
        self.assertEqual(result["comparison_counts"], {"equal": 38, "withheld": 2})
        self.assertFalse(result["accepted_for_index"])

    def test_reordered_complete_roster_with_zero_and_real_difference(self):
        self.obs["players"][2]["deaths"] = 0
        self.obs["players"].reverse()
        result = self.compare()
        self.assertEqual(result["comparison_counts"], {"equal": 39, "unequal": 1})
        self.assertFalse(result["match_result_authenticated"])
