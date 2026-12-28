"""Read existing screen_ingest PNG series. Publish advisory traces and opt-in receipts."""
from __future__ import annotations

from io import BytesIO
import math
from pathlib import Path
import re
import struct
import time

from PIL import Image

from vg.core.display_values import parse_display_evidence
from vg.core.replay_output import ReportInputs, validate_report_outputs
from vg.tools import screen_validation as sv
from vg.tools.native_frames import encode, fresh, need, payload, sha, uint
from .engine import BOARD, FINAL, Frame, Observer, Pin
from .vision import Templates, StockReader

LEGACY = "vg.window-sample-series.v1"
EXTENDED = "vg.window-observer-series.v1"


def local(path):
    path = Path(path)
    need(not str(path).startswith(("//", "\\\\")) and ".." not in path.parts
         and all(not p.is_symlink() and not p.is_junction()
                 for p in (path.absolute(), *path.absolute().parents)), "unsafe_path")
    return path


def read_png(parent, name, digest):
    need(type(name) is str and re.fullmatch("[a-zA-Z0-9_-]{1,90}[.]png", name)
         and not Path(name).is_reserved(), "unsafe_filename")
    raw = payload(local(parent/name), 24*1024*1024)
    need(sha(raw) == digest, "png_hash")
    need(len(raw) >= 33 and raw[:16] == b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR",
         "unsafe_png")
    width, height = struct.unpack(">II", raw[16:24])
    need(160 <= width <= 4096 and 90 <= height <= 2400 and width*height <= 8_400_000
         and raw[24:26] == b"\x08\x02", "unsafe_png")
    with Image.open(BytesIO(raw), formats=["PNG"]) as im:
        w, h = im.size
        need((w, h) == (width, height)
             and im.mode == "RGB" and not getattr(im, "is_animated", False)
             and "transparency" not in im.info, "unsafe_png")
        im.verify()
    with Image.open(BytesIO(raw), formats=["PNG"]) as im:
        return im.convert("RGB")


class Series:
    """A deterministic acquisition clock. Never advances on CPU time."""
    def __init__(self, manifest):
        self.path = local(manifest)
        data = payload(self.path, 2*1024*1024)
        self.digest = sha(data)
        m = parse_display_evidence(data)
        self.legacy = m["schema"] == LEGACY
        need(self.legacy or m["schema"] == EXTENDED, "unsupported_series")
        self.rows = m["samples"]
        need(m["status"] == "completed_samples" and m["accepted_for_index"] is False
             and type(self.rows) is list and 1 <= len(self.rows) <= 3600
             and m["requested_count"] == len(self.rows)
             and m["stage"] == "unclassified" and m["continuous_video_verified"] is False
             and m["capture_clock"] == "elapsed_monotonic_wall_seconds", "incomplete_series")
        self.kind = "legacy_window" if self.legacy else m["kind"]
        if self.legacy:
            need(len(self.rows) <= 120, "legacy_count")
            hwnd = generation = None
        else:
            need(self.kind in {"fixture", "retained_window"} and m["hwnd"] is not None,
                 "unknown_origin")
            hwnd, generation = m["hwnd"], m["generation"]
        self.pin = Pin(m["pid"], hwnd, generation, m["replay_scope"], tuple(self.rows[0]["size"]))
        self.pin.check()
        need(len(self.rows)*math.prod(self.pin.size) <= 1_200_000_000, "series_size")
        self.now, self.index = 0, 0

    def now_ms(self):
        return self.now

    def image(self, index):
        r = self.rows[index]
        return read_png(self.path.parent, r["filename"], r["sha256"])

    def take(self, deadline_ms):
        if self.index >= len(self.rows):
            return None
        i, pin = self.index, self.pin
        row = self.rows[i]
        stamp = row["elapsed_monotonic_seconds"]
        need(type(stamp) in (int, float) and 0 <= stamp <= 180 and math.isfinite(stamp),
             "bad_elapsed")
        at = round(stamp*1000)
        if at >= deadline_ms:
            self.now = deadline_ms
            return None
        self.now = at
        if self.legacy:
            need(set(row) == {"filename", "sha256", "size", "wall_capture_utc",
                              "elapsed_monotonic_seconds"}
                 and row["filename"] == f"sample-{i:03}.png", "legacy_sample")
        else:
            need(uint(row["index"]) and row["index"] == i, "acquisition_order")
            pin = Pin(row["pid"], row["hwnd"], row["generation"],
                      row["replay_scope"], tuple(row["size"]))
            pin.check()
            need(row["alive"] is True, "crash_or_exit")
            need(row["foreground"] is True, "foreground_lost")
            need(pin.scope == self.pin.scope, "scope_changed")
            need(pin == self.pin, "wrong_window")
        need(row["size"] == list(self.pin.size), "changed_extent")
        im = self.image(i)
        self.index += 1
        return Frame(i, pin, at, row["wall_capture_utc"], im, row["sha256"])


def open_reader(profile):
    if profile is None:
        return StockReader(), "native_replay_pixels"
    path = local(profile)
    data = payload(path, 512*1024)
    spec = parse_display_evidence(data)
    return Templates(spec, lambda name, digest: read_png(path.parent, name, digest)), sha(data)


def _receipts(series, replay, folder, report):
    """Use the same scope, exact PNG and review-only stage rules as screen_validation."""
    if report["stop"] not in {"terminal_candidate", "eof_without_terminal"}:
        return {}
    receipts = {}
    for stage, index in report["selected"].items():
        row = report["frames"][index]
        seconds = row["result_second"] if stage == FINAL else row["panel_second"]
        need(stage in (BOARD, FINAL) and row["stage"] == stage and row["decision"] == "stable"
             and uint(seconds, 5999), "unconfirmed_stage")
        source = series.path.parent / series.rows[index]["filename"]
        dest = folder / (stage+".json")
        capture = dict(captured_at_utc=row["wall_utc"], sample_index=index,
                       elapsed_monotonic_ms=row["at_ms"], pixel_sha256=row["pixel_sha256"],
                       source_series_sha256=series.digest, window_pin=report["window"],
                       reader=report["reader"], declared_window_only=True,
                       independent_review_required=True, stage_authenticated=False,
                       hud_second=row["hud_second"], playhead_second=row["playhead_second"],
                       scrubber_total=row["scrubber_total"], result_second=row["result_second"],
                       observed_record_us=None)
        series.image(index)
        receipt = sv.prepare(replay, source, stage, dest, backend="retained_window_candidate",
                             capture=capture, expected_scope=series.pin.scope,
                             expected_image_sha=row["screenshot_sha256"],
                             display_time=f"{seconds//60}:{seconds%60:02d}")
        need(sv._validate(replay, source, dest) == receipt, "receipt_readback")
        receipts[stage] = {"index": index, "sha256": sha(payload(dest))}
    return receipts


def observe(manifest, folder, limits, *, profile=None, replay=None):
    series = Series(manifest)
    folder = local(folder)
    need(not folder.exists() and folder.parent.is_dir(), "new_directory_required")
    if replay is not None:
        need(series.kind != "fixture", "fixture_not_evidence")
        replay = local(replay)
        need(sv._scope(replay) == series.pin.scope, "scope_changed")
    inputs = ReportInputs(files=[series.path] + ([local(profile)] if profile else []),
                          replays=([replay] if replay else []))
    validate_report_outputs(inputs, [folder])
    reader, reader_id = open_reader(profile)
    start = time.perf_counter_ns()
    try:
        report = Observer(series.pin, limits).run(series, series, reader)
    finally:
        if isinstance(reader, StockReader):
            reader.close()
    report.update(source=series.kind, source_series_sha256=series.digest, reader=reader_id,
                  schedule="recorded_elapsed_ms", runtime_us=(time.perf_counter_ns()-start)//1000,
                  independently_reviewed=False, source_scope_rechecked=replay is not None,
                  window_identity="pid_only" if series.legacy else "declared_per_frame")
    inputs.recheck()
    need(sha(payload(series.path, 2*1024*1024)) == series.digest, "manifest_changed")
    folder.mkdir(mode=0o700)
    report["receipts"] = _receipts(series, replay, folder, report) if replay else {}
    inputs.recheck()
    fresh(folder/"trace.json", encode(report))
    return report
