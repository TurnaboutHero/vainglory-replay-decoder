"""Private, explicit replay-screen capture receipts and review pipeline.

Never starts the game, modifies a replay slot, sends input or infers a result.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import io
import json
import re
from pathlib import Path
import sys
import time

from vg.analysis.final_screen_comparison import compare_final_screen
from vg.core.replay_output import ReportInputs, validate_report_outputs
from vg.core.stat_evidence import frame_scope
from vg.decoder_v2.completeness import load_frames
from vg.core.native_query import AuditedFrames
from vg.core.display_values import parse_display_evidence

STAGES = ("final_screen", "mid_scoreboard", "level_before", "level_after",
          "tower_before", "tower_after")
SCHEMA = "vg.screen-capture-receipt.v1"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _scope(replay: Path) -> str:
    if not replay.is_file() or not replay.name.endswith(".0.vgr"):
        raise ValueError("Select one explicit .0.vgr file")
    frames = AuditedFrames(tuple(load_frames(str(replay))))
    if not frames.query.valid:
        raise ValueError("Replay framing invalid: " + str(frames.query.reason))
    return frame_scope(frames)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _image_size(data: bytes) -> tuple[int, int]:
    from PIL import Image
    with Image.open(io.BytesIO(data)) as image:
        if image.format != "PNG":
            raise ValueError("Use a lossless PNG screenshot")
        size = image.size
        image.verify()
    return size


def _publish(inputs: ReportInputs, path: Path, payload: bytes) -> None:
    validate_report_outputs(inputs, (path,))
    with path.open("xb") as stream:
        stream.write(payload)


def _json(value: dict) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode()


def prepare(replay: Path, screenshot: Path, stage: str, output: Path, *,
            backend: str = "retained_screen", capture: dict | None = None,
            expected_scope: str | None = None, display_time: str | None = None,
            expected_image_sha: str | None = None) -> dict:
    if stage not in STAGES:
        raise ValueError("Unknown declared stage")
    if display_time is not None and not re.fullmatch(r"[0-9]+:[0-5][0-9]", display_time):
        raise ValueError("Displayed game clock must be mm:ss or omitted")
    inputs = ReportInputs(files=(screenshot,), replays=(replay,))
    data = screenshot.read_bytes()
    width, height = _image_size(data)
    if expected_image_sha is not None and _sha(data) != expected_image_sha:
        raise ValueError("Screenshot changed between capture and receipt")
    scope = _scope(replay)
    if expected_scope is not None and scope != expected_scope:
        raise ValueError("Replay changed between capture and receipt")
    receipt = {
        "schema_version": SCHEMA,
        "replay_scope": scope,
        "screenshot_sha256": _sha(data),
        "image_size": [width, height],
        "capture_stage": stage,
        "declared_display_time": display_time,
        "stage_status": "caller_declared_not_authenticated",
        "backend": backend,
        "receipt_created_at_utc": utc_now(),
        "captured_at_utc": capture.get("captured_at_utc") if capture else None,
        "capture": capture,
        "authenticated_replay": False,
        "verified_video_frame": False,
        "verified_server_tick": False,
        "accepted_for_index": False,
    }
    _publish(inputs, output, _json(receipt))
    return receipt


def _validate(replay: Path, screenshot: Path, receipt_file: Path):
    receipt = parse_display_evidence(receipt_file.read_bytes())
    if not isinstance(receipt, dict) or receipt.get("schema_version") != SCHEMA:
        raise ValueError("Unknown capture receipt schema")
    if receipt.get("capture_stage") not in STAGES:
        raise ValueError("Unknown declared stage")
    data = screenshot.read_bytes()
    if receipt.get("screenshot_sha256") != _sha(data):
        raise ValueError("Screenshot differs from receipt")
    if receipt.get("image_size") != list(_image_size(data)):
        raise ValueError("Screenshot image size differs from receipt")
    if receipt.get("replay_scope") != _scope(replay):
        raise ValueError("Replay differs from receipt")
    return receipt


def _grid_cells(grid: dict, size: list[int]) -> dict:
    """A calibration is tied to exact image dimensions, not guessed from gameplay."""
    if not isinstance(grid, dict) or grid.get("schema_version") != "vg.screen-kda-grid.v1":
        raise ValueError("Unknown KDA calibration schema")
    if grid.get("image_size") != size or type(grid.get("rows")) is not int or grid["rows"] not in (3, 5):
        raise ValueError("KDA grid image size or row count differs")
    width, height = size
    cells = {}
    for side in ("left", "right"):
        config = grid.get(side)
        if not isinstance(config, dict):
            raise ValueError("Missing KDA side calibration")
        box, step = config.get("first_box"), config.get("row_step")
        if (not isinstance(box, list) or len(box) != 4 or
                not all(type(x) is int for x in box) or type(step) is not int):
            raise ValueError("Grid box and row step must be integer pixels")
        x0, y0, x1, y1 = box
        if not 0 <= x0 < x1 <= width or not 0 <= y0 < y1 <= height or step < y1-y0:
            raise ValueError("Grid box outside image or overlapping rows")
        if side == "left" and x1 > width / 2 or side == "right" and x0 < width / 2:
            raise ValueError("Grid box is on wrong screen side")
        cells[side] = [(x0,y0+i*step,x1,y1+i*step) for i in range(grid["rows"])]
        if cells[side][-1][3] > height:
            raise ValueError("Last grid cell outside image")
    return cells


def _grid_ocr(screenshot: Path, grid: dict, size: list[int], reader) -> dict:
    from PIL import Image
    import numpy as np
    cells = _grid_cells(grid, size)
    result = {}
    with Image.open(screenshot) as source:
        rgb = source.convert("RGB")
        for side, boxes in cells.items():
            result[side] = []
            for row, box in enumerate(boxes):
                crop = rgb.crop(box)
                crop = crop.resize((crop.width*2,crop.height*2))
                raw = reader.readtext(np.asarray(crop), allowlist="0123456789/", detail=0, paragraph=False)
                # Any fragmented, noisy or ambiguous cell is withheld; never concatenate tokens.
                matches = [text for text in raw if re.fullmatch(r"\d+/\d+/\d+", text)]
                triple = tuple(int(x) for x in matches[0].split("/")) if len(matches)==1 and len(raw)==1 else (None,None,None)
                result[side].append({"grid_row": row, "kills": triple[0], "deaths": triple[1],
                                     "assists": triple[2], "status": "candidate" if triple[0] is not None else "withheld"})
    return result


def ocr_candidate(replay: Path, screenshot: Path, receipt_file: Path, output: Path,
                  language: str = "ko", *, reader_factory=None, grid_file: Path | None = None) -> dict:
    """OCR remains unjoined data. No downloading models, no actor-ID guesses."""
    inputs = ReportInputs(files=(screenshot, receipt_file) + ((grid_file,) if grid_file else ()), replays=(replay,))
    receipt = _validate(replay, screenshot, receipt_file)
    grid = parse_display_evidence(grid_file.read_bytes()) if grid_file else None
    if grid_file:
        _grid_cells(grid, receipt["image_size"])
    if reader_factory is None:
        import easyocr
        reader_factory = easyocr.Reader
    langs = ["en"] if language == "en" or grid_file else [language, "en"]
    reader = reader_factory(langs, gpu=False, verbose=False, download_enabled=False)
    if grid_file:
        parsed = _grid_ocr(screenshot, grid, receipt["image_size"], reader)
    else:
        from vg.ocr.tournament_ocr import _tokenize, _parse_image
        tokens = _tokenize(reader.readtext(str(screenshot)))
        parsed = _parse_image(tokens, *receipt["image_size"])
    report = {"schema_version": "vg.screen-ocr-candidate.v1", "capture": receipt,
              "review_required": True, "authenticated": False,
              "accepted_for_index": False, "parsed": parsed,
              "method": "calibrated_kda_cells" if grid_file else "whole_image_ocr"}
    if grid_file:
        report["grid"] = grid
    _publish(inputs, output, _json(report))
    return report


def _audit_ocr(ocr: dict, receipt: dict, manual: dict) -> dict:
    """Compare KDA multisets by screen side, never by inferred player identity."""
    if not isinstance(ocr, dict) or ocr.get("schema_version") != "vg.screen-ocr-candidate.v1" or ocr.get("capture") != receipt:
        raise ValueError("OCR candidate belongs to a different receipt")
    parsed = ocr["parsed"]
    def triple(row):
        values = tuple(row.get(key) for key in ("kills", "deaths", "assists"))
        return values if all(type(x) is int and x >= 0 for x in values) else None
    result = {}
    for side, color in (("left", "blue"), ("right", "orange")):
        expected_rows = [row for row in manual["players"] if row["screen_side"] == color]
        expected = Counter(triple(row) for row in expected_rows)
        candidates = [triple(row) for row in parsed[side]]
        actual = Counter(value for value in candidates if value is not None)
        matched = sum((expected & actual).values())
        result[color] = {"expected_rows": len(expected_rows), "complete_ocr_rows": sum(actual.values()),
                         "matched_rows": matched, "unmatched_candidate_rows": sum((actual-expected).values()),
                         "missing_expected_rows": sum((expected-actual).values()),
                         "incomplete_ocr_rows": candidates.count(None)}
    return {"scope": "screen_side_kda_multiset_only", "player_identity_verified": False,
            "accepted_for_index": False, "sides": result}


def compare(replay: Path, screenshot: Path, receipt_file: Path, observation: Path,
            output: Path, ocr_file: Path | None = None) -> dict:
    files = (screenshot, receipt_file, observation) + ((ocr_file,) if ocr_file else ())
    inputs = ReportInputs(files=files, replays=(replay,))
    receipt = _validate(replay, screenshot, receipt_file)
    if receipt["capture_stage"] != "final_screen":
        raise ValueError("Only final-screen receipts use the EOF comparator")
    manual = parse_display_evidence(observation.read_bytes())
    if not isinstance(manual, dict) or manual.get("capture_stage") != receipt["capture_stage"]:
        raise ValueError("Observation stage differs from receipt")
    if receipt.get("declared_display_time") is not None and manual.get("duration_display") != receipt["declared_display_time"]:
        raise ValueError("Observation clock differs from declared capture clock")
    result = compare_final_screen(str(replay), str(observation), str(screenshot))
    report = {"schema_version": "vg.screen-validation-bundle.v1",
              "capture": receipt,
              "review_status": "caller_asserted_manual_visual",
              "accepted_for_index": False,
              "comparison": result}
    if ocr_file is not None:
        report["ocr_review"] = _audit_ocr(parse_display_evidence(ocr_file.read_bytes()), receipt, manual)
    _publish(inputs, output, _json(report))
    return report


def _foreground(pid: int) -> int:
    """Return the exact foreground game window; fail closed on lock/switch."""
    import ctypes
    from ctypes import wintypes as w
    user = ctypes.WinDLL("user32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    # Do not acquire input or change desktop. A non-Default input desktop is unsafe.
    user.OpenInputDesktop.argtypes = [w.DWORD, w.BOOL, w.DWORD]
    user.OpenInputDesktop.restype = w.HANDLE
    user.GetUserObjectInformationW.argtypes = [w.HANDLE, ctypes.c_int, w.LPVOID, w.DWORD, ctypes.POINTER(w.DWORD)]
    user.CloseDesktop.argtypes = [w.HANDLE]
    handle = user.OpenInputDesktop(0, False, 0x0001)
    if not handle:
        raise RuntimeError("No readable input desktop")
    try:
        name = ctypes.create_unicode_buffer(256)
        needed = w.DWORD()
        if not user.GetUserObjectInformationW(handle, 2, ctypes.byref(name), ctypes.sizeof(name), ctypes.byref(needed)) or name.value != "Default":
            raise RuntimeError("Input desktop is not Default")
    finally:
        user.CloseDesktop(handle)
    user.GetForegroundWindow.restype = w.HWND
    user.GetWindowThreadProcessId.argtypes = [w.HWND, ctypes.POINTER(w.DWORD)]
    user.IsIconic.argtypes = [w.HWND]
    hwnd = user.GetForegroundWindow()
    actual = w.DWORD()
    if not hwnd or user.IsIconic(hwnd) or not user.GetWindowThreadProcessId(hwnd, ctypes.byref(actual)) or actual.value != pid:
        raise RuntimeError("Explicit game PID is not the foreground window")
    kernel.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
    kernel.OpenProcess.restype = w.HANDLE
    kernel.QueryFullProcessImageNameW.argtypes = [w.HANDLE, w.DWORD, w.LPWSTR, ctypes.POINTER(w.DWORD)]
    kernel.CloseHandle.argtypes = [w.HANDLE]
    process = kernel.OpenProcess(0x1000, False, pid)
    if not process:
        raise RuntimeError("Cannot read foreground executable identity")
    try:
        path = ctypes.create_unicode_buffer(32768)
        length = w.DWORD(len(path))
        if not kernel.QueryFullProcessImageNameW(process, 0, path, ctypes.byref(length)):
            raise RuntimeError("Cannot resolve executable identity")
        if Path(path.value).name.lower() not in {"vainglory.exe", "vainglory-laa.exe"}:
            raise RuntimeError("Foreground executable is not permitted game client")
    finally:
        kernel.CloseHandle(process)
    return int(hwnd)


def capture_windows(replay: Path, pid: int, screenshot: Path, receipt: Path,
                    stage: str, delay: float = 3, display_time: str | None = None) -> dict:
    if sys.platform != "win32":
        raise RuntimeError("Native capture adapter requires Windows")
    if not 0 <= delay <= 30 or stage not in STAGES or pid <= 0:
        raise ValueError("Invalid capture argument")
    inputs = ReportInputs(replays=(replay,))
    validate_report_outputs(inputs, (screenshot, receipt))
    if screenshot.exists() or receipt.exists():
        raise FileExistsError("Use new output paths")
    scope_before = _scope(replay)
    time.sleep(delay)
    hwnd = _foreground(pid)
    from PIL import ImageGrab
    # Window-only mode, never a desktop crop that could include other apps.
    img = ImageGrab.grab(window=hwnd)
    if _foreground(pid) != hwnd:
        raise RuntimeError("Foreground switched during capture")
    if img.convert("RGB").getbbox() is None:
        raise RuntimeError("Empty/black capture")
    stream = io.BytesIO()
    img.save(stream, format="PNG")
    capture = {"pid": pid, "window_handle": hwnd,
               "captured_at_utc": utc_now(), "foreground_checked": True}
    if _scope(replay) != scope_before:
        raise ValueError("Replay changed during capture")
    _publish(inputs, screenshot, stream.getvalue())
    return prepare(replay, screenshot, stage, receipt, backend="windows_window_only",
                   capture=capture, expected_scope=scope_before, display_time=display_time,
                   expected_image_sha=_sha(stream.getvalue()))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("prepare", "capture-windows", "ocr", "compare"):
        cmd = commands.add_parser(name)
        cmd.add_argument("replay", type=Path)
        cmd.add_argument("--screenshot", required=True, type=Path)
        cmd.add_argument("--receipt", required=True, type=Path)
        if name in ("prepare", "capture-windows"):
            cmd.add_argument("--stage", choices=STAGES, required=True)
            cmd.add_argument("--display-time", help="Manually observed game clock mm:ss; not a recording timestamp")
        if name == "capture-windows":
            cmd.add_argument("--pid", required=True, type=int)
            cmd.add_argument("--delay", type=float, default=3)
        if name in ("ocr", "compare"):
            cmd.add_argument("-o", "--output", required=True, type=Path)
        if name == "ocr":
            cmd.add_argument("--language", choices=("ko", "en", "ja", "ch_sim", "ch_tra"), default="ko")
            cmd.add_argument("--kda-grid", type=Path, help="Optional explicitly calibrated KDA pixel grid JSON")
        if name == "compare":
            cmd.add_argument("--observation", required=True, type=Path)
            cmd.add_argument("--ocr-candidate", type=Path)
    a = parser.parse_args(argv)
    try:
        if a.command == "prepare":
            prepare(a.replay, a.screenshot, a.stage, a.receipt, display_time=a.display_time)
        elif a.command == "capture-windows":
            capture_windows(a.replay, a.pid, a.screenshot, a.receipt, a.stage, a.delay, a.display_time)
        elif a.command == "ocr":
            ocr_candidate(a.replay, a.screenshot, a.receipt, a.output, a.language, grid_file=a.kda_grid)
        else:
            result = compare(a.replay, a.screenshot, a.receipt, a.observation, a.output, a.ocr_candidate)["comparison"]
            print(json.dumps({k: result.get(k) for k in ("comparison_status", "matched_fields",
                "mismatched_fields", "unavailable_fields", "not_observed_fields")}))
            return 0 if result["comparison_status"] == "matched" else 1
    except (ValueError, OSError, RuntimeError, ImportError, KeyError, TypeError) as exc:
        print(f"screen validation: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
