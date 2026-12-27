"""Window-only XWD acquisition and verifiable import of existing 1x traces.

This module never starts a replay, focuses a desktop, or sends input. An
authorized local engine adapter must supply a pre-verified isolated X11 window.
"""
from __future__ import annotations

import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import tempfile
import time
import zlib

from vg.tools import wine_practice_control as practice
from vg.core.display_values import parse_display_evidence


FRAME_BYTES = 1280 * 720 * 4
RAW_MAX = FRAME_BYTES + 65536
FILE_MAX = RAW_MAX + 65536
HASH = re.compile(r"[a-f0-9]{64}")
HANDLE = re.compile(r"0x[0-9a-f]{1,8}")


class Blocked(ValueError):
    """Only fixed reason codes go into shareable reports."""

    def __init__(self, code):
        self.code = code
        super().__init__(code)


def need(ok, code):
    if not ok:
        raise Blocked(code)


def uint(n, maximum=2**63-1):
    return type(n) is int and 0 <= n <= maximum


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encode(doc):
    return (json.dumps(doc, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode()


def fresh(path, data):
    """Create-only publication. Never follow or replace another record."""
    fd, name = tempfile.mkstemp(prefix=".work-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(name, path)
        sync_dir(path.parent)
    finally:
        Path(name).unlink(missing_ok=True)


def refresh(path, data):
    """Atomic replacement reserved for ephemeral heartbeat status, never evidence."""
    need(path.name in ("watchdog.json", "worker.json", "host-alive.json")
         and not path.is_symlink(), "pulse_path")
    fd, name = tempfile.mkstemp(prefix=".beat-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def sync_dir(path):
    if os.name == "posix":
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def payload(path, cap=128*1024):
    path = Path(path)
    need(not path.is_symlink() and path.is_file(), "missing_or_linked_file")
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    with os.fdopen(fd, "rb") as stream:
        before = os.fstat(fd)
        need(0 < before.st_size <= cap, "file_size")
        data = stream.read(cap + 1)
        after = os.fstat(fd)
    need(before.st_size == len(data) == after.st_size and
         before.st_mtime_ns == after.st_mtime_ns and path.lstat().st_ino == before.st_ino,
         "file_changed")
    return data


def document(path, expected=None):
    data = payload(path)
    need(expected is None or sha(data) == expected, "receipt_digest")
    return parse_display_evidence(data)


def read_xwd(data):
    """Original Wine/Xvfb TrueColor 1280×720, little-endian BGRX, never a desktop fallback."""
    from PIL import Image
    need(isinstance(data, bytes) and 100 <= len(data) <= FILE_MAX, "xwd_size")
    compressed = data.startswith(b"\x1f\x8b")
    if compressed:
        try:
            with gzip.GzipFile(fileobj=io.BytesIO(data)) as stream:
                raw = stream.read(RAW_MAX + 1)
        except (EOFError, OSError, zlib.error) as error:
            raise Blocked("invalid_gzip") from error
    else:
        raw = data
    need(100 <= len(raw) <= RAW_MAX, "xwd_unpack")
    header = struct.unpack(">25I", raw[:100])
    offset = header[0] + 12*header[19]
    need(100 <= header[0] <= offset <= 65536 and header[1:6] == (7, 2, 24, 1280, 720)
         and header[6:8] == (0, 0) and header[11:13] == (32, 5120)
         and header[14:17] == (0xff0000, 0xff00, 0xff) and
         len(raw) == offset + FRAME_BYTES, "xwd_geometry")
    image = Image.frombytes("RGB", (1280, 720), raw[offset:], "raw", "BGRX")
    need(len(set(image.convert("L").getextrema())) > 1, "blank_image")
    return raw, image


def row4(line):
    """Legacy 1x samples.tsv: sequence, elapsed seconds, free KiB, wall receipt ms."""
    tokens = line.split()
    need(len(tokens) == 4 and all(re.fullmatch("[0-9]{1,19}", s) for s in tokens),
         "bad_sample_ledger")
    index, seconds, kib, utc_ms = map(int, tokens)
    need(1 <= index < 10**8 and 0 <= seconds <= 2100 and kib > 0 and
         0 < utc_ms < 2**63, "bad_sample_fields")
    return index, seconds, kib, utc_ms


def ledger(data):
    """Read in acquisition order, never sort a jump or a duplicate away."""
    lines = data.decode("ascii").splitlines()
    need(0 < len(lines) <= 10000, "sample_count")
    rows = [row4(line) for line in lines]
    need(all(b[0] == a[0]+1 and b[1] >= a[1] and b[3] > a[3]
             for a, b in zip(rows, rows[1:])), "sample_order")
    return rows


def pin_window(pin):
    need(type(pin) is dict and set(pin) == {
        "pid", "top", "child", "focus", "class", "top_size", "child_size", "visible"
    }, "window_contract")
    need(uint(pin["pid"], 2**31-1) and pin["pid"] > 0 and
         all(isinstance(pin[k], str) and HANDLE.fullmatch(pin[k]) and
             hex(int(pin[k], 16)) == pin[k] and int(pin[k], 16)
             for k in ("top", "child")) and pin["top"] != pin["child"], "window_id")
    need(pin["top"] == pin["focus"] and pin["class"] == "vainglory.exe"
         and pin["top_size"] == [1282, 722] and pin["child_size"] == [1280, 720]
         and all(type(v) is int for v in pin["top_size"]+pin["child_size"])
         and pin["visible"] is True, "unfocused_or_wrong_window")
    return pin


def keep_sample(parent, number, data, digest, row):
    """Retain the received file and original raw pixels. Reuse the #55 XWD validator."""
    need(row[0] == number and sha(data) == digest, "xwd_hash_or_index")
    raw, image = read_xwd(data)
    folder = parent / f"{number:06d}"
    folder.mkdir(mode=0o700)
    base = f"sample-{number:03d}.xwd"
    if raw != data:
        fresh(folder/(base+".gz"), data)
    fresh(folder/base, raw)
    need(practice.read_sample(folder, base, sha(raw)) == number, "xwd_readback")
    return dict(index=number, elapsed=row[1], available_kib=row[2],
                receipt_ms=row[3], received_sha256=digest,
                xwd_sha256=sha(raw), pixel_sha256=sha(image.tobytes()),
                compressed=raw != data)


def recovered_image(parent, rec):
    folder = parent / f"{rec['index']:06d}"
    name = f"sample-{rec['index']:03d}.xwd"
    need(not folder.is_symlink(), "linked_frame")
    raw = payload(folder/name, RAW_MAX)
    need(sha(raw) == rec["xwd_sha256"], "xwd_readback")
    if rec["compressed"]:
        source = payload(folder/(name+".gz"), FILE_MAX)
        need(sha(source) == rec["received_sha256"] and read_xwd(source)[0] == raw,
             "gzip_readback")
    else:
        need(rec["xwd_sha256"] == rec["received_sha256"], "source_readback")
    image = read_xwd(raw)[1]
    need(sha(image.tobytes()) == rec["pixel_sha256"], "pixel_readback")
    return image


def read_hud(image):
    """Dual-clock HUD layout. An unreadable side stays null, never copied from the other side."""
    from vg.tools.screen_trace_check import read_clock
    return read_clock(image, (620, 27, 653, 40)), read_clock(image, (329, 682, 362, 698))


def png_bytes(image):
    data = io.BytesIO()
    image.save(data, "PNG")
    return data.getvalue()


def _x11(tool, *args, timeout, display):
    """Only stock local commands, default security policy; no shell and no root capture."""
    need(tool in ("xprop", "xwininfo", "xdotool", "xwd"), "unexpected_tool")
    need(re.fullmatch(r":[0-9]{1,5}(?:\.0)?", display or ""), "local_display_only")
    executable = Path("/usr/bin") / tool
    need(executable.is_file() and os.access(executable, os.X_OK), "missing_local_x11_tool")
    env = {"PATH": "/usr/bin:/bin", "LC_ALL": "C", "DISPLAY": display}
    if "XAUTHORITY" in os.environ:
        env["XAUTHORITY"] = os.environ["XAUTHORITY"]
    result = subprocess.run([str(executable), *args], stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            timeout=timeout, env=env)
    need(result.returncode == 0, "window_read_failed")
    return result.stdout


def verify_window(pin, *, display, permit, query=_x11):
    """Inspect only the pinned game window. Return a guarded read operation."""
    pin_window(pin)
    need(re.fullmatch(r":[0-9]{1,5}(?:\.0)?", display or ""), "local_display_only")

    def read(program, *args):
        remaining = permit()
        need(type(remaining) in (int, float) and 0 < remaining <= 1800, "capture_deadline")
        return query(program, *args, timeout=min(remaining, 2.0), display=display)

    prop = read("xprop", "-id", pin["top"], "WM_CLASS", "_NET_WM_PID").decode("ascii")
    name = re.search(r'^WM_CLASS\(STRING\) = "vainglory\.exe", "vainglory\.exe"$',
                     prop, re.I | re.M)
    pid = re.search(r"^_NET_WM_PID\(CARDINAL\) = ([0-9]+)$", prop, re.M)
    need(name and pid and int(pid[1]) == pin["pid"], "window_process")
    for wid, size in ((pin["top"], pin["top_size"]), (pin["child"], pin["child_size"])):
        info = read("xwininfo", "-id", wid, "-stats", "-tree").decode("ascii", "replace")
        need("Map State: IsViewable" in info and
             re.search(r"^\s*Width:\s+" + str(size[0]) + r"\s*$", info, re.M) and
             re.search(r"^\s*Height:\s+" + str(size[1]) + r"\s*$", info, re.M),
             "window_viewability")
        if wid == pin["child"]:
            need(re.search(r"Parent window id:\s+"+re.escape(pin["top"])+r"\b", info),
                 "window_parent")
    focus = read("xdotool", "getwindowfocus", "-f").strip()
    need(focus.isdigit() and int(focus) == int(pin["top"], 16), "focus_changed")

    return read


def window_xwd(pin, *, display, permit, query=_x11):
    """Host-side adapter. permit() must validate the live lease on EVERY call.

    The attached engine owns process, display and focus. Never change them.
    No credentials, generic shell, keyboard, pointer or client entry point here.
    """
    read = verify_window(pin, display=display, permit=permit, query=query)
    started = time.monotonic_ns()
    raw = read("xwd", "-silent", "-id", pin["child"])
    ended = time.monotonic_ns()
    received = time.time_ns() // 1_000_000
    verify_window(pin, display=display, permit=permit, query=query)
    permit()
    read_xwd(raw)
    return raw, dict(start_ns=started, end_ns=ended, receipt_ms=received,
                     before=pin.copy(), after=pin.copy(), raw_sha256=sha(raw))
