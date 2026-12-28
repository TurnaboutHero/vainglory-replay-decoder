"""The real spawn supervisor with injected pixels. No native capture or input."""
from __future__ import annotations

from contextlib import redirect_stdout
from dataclasses import replace
import io
import json
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

try:
    from PIL import Image
except ImportError:
    Image = None
else:
    from tests.test_native_stats import anchor, packet
    from vg.tools.native_frames import Blocked, sha
    from vg.tools.window_observe import capture, demo, series, window
    from vg.tools.window_observe.__main__ import main
    from vg.tools.window_observe.engine import HUD, BOARD, FINAL, Limits

RECT = (-640, 0, 0, 360)


class Probe:
    def __init__(self, fault=""):
        self.count = 0
        self.fault = fault

    def __call__(self, pin):
        self.count += 1
        if self.fault == "hang":
            threading.Event().wait(20)
        if self.count == 2 and self.fault == "loss":
            raise Blocked("foreground_lost")
        if self.count == 3 and self.fault == "after":
            raise Blocked("foreground_lost")
        if self.fault == "shift":
            return (0, 0, 640, 360)
        return RECT


class Grab:
    def __init__(self, steps=(), *, stall=False, changed=None):
        self.i, self.steps, self.stall, self.changed = 0, steps, stall, changed

    def __call__(self, *, window):
        assert window == 19
        if self.stall and self.i >= len(self.steps):
            threading.Event().wait(20)
        if self.changed:
            self.changed.write_bytes(self.changed.read_bytes()+packet(50,1))
        if self.i == len(self.steps):
            raise EOFError
        stage, value = self.steps[self.i]
        self.i += 1
        return demo.render(demo.labels(stage, value), self.i)


@unittest.skipIf(Image is None, "optional Pillow")
class CaptureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.root = Path(cls.temp.name).resolve()
        _, cls.profile = demo.write_demo(cls.root/"calibration")

    def setUp(self):
        case = self.root/self._testMethodName
        case.mkdir()
        self.dest, replay = case/"private", case/"sample.0.vgr"
        replay.write_bytes(anchor(0,100)+packet(10,1))
        self.req = capture.Request(12, 123456, 19, RECT, self.profile, replay,
                                   145, Limits(total_ms=8_000, frames=20))

    def run_fake(self, grab, *, probe=None, req=None):
        report = capture.supervise(req or self.req, self.dest, injected=(probe or Probe(), grab))
        self.assertTrue(report["worker_stopped"])
        self.assertFalse(report["input_sent"] or report["accepted_for_index"])
        self.assertIsNone(report["usable_receipts_per_min"])
        self.assertEqual(report, json.loads((self.dest/"supervisor.json").read_bytes()))
        self.assertEqual(report["series_committed"], (self.dest/"series.json").exists())
        return report

    def test_normal_loop_reimports_with_distinct_timestamps_and_no_input(self):
        steps = [(HUD,42)]*2 + [(BOARD,43)]*2 + [(HUD,43)]*2 + [(FINAL,44)]*2
        req = replace(self.req, limits=replace(self.req.limits, open_at=42, capture_at=43))
        report = self.run_fake(Grab(steps), req=req)
        self.assertEqual((report["stop"],report["frames"]), ("terminal_candidate", 8))
        self.assertTrue(report["series_committed"])
        trace = json.loads((self.dest/"trace.json").read_bytes())
        manifest = self.dest/"series.json"
        self.assertEqual(sha(manifest.read_bytes()), report["series_sha256"])
        self.assertFalse(trace["loaded_replay_verified"])
        self.assertEqual(trace["selected"], {BOARD:3, FINAL:7})
        self.assertEqual(trace["receipts"], {})
        frames = series.Series(manifest)
        self.assertEqual(frames.kind, "fixture")
        prev = report["started_ns"]
        for row in trace["frames"]:
            f = frames.take(10000)
            self.assertEqual(f.png_sha256, row["screenshot_sha256"])
            stamps = [row[k] for k in ("grab_started_ns","frame_created_ns","received_ns",
                                       "decision_ns","published_ns")]
            self.assertEqual([prev, *stamps], sorted([prev, *stamps]))
            self.assertIsNone(row["client_render_ns"])
            prev = stamps[-1]
        self.assertLessEqual(prev, report["ended_ns"])
        proposed = [e for e in trace["events"] if e["event"]=="recommend_only"]
        self.assertEqual([e["purpose"] for e in proposed], ["open_scoreboard","close_scoreboard"])
        for e in proposed:
            self.assertEqual(e["proposed_ns"], trace["frames"][e["index"]]["decision_ns"])
            self.assertIsNone(e["injected_ns"])
            self.assertIsNone(e["first_visual_ack_ns"])
        restored = series.observe(manifest,self.dest/"review",req.limits,profile=self.profile)
        self.assertEqual(restored["selected"], trace["selected"])
        with self.assertRaisesRegex(Blocked,"fixture_not_evidence"):
            series.observe(manifest,self.dest/"wrong",req.limits,profile=self.profile,
                           replay=req.replay)

    def test_no_wait_without_opt_in_and_immediate_stop_on_focus_loss(self):
        self.assertFalse(capture._arm(lambda: False, time.monotonic_ns()))
        self.assertTrue(capture._arm(lambda: True, time.monotonic_ns()))
        result = capture._monitor(None, None, time.monotonic_ns()+1_000_000_000, lambda: False)
        self.assertEqual(result, "foreground_lost")

    def test_hung_grab_is_killed_by_supervisor(self):
        req = replace(self.req, limits=replace(self.req.limits, open_at=42, capture_at=43))
        r = self.run_fake(Grab([(HUD,42)]*2,stall=True), req=req)
        self.assertEqual(r["stop"], "frame_timeout")
        rows = [json.loads(line) for line in (self.dest/"diagnostic.jsonl").read_bytes().splitlines()]
        self.assertEqual([row["index"] for row in rows], [0,1])
        self.assertEqual(rows[1]["events"][-1]["event"], "recommend_only")
        self.assertIsNone(rows[1]["events"][-1]["injected_ns"])
        self.assertTrue(r["hard_stop_requested"])
        self.assertFalse(r["series_committed"])
        self.assertLess(r["ended_ns"], r["cutoff_ns"])

    def test_overall_hard_stop_during_blocked_probe(self):
        req = replace(self.req, limits=replace(self.req.limits,total_ms=700))
        r = self.run_fake(Grab(),probe=Probe("hang"),req=req)
        self.assertEqual(r["stop"],"hard_timeout")
        self.assertTrue(r["hard_stop_requested"])
        self.assertEqual(r["cutoff_ns"]-r["stop_at_ns"], capture.REAP_MS*capture.MS)
        self.assertEqual(r["worker_within_budget"], r["ended_ns"] <= r["cutoff_ns"])
        self.assertFalse(r["series_committed"])

    def test_lost_foreground_before_and_after_classification(self):
        for phase in ("loss","after","shift"):
            with self.subTest(phase=phase):
                self.dest = self.dest.parent/phase
                r = self.run_fake(Grab([(HUD,42)]),probe=Probe(phase))
                self.assertEqual(r["stop"],"window_changed" if phase=="shift" else "foreground_lost")
                self.assertFalse(list(self.dest.glob("*.png")))
                self.assertFalse(r["series_committed"])

    def test_reversal_and_eof_never_publish_terminal(self):
        for steps, reason in (([(HUD,43),(HUD,42)],"clock_reversal"),
                              ([(HUD,42)]*2,"eof_without_terminal")):
            with self.subTest(reason=reason):
                self.dest = self.dest.parent/reason
                r = self.run_fake(Grab(steps))
                self.assertEqual(r["stop"],reason)
                self.assertFalse(r["series_committed"])

    def test_stale_queue_entry_discarded_before_pixels_are_written(self):
        self.dest.mkdir()
        c = capture.Capture(self.req,self.dest,window.Monotonic(),lambda _:None,
                            (Probe(),Grab([(HUD,42)])))
        original = c.source.take
        def buffered(until):
            frame = original(until)
            # Simulate a source handing off a queued 1s-old image in a fresh envelope.
            c.source.grab_started_ns -= 1_000_000_000
            c.source.frame_created_ns -= 1_000_000_000
            return frame
        c.source.take = buffered
        with self.assertRaisesRegex(Blocked,"stale_frame"):
            c.take(5000)
        self.assertFalse(list(self.dest.iterdir()))

    def test_replay_id_and_family_changes(self):
        req = replace(self.req,expected_scope="sha256:"+"d"*64)
        r = self.run_fake(Grab(),req=req)
        self.assertEqual(r["stop"],"scope_changed")
        self.dest = self.dest.parent/"switched"
        r = self.run_fake(Grab([(HUD,42)],changed=self.req.replay))
        self.assertEqual(r["stop"],"scope_changed")
        self.assertFalse(r["series_committed"])
        self.assertFalse(list(self.dest.glob("*.png")))

    def test_bounded_partial_series_does_not_assert_completion(self):
        req = replace(self.req,limits=replace(self.req.limits,frames=2))
        r = self.run_fake(Grab([(HUD,42)]*2),req=req)
        self.assertEqual(r["stop"],"frame_limit")
        self.assertTrue(r["series_committed"])
        self.assertEqual(json.loads((self.dest/"trace.json").read_bytes())["selected"],{})
        with self.assertRaisesRegex(Blocked,"new_directory_required"):
            capture.supervise(req,self.dest,injected=(Probe(),Grab()))

    def test_cli_wires_explicit_pins_without_live_backend(self):
        argv = ["capture-only",str(self.dest),"--pid","12","--created-filetime","123456",
                "--hwnd","0x13","--rect","-640","0","0","360","--profile",str(self.profile),
                "--replay",str(self.req.replay),"--interval-ms","145","--max-frames","2"]
        supervisor = capture.supervise
        def test_only(req,directory):
            return supervisor(req,directory,injected=(Probe(),Grab([(HUD,42)]*2)))
        with patch.object(capture,"supervise",side_effect=test_only), redirect_stdout(io.StringIO()):
            self.assertEqual(main(argv),0)
        self.assertEqual(series.Series(self.dest/"series.json").pin.hwnd,19)
        if sys.platform != "win32":
            with self.assertRaisesRegex(Blocked,"windows_required"):
                supervisor(self.req,self.dest.parent/"no-windows")

    def test_legacy_capture_api_is_never_invoked(self):
        from PIL import ImageGrab
        def unsupported(**kwargs):
            self.fail("no window argument, must never invoke a desktop grab")
        with patch.object(ImageGrab,"grab",unsupported), patch.object(window.sys,"platform","win32"):
            with self.assertRaisesRegex(Blocked,"window_capture_unsupported"):
                window._grab(window=19)

    def test_reject_invalid_geometry_and_pins_before_grab(self):
        for kw in (dict(hwnd=0),dict(pid=True),dict(created=-1),dict(rect=(0,0,10000,400)),
                   dict(interval_ms=0),dict(expected_scope="unverified"),dict(arm_ms=8500)):
            with self.subTest(kw=kw), self.assertRaises(Blocked):
                replace(self.req,**kw).check()


if __name__ == "__main__":
    unittest.main()
