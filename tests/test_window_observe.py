"""Only generated fixtures and injected clocks. No desktop access even on Windows."""
from __future__ import annotations

from contextlib import redirect_stdout
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

try:
    from PIL import Image
except ImportError:
    Image = None
else:
    from vg.tools import screen_validation as sv
    from vg.tools.native_frames import Blocked, encode, sha, png_bytes
    from vg.tools.window_observe import demo, series
    from vg.tools.window_observe.__main__ import main
    from vg.tools.window_observe.benchmark import schedules
    from vg.tools.window_observe.engine import (
        HUD, BOARD, FINAL, Frame, Pin, Observer, Reading, Limits, MockAdvice,
    )
    from vg.tools.window_observe.vision import CachedRegions, Templates
    from vg.tools.window_observe.window import WindowSource
    from tests.test_native_stats import anchor, packet, snapshot

    PIN = Pin(5, 6, 7, demo.SCOPE, demo.SIZE)
    A = Reading(HUD, 95, 42, 42, 60, speed=1, in_play_controls=True, show_board=True)
    B = replace(A, stage=BOARD, panel_second=42, show_board=False, hide_board=True)
    Z = Reading(FINAL, 100, panel_second=43, result_second=43, terminal_cue="victory_banner")


class Script:
    def __init__(self, states, times=None, edit=None):
        self.states, self.edit = states, edit
        self.times = times or [200*i for i in range(len(states))]
        self.now = self.i = 0

    def now_ms(self):
        return self.now

    def take(self, deadline_ms):
        if self.i >= len(self.states):
            return None
        i = self.i
        self.now = self.times[i]
        self.i += 1
        image = demo.render({}, i)
        stamp = datetime(2000, 1, 1, tzinfo=timezone.utc)+timedelta(milliseconds=self.now)
        frame = Frame(i, PIN, self.now, stamp.isoformat(), image, sha(png_bytes(image)))
        return self.edit(frame) if self.edit else frame

    def inspect(self, image):
        return self.states[self.i-1]


@unittest.skipIf(Image is None, "optional Pillow")
class StateTests(unittest.TestCase):
    def observe(self, states, *, times=None, edit=None, **limits):
        sim = Script(states, times, edit)
        self.advice = MockAdvice()
        return Observer(PIN, Limits(**limits), advice=self.advice).run(sim, sim, sim)

    def test_confirm_effect_before_next_suggestion_once(self):
        board43 = replace(B, hud_second=43, playhead_second=43, panel_second=43)
        hud43 = replace(A, hud_second=43, playhead_second=43)
        r = self.observe([A]*4+[B]*2+[board43]*3+[hud43]*2+[Z]*2, open_at=42, capture_at=43)
        self.assertEqual(r["stop"], "terminal_candidate")
        self.assertEqual(self.advice.items, [("open_scoreboard", 1), ("close_scoreboard", 7)])
        self.assertEqual(r["selected"], {BOARD: 7, FINAL: 12})
        self.assertEqual(sum(e["event"] == "observed_after_advice" for e in r["events"]), 2)
        self.assertFalse(r["input_sent"] or r["accepted_for_index"])

    def test_no_advice_without_visible_control(self):
        no_button = replace(A, show_board=False)
        r = self.observe([no_button, no_button, A], open_at=42, capture_at=43)
        self.assertEqual(self.advice.items, [])
        self.assertTrue(any(e.get("reason") == "control_unconfirmed" for e in r["events"]))

    def test_no_close_for_an_already_open_panel(self):
        r = self.observe([A, A, B, B], open_at=41, capture_at=42)
        self.assertEqual(r["selected"], {BOARD: 3})
        self.assertEqual(self.advice.items, [])

    def test_low_confidence_and_one_frame_do_not_trigger(self):
        low = replace(A, confidence=89)
        r = self.observe([A, low, A, Z], open_at=42, capture_at=43)
        self.assertEqual(r["stop"], "orphan_terminal")
        self.assertEqual(self.advice.items, [])
        self.assertEqual(r["selected"], {})

    def test_stable_hud_does_not_confirm_new_clock_on_first_frame(self):
        prev = replace(A, hud_second=41, playhead_second=41)
        r = self.observe([prev, prev, A], open_at=42, capture_at=43)
        self.assertEqual(r["stop"], "eof_without_terminal")
        self.assertEqual(self.advice.items, [])

    def test_delay_debounce_unknown_timeout_and_frame_budget(self):
        r = self.observe([Reading(), Reading(), A, A, A], times=[0, 250, 500, 580, 630])
        self.assertEqual([x["at_ms"] for x in r["events"] if x["event"] == "stable"], [630])
        for limits, reason in ((dict(unknown_ms=400), "unknown_timeout"),
                               (dict(total_ms=400), "deadline"), (dict(frames=2), "frame_limit")):
            with self.subTest(reason=reason):
                self.assertEqual(self.observe([Reading()]*6, **limits)["stop"], reason)

    def test_duplicate_pixels_are_history_not_progress(self):
        same = demo.render({}, 5)
        edit = lambda f: replace(f, image=same, png_sha256=sha(png_bytes(same)))
        r = self.observe([A]*5, edit=edit, open_at=42, capture_at=43, stall_ms=750)
        self.assertEqual(r["stop"], "stalled_clock")
        self.assertEqual(self.advice.items, [])
        self.assertEqual(r["frames"][1]["decision"], "duplicate_pixels")

    def test_no_effect_or_eof_does_not_repeat_or_end_match(self):
        for frames, reason in ((3, "eof_pending_effect"), (7, "effect_timeout")):
            r = self.observe([A]*frames, open_at=42, capture_at=43, response_ms=600)
            self.assertEqual((len(self.advice.items), r["stop"]), (1, reason))
        self.assertEqual(self.observe([A, A, Z])["stop"], "eof_without_terminal")
        at_end = replace(A, scrubber_total=42)
        self.assertEqual(self.observe([at_end, at_end])["selected"], {})

    def test_negative_evidence(self):
        problems = [(replace(A, speed=5), "unexpected_speed"),
                    (replace(A, confidence=True), "eof_without_terminal"),
                    (replace(A, playhead_second=43), "clock_disagreement"),
                    (replace(A, playhead_second=None, hud_second=41), "clock_reversal"),
                    (replace(A, hud_second=44, playhead_second=44), "clock_jump"),
                    (replace(A, scrubber_total=99), "duration_changed"),
                    (replace(B, panel_second=41), "panel_clock_disagreement"),
                    (replace(A, conflict=True), "ambiguous_state"),
                    (replace(Z, in_play_controls=True), "ambiguous_terminal"),
                    (replace(Z, terminal_cue=None), "ambiguous_terminal"),
                    (Reading("crash", 100), "crash"), (Reading("home", 100), "replay_lost")]
        for sample, code in problems:
            with self.subTest(code=code):
                self.assertEqual(self.observe([A, A, sample])["stop"], code)
        self.assertEqual(self.observe([A,A,Z,A])["stop"], "terminal_changed")
        self.assertEqual(self.observe([Z,Z])["stop"], "orphan_terminal")

    def test_focus_identity_clock_and_interruptions(self):
        cases = [
            (dict(window=replace(PIN, hwnd=22)), "wrong_window"),
            (dict(window=replace(PIN, pid=22)), "wrong_window"),
            (dict(window=replace(PIN, generation=22)), "wrong_window"),
            (dict(window=replace(PIN, scope="sha256:"+"b"*64)), "scope_changed"),
            (dict(foreground=False), "foreground_lost"), (dict(alive=False), "crash_or_exit"),
            (dict(wall_utc="1999-01-01T00:00:00Z"), "capture_time_reversal"),
            (dict(index=4), "acquisition_order"),
            (dict(wall_utc="2000-01-01T00:00:10Z"), "wall_drift"),
            (dict(image=Image.new("RGB", demo.SIZE)), "blank_image")]
        for kwargs, reason in cases:
            with self.subTest(reason=reason):
                result = self.observe([A, A], edit=lambda f: replace(f, **kwargs) if f.index else f)
                self.assertEqual(result["stop"], reason)
                self.assertEqual(self.advice.items, [])
        self.assertEqual(self.observe([A,A], times=[0,1001])["stop"], "sample_gap")
        self.assertEqual(self.observe([A,A], times=[200,100])["stop"], "monotonic_reversal")

    def test_slow_ocr_disables_advice(self):
        s = Script([A, A])
        def inspect(image):
            s.now += 380
            return A
        s.inspect = inspect
        r = Observer(PIN, Limits(open_at=42, capture_at=45)).run(s, s, s)
        self.assertEqual(r["stop"], "stale_reading")
        self.assertFalse(any(e["event"] == "recommend_only" for e in r["events"]))


@unittest.skipIf(Image is None, "optional Pillow")
class WindowTests(unittest.TestCase):
    def setUp(self):
        self.clock = Script([])
        self.cancel = Mock()
        self.cancel.is_set.return_value = False
        self.sink = Mock()
        self.probe = Mock(return_value=(0, 0, *demo.SIZE))
        self.grab = Mock(return_value=demo.render({}, 1))
        self.source = WindowSource(PIN, self.clock, self.cancel, self.sink, interval_ms=100,
                                   probe=self.probe, grab=self.grab)

    def test_bound_window_only_hash_and_deadline(self):
        frame = self.source.take(500)
        self.grab.assert_called_once_with(window=PIN.hwnd)
        self.assertEqual(self.probe.call_count, 2)
        self.assertEqual(frame.png_sha256, sha(self.sink.call_args.args[1]))
        self.cancel.wait.side_effect = lambda t: setattr(self.clock, "now", round(t*1000))
        with self.assertRaisesRegex(Blocked, "capture_deadline"):
            self.source.take(80)
        self.cancel.wait.assert_called_once_with(.08)
        self.assertEqual(self.sink.call_count, 1)

    def test_cancelled_or_unfocused_before_capture(self):
        self.cancel.is_set.return_value = True
        with self.assertRaisesRegex(Blocked, "cancelled"):
            self.source.take(300)
        self.cancel.is_set.return_value = False
        self.probe.side_effect = Blocked("foreground_lost")
        with self.assertRaisesRegex(Blocked, "foreground_lost"):
            self.source.take(300)
        self.grab.assert_not_called()
        self.sink.assert_not_called()

    def test_switch_during_capture_discards_pixels(self):
        for after in [Blocked("foreground_lost"), (5, 10, 645, 370)]:
            self.probe.side_effect = [(0, 0, *demo.SIZE), after]
            with self.assertRaises(Blocked):
                self.source.take(300)
        self.sink.assert_not_called()

    def test_black_and_wrong_size_never_reach_sink(self):
        for img in (Image.new("RGB", demo.SIZE), Image.new("RGB", (160, 160))):
            self.grab.return_value = img
            with self.assertRaises(Blocked):
                self.source.take(400)
        self.sink.assert_not_called()


@unittest.skipIf(Image is None, "optional Pillow")
class VisionTests(unittest.TestCase):
    def setUp(self):
        self.roles = dict.fromkeys(demo.CUES, True) | dict(hud_second=42, playhead_second=42,
                                                        panel_second=42, scrubber_total=60)
        self.ref = dict(schema="vg.window-templates.v1", size=list(demo.SIZE), boxes=demo.BOXES,
                        references=[dict(filename="r.png", sha256="x", labels=self.roles)])
        self.render = lambda *_: demo.render(self.roles, 0)
        self.reader = Templates(self.ref, self.render)

    def read(self, roles):
        return self.reader.inspect(demo.render(roles, 1))

    def test_positive_controls_and_negative_states(self):
        for stage in ("home", "loading", HUD, BOARD, FINAL, "crash", "unknown"):
            self.assertEqual(self.read(demo.labels(stage,42)).stage, stage)
        for roles in (demo.labels(HUD, 42) | demo.labels("home"),
                      demo.labels(FINAL,42) | {"replay_button": True},
                      demo.labels(HUD,42) | {"other_speed": True},
                      demo.labels(BOARD,42) | {"victory_banner": True}):
            self.assertTrue(self.read(roles).conflict)
        self.assertEqual(self.read({"speed_1x": True, "pause": True}).stage, "unknown")

    def test_never_transfer_one_clock_to_an_unseen_clock(self):
        roles = demo.labels(HUD,42) | {"playhead_second": 43}
        reading = self.read(roles)
        self.assertEqual((reading.hud_second, reading.playhead_second), (42, None))
        self.assertIsNone(self.read(demo.labels(FINAL,43)).result_second)

    def test_independent_glyph_alphabets_read_an_unseen_combination(self):
        from PIL import ImageDraw
        from vg.tools.window_observe.vision import DigitAtlas

        def tile(value):
            im = Image.new("L", (80, 24), 20)
            draw = ImageDraw.Draw(im)
            for i, char in enumerate(value):
                draw.text((i*16+3, 2), char, fill=255)
            return im

        clock = DigitAtlas(5, (0, 0, 80, 24))
        clock.learn(tile("00:41"), 41)
        clock.learn(tile("00:52"), 52)
        self.assertEqual(clock.read(tile("00:42")), 42)
        self.assertIsNone(clock.read(tile("00:43")))
        self.assertIsNone(clock.read(tile("00:4:")))
        self.assertIsNone(DigitAtlas(5, (0,0,80,24)).read(tile("00:42")))
        with self.assertRaisesRegex(Blocked, "ambiguous_glyph"):
            clock.learn(tile("00:41"), 42)
        with self.assertRaisesRegex(Blocked, "bad_clock_pitch"):
            DigitAtlas(5, (0,0,79,24))

    def test_defend_profile_and_geometry(self):
        with self.assertRaisesRegex(Blocked, "uncalibrated_size"):
            self.reader.inspect(Image.new("RGB",(320,240)))
        for value in [[0,0,1,1], [0,0,650,2], demo.BOXES["home_brand"]]:
            with self.assertRaises(Blocked):
                Templates(self.ref | {"boxes": demo.BOXES | {"pause":value}}, self.render)
        with self.assertRaisesRegex(Blocked, "uninformative"):
            Templates(self.ref, lambda *_: Image.new("RGB", demo.SIZE))
        self.ref["references"].append(dict(filename="s.png", sha256="y", labels={"hud_second": 43}))
        with self.assertRaisesRegex(Blocked, "ambiguous"):
            Templates(self.ref, self.render)

    def test_cache_requires_exact_clock_and_expires_approximate_text(self):
        fake = Mock()
        fake.region.return_value = ("1x", 96)
        text, digit = CachedRegions(fake,controls=True), CachedRegions(fake)
        box = (68,677,95,702)
        original = Image.new("L",(1280,720),10)
        nearly = Image.new("L",(1280,720),11)
        for image in (original, nearly):
            image.paste(210,(75,683,79,690))
        text.region(original, box)
        for _ in range(5):
            text.region(nearly, box)
        self.assertEqual((text.mask_hits, fake.region.call_count), (4,2))
        digit.region(original, box)
        digit.region(nearly, box)
        self.assertEqual((digit.mask_hits, fake.region.call_count), (0,4))
        nearly.putpixel((70,680), 255)
        text.region(nearly, box)
        self.assertEqual(fake.region.call_count, 5)
        blank = CachedRegions(fake, controls=True)
        for level in (10, 11):
            blank.region(Image.new("L", (1280,720), level), box)
        self.assertEqual(blank.mask_hits, 0)

    def test_baseline_uses_the_same_arrivals_once(self):
        table = schedules()["schedules"]
        self.assertEqual([r["event_confirm_latency_ms"] for r in table], [200]*4)
        self.assertEqual([r["desktop_example_single_2s_ms"] for r in table], [1800,200,None,None])
        self.assertEqual([r["series_default_first_ms"] for r in table], [2800,1200,400,800])


@unittest.skipIf(Image is None, "optional Pillow")
class EntryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.root = Path(cls.temp.name)
        cls.folder = cls.root/"sim"
        with redirect_stdout(io.StringIO()):
            if main(["demo", str(cls.folder)]) != 0:
                raise AssertionError("demo failed")
        cls.series = cls.folder/"series.json"
        cls.profile = cls.folder/"profile.json"

    def case(self):
        return json.loads(self.series.read_bytes())

    def save(self, case):
        p = self.folder/(self._testMethodName+".json")
        p.write_bytes(encode(case))
        return p

    def test_both_cli_paths_synthetic_only(self):
        report = json.loads((self.folder/"review"/"trace.json").read_bytes())
        self.assertEqual(report["selected"], {BOARD:50, FINAL:72})
        self.assertEqual(report["receipts"], {})
        self.assertEqual(report["source"], "fixture")
        refs = json.loads(self.profile.read_text())["references"]
        self.assertNotIn(45, [r["labels"]["panel_second"] for r in refs])
        self.assertEqual(report["frames"][50]["panel_second"], 45)
        self.assertEqual([e["at_ms"] for e in report["events"] if e["event"]=="recommend_only"],
                         [2000,5000])
        args = ["run", str(self.series), str(self.root/"recheck"), "--profile",
                str(self.profile), "--open-at", "42", "--capture-at", "45"]
        with redirect_stdout(io.StringIO()):
            self.assertEqual(main(args), 0)
            self.assertEqual(main(args), 2)
            self.assertEqual(main(["benchmark","--manifest",str(self.series),
                                   "--profile",str(self.profile),"--rounds","1"]), 0)
        with self.assertRaisesRegex(Blocked, "fixture_not_evidence"):
            series.observe(self.series, self.root/"no", Limits(), profile=self.profile,
                           replay=self.root/"missing.0.vgr")

    def test_native_manifest_legacy_missing_window_withholds_suggestion(self):
        data = self.case()
        data["schema"] = series.LEGACY
        for k in ("generation","hwnd","kind"):
            del data[k]
        for row in data["samples"]:
            for k in ("pid","generation","hwnd","alive","foreground","index","replay_scope"):
                del row[k]
        report = series.observe(self.save(data), self.root/"legacy",
                                Limits(open_at=42,capture_at=45), profile=self.profile)
        self.assertEqual(report["window_identity"], "pid_only")
        self.assertFalse(any(e["event"] == "recommend_only" for e in report["events"]))
        self.assertTrue(any(e.get("reason") == "legacy_window_unpinned" for e in report["events"]))

    def test_reject_bad_media_and_manifest_before_use(self):
        for key, bad, reason in (("filename","../not-allowed.png","unsafe_filename"),
                                 ("sha256", "0"*64, "png_hash"), ("hwnd",9,"wrong_window"),
                                 ("foreground",False,"foreground_lost"),
                                 ("replay_scope","sha256:"+"a"*64,"scope_changed")):
            with self.subTest(key=key):
                m = self.case()
                m["samples"][0][key] = bad
                with self.assertRaisesRegex(Blocked, reason):
                    series.Series(self.save(m)).take(5000)
        for status in ("stopped_capture_guard","reject_source_changed"):
            with self.assertRaisesRegex(Blocked,"incomplete_series"):
                series.Series(self.save(self.case() | {"status":status}))
        with self.assertRaises(ValueError):
            bad = self.folder/"dup.json"
            bad.write_bytes(b'{"schema":1,"schema":2}')
            series.Series(bad)
        p = self.folder/"wrong.png"
        p.write_bytes(png_bytes(Image.new("RGB", (4097,90))))
        with self.assertRaisesRegex(Blocked,"unsafe_png"):
            series.read_png(p.parent,p.name,sha(p.read_bytes()))

    def test_symlink_denied(self):
        link = self.folder/"link.png"
        try:
            link.symlink_to(self.folder/"sample-000.png")
        except OSError:
            self.skipTest("filesystem does not permit symbolic links")
        with self.assertRaisesRegex(Blocked,"unsafe_path"):
            series.read_png(link.parent,link.name,sha(link.read_bytes()))

    def test_comparator_contract_with_simulated_window_transport(self):
        # Synthetic packet and pixels, exercising the real v1 receipt consumer.
        # The parser is mocked solely to provide a roster for this unit test.
        replay = self.root/"test.0.vgr"
        replay.write_bytes(anchor(0, 100)+snapshot(0,(2,4,3,17),entity=7)
                           +snapshot(0,(4,2,1,11),entity=8)+packet(10,1))
        data = self.case()
        data.update(replay_scope=sv._scope(replay), kind="retained_window")
        for row in data["samples"]:
            row["replay_scope"] = data["replay_scope"]
        manifest, dest = self.save(data), self.root/"receipt-check"
        report = series.observe(manifest, dest, Limits(open_at=42,capture_at=45),
                                profile=self.profile, replay=replay)
        self.assertEqual(set(report["receipts"]), {BOARD,FINAL})
        for stage in (BOARD,FINAL):
            index = report["selected"][stage]
            image = self.folder/data["samples"][index]["filename"]
            receipt_path = dest/(stage+".json")
            r = sv._validate(replay, image, receipt_path)
            self.assertEqual(report["receipts"][stage]["sha256"], sha(receipt_path.read_bytes()))
            self.assertFalse(r["accepted_for_index"] or r["authenticated_replay"])
            self.assertEqual(r["captured_at_utc"],data["samples"][index]["wall_capture_utc"])
            self.assertIsNone(r["capture"]["observed_record_us"])
            self.assertEqual(r["declared_display_time"], "0:47" if stage==FINAL else "0:45")
        manual = dict(schema_version="vg.final-screen-observation.v1",
                      replay_scope=r["replay_scope"], screenshot_sha256=r["screenshot_sha256"],
                      capture_stage=FINAL, provenance=dict(transcription_method="manual_visual",
                      observed_at_utc="2026-12-25T00:00:00Z"),
                      screen_side_to_team={"blue":"left","orange":"right"},
                      winner_screen_side=None, duration_display=r["declared_display_time"],
                      players=[dict(entity_id_be=7,screen_side="blue",kills=2,deaths=4,assists=3,
                                    cs=17,gold_display=None),
                               dict(entity_id_be=8,screen_side="orange",kills=4,deaths=2,assists=1,
                                    cs=11,gold_display=None)])
        observation = dest/"test.json"
        observation.write_bytes(encode(manual))
        parsed = {"teams":{"left":[{"name":"same","team":"left","entity_id":1792}],
                           "right":[{"name":"same","team":"right","entity_id":2048}]}}
        with patch("vg.analysis.final_screen_comparison.VGRParser") as parser:
            parser.return_value.parse.return_value=parsed
            result = sv.compare(replay,image,receipt_path,observation,dest/"comparison.json")
        self.assertFalse(result["accepted_for_index"])
        replay.write_bytes(replay.read_bytes()+packet(11,1))
        with self.assertRaisesRegex(Blocked,"scope_changed"):
            series.observe(manifest,self.root/"changed",Limits(),profile=self.profile,replay=replay)


if __name__ == "__main__":
    unittest.main()
