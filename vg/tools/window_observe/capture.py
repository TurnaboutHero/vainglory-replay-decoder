"""One explicit foreground window, one supervised child, zero input operations."""
from __future__ import annotations

import argparse
from dataclasses import dataclass, replace
import multiprocessing as mp
from multiprocessing.connection import wait
from pathlib import Path
import struct
import sys
import threading
import time
import uuid

from vg.core.display_values import parse_display_evidence
from vg.core.replay_input import numbered_sections
from vg.tools import screen_validation as sv
from vg.tools.native_frames import Blocked, encode, fresh, need, payload, sha, uint
from . import window
from .engine import Limits, Observer, Pin, SCOPE
from .series import EXTENDED, local, open_reader

MS = 1_000_000
WIRE = struct.Struct(">Q")
FOCUS_POLL = .025  # at most half the minimum requested observation interval
REAP_MS = 25       # reserve one monitor cycle inside the requested lifetime


def add_capture_arguments(sub):
    p = sub.add_parser("capture-only", help="Windows only, already open foreground game, no input",
                       allow_abbrev=False)
    p.add_argument("new_directory", type=Path, help="new local private output folder")
    p.add_argument("--pid", required=True, type=int)
    p.add_argument("--created-filetime", required=True, type=int,
                   help="exact process creation FILETIME ticks (100 ns)")
    p.add_argument("--hwnd", required=True, type=lambda s: int(s, 0))
    p.add_argument("--rect", required=True, type=int, nargs=4, metavar=("L", "T", "R", "B"))
    p.add_argument("--profile", required=True, type=Path, help="calibrated local window ROI profile")
    p.add_argument("--replay", required=True, type=Path, help="local source .0.vgr for hashing only")
    p.add_argument("--expected-scope", help="optional independent sha256:... replay pin")
    p.add_argument("--interval-ms", required=True, type=int)
    p.add_argument("--limit-ms", type=int, default=30_000, help="whole worker lifetime, including startup")
    p.add_argument("--max-frames", type=int, default=1200)
    p.add_argument("--arm-ms", type=int, default=0,
                   help="optional bounded wait for user to foreground the pinned window")
    p.add_argument("--open-at", type=int, help="advice only, displayed seconds")
    p.add_argument("--capture-at", type=int, help="candidate only, displayed seconds")


@dataclass(frozen=True)
class Request:
    pid: int
    created: int
    hwnd: int
    rect: tuple
    profile: Path
    replay: Path
    interval_ms: int
    limits: Limits
    expected_scope: str | None = None
    arm_ms: int = 0

    def check(self):
        self.limits.check()
        need(uint(self.arm_ms, 15_000) and self.arm_ms+REAP_MS < self.limits.total_ms,
             "bad_arm_time")
        need(uint(self.interval_ms, 1000) and self.interval_ms >= 50, "interval")
        need(all(type(v) is int and -(2**31) <= v < 2**31 for v in self.rect)
             and len(self.rect) == 4, "window_rect")
        l, t, r, b = self.rect
        need(160 <= r-l <= 4096 and 90 <= b-t <= 2400 and (r-l)*(b-t) <= 8_400_000,
             "window_rect")
        need(self.hwnd and self.created and (self.expected_scope is None or
             SCOPE.fullmatch(self.expected_scope)), "window_or_scope")
        Pin(self.pid, self.hwnd, self.created, self.expected_scope or "sha256:"+"0"*64,
            (r-l, b-t)).check()


def capture_command(args):
    req = Request(args.pid, args.created_filetime, args.hwnd, tuple(args.rect),
                  args.profile, args.replay, args.interval_ms,
                  Limits(total_ms=args.limit_ms, frames=args.max_frames,
                         open_at=args.open_at, capture_at=args.capture_at), args.expected_scope,
                  args.arm_ms)
    return supervise(req, args.new_directory)


def _identity(first):
    """Cheap per-sample family check. The whole ordered scope is hashed at both ends."""
    result = []
    for i, (number, path) in enumerate(numbered_sections(first)):
        need(number == i and path.is_file() and not path.is_symlink(), "scope_changed")
        stat = path.stat()
        result.append((path.name, stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns,
                       stat.st_ctime_ns))
    need(result, "scope_changed")
    return result


class Capture:
    """The handoff has capacity one. Nothing is published by the grab callback."""
    def __init__(self, req, folder, clock, arm, backend):
        self.req, self.folder, self.clock, self.arm = req, folder, clock, arm
        self.probe, self.grab = backend
        self.pending, self.samples = None, []
        self.reader, self.reader_id = open_reader(req.profile)
        self.identity = _identity(req.replay)
        scope = sv._scope(req.replay)
        need(req.expected_scope in (None, scope), "scope_changed")
        self.pin = Pin(req.pid, req.hwnd, req.created, scope, self.reader.size)
        self.pin.check()
        self.source = window.WindowSource(self.pin, clock, threading.Event(), self.receive,
                                          interval_ms=req.interval_ms, probe=self.check_window,
                                          grab=self.acquire)

    def check_window(self, pin):
        parent = mp.parent_process()
        need(parent is None or parent.is_alive(), "owner_gone")
        need(pin == self.pin and self.probe(pin) == self.req.rect, "window_changed")
        return self.req.rect

    def acquire(self, *, window):
        need(window == self.pin.hwnd, "wrong_window")
        self.arm(min(self.until, time.monotonic_ns()+self.req.limits.max_age_ms*MS))
        return self.grab(window=window)

    def receive(self, frame, data):
        need(self.pending is None and frame.window == self.pin, "mixed_frame")
        self.pending = (frame, data)

    def take(self, deadline_ms):
        self.until = self.clock.epoch+deadline_ms*MS
        need(_identity(self.req.replay) == self.identity, "scope_changed")
        self.arm(min(self.until, time.monotonic_ns()+self.req.limits.max_gap_ms*MS))
        try:
            frame = self.source.take(deadline_ms)
        except EOFError:
            return None
        self.received_ns = time.monotonic_ns()
        need(self.pending is not None and frame is self.pending[0], "mixed_frame")
        began, created = self.source.grab_started_ns, self.source.frame_created_ns
        need(began <= created <= self.received_ns, "timestamp_order")
        need(self.received_ns-began <= self.req.limits.max_age_ms*MS, "stale_frame")
        return frame

    def inspect(self, image):
        reading = self.reader.inspect(image)
        need(_identity(self.req.replay) == self.identity, "scope_changed")
        self.check_window(self.pin)
        return reading

    def decided(self, frame, row):
        decided = time.monotonic_ns()
        started = self.source.grab_started_ns
        need(self.received_ns <= decided, "timestamp_order")
        need(decided-started <= self.req.limits.max_age_ms*MS, "stale_reading")
        need(decided < self.until, "deadline")
        bound, data = self.pending
        need(frame is bound and frame.index == len(self.samples)
             and sha(data) == frame.png_sha256, "mixed_frame")
        # Bound persistence as well. No new grab before this frame is consumed.
        self.arm(min(self.until, decided+self.req.limits.max_gap_ms*MS))
        name = f"sample-{frame.index:04d}.png"
        need(len(data) <= 24*1024*1024, "png_too_large")
        fresh(self.folder/name, data)
        need(sha(payload(self.folder/name, 24*1024*1024)) == frame.png_sha256, "png_readback")
        timing = dict(grab_started_ns=started, frame_created_ns=self.source.frame_created_ns,
                      received_ns=self.received_ns, decision_ns=decided,
                      published_ns=time.monotonic_ns(), client_render_ns=None)
        row.update(timing)
        self.samples.append(dict(index=frame.index, filename=name, sha256=frame.png_sha256,
            wall_capture_utc=frame.wall_utc, elapsed_monotonic_seconds=frame.at_ms/1000,
            foreground=True, alive=True, pid=self.pin.pid, hwnd=self.pin.hwnd,
            generation=self.pin.generation, replay_scope=self.pin.scope,
            size=list(self.pin.size), **timing))
        events = self.observer.events[self.event_count:]
        self.event_count += len(events)
        for event in events:
            if event["event"] == "recommend_only":
                event.update(proposed_ns=decided, injected_ns=None, first_visual_ack_ns=None,
                             input_to_ack_ns=None)
        # A killed worker may leave an incomplete last line. This journal can
        # never be a completed Series or evidence of input delivery.
        line = encode(dict(run_id=self.run_id, index=frame.index, replay_scope=self.pin.scope,
                           sha256=frame.png_sha256, stage=row["stage"], decision=row["decision"],
                           events=events, input_sent=False, **timing))
        need(self.journal.write(line) == len(line), "journal_write")
        self.pending = None

    def run(self, run_id, kind, cutoff):
        # Also respect the retained Series reader's total pixel and manifest limits.
        width, height = self.pin.size
        limits = replace(self.req.limits, frames=min(self.req.limits.frames, 1200,
                                                    1_200_000_000//(width*height)))
        self.observer = Observer(self.pin, limits)
        self.run_id, self.event_count = run_id, 0
        with (self.folder/"diagnostic.jsonl").open("xb", buffering=0) as self.journal:
            report = self.observer.run(self, self.clock, self, after_decision=self.decided)
        self.arm(cutoff)
        ok = report["stop"] in {"terminal_candidate", "frame_limit"}
        if ok:
            self.check_window(self.pin)
            need(self.observer.pending is None, "unconfirmed_effect")
            need(len(self.samples) == len(report["frames"]) > 0, "partial_series")
            need(_identity(self.req.replay) == self.identity
                 and sv._scope(self.req.replay) == self.pin.scope, "scope_changed")
            need(sha(payload(self.req.profile, 512*1024)) == self.reader_id, "profile_changed")
        if not ok:
            report["selected"] = {}
        report.update(run_id=run_id, source=kind, reader=self.reader_id, rect=list(self.req.rect),
                      capture_clock="host_monotonic_ns", epoch_ns=self.clock.epoch,
                      source_scope_rechecked=ok, loaded_replay_verified=False,
                      independently_reviewed=False, usable_receipts_per_min=None, receipts={})
        trace = encode(report)
        fresh(self.folder/"trace.json", trace)
        draft_sha = None
        if ok:
            draft = encode(dict(schema=EXTENDED, kind=kind, run_id=run_id, status="uncommitted",
                rect=list(self.req.rect), pid=self.pin.pid, hwnd=self.pin.hwnd,
                generation=self.pin.generation, replay_scope=self.pin.scope,
                requested_count=len(self.samples), requested_interval_seconds=self.req.interval_ms/1000,
                samples=self.samples, accepted_for_index=False, stage="unclassified",
                capture_clock="elapsed_monotonic_wall_seconds", continuous_video_verified=False))
            need(len(draft) <= 2*1024*1024, "manifest_size")
            fresh(self.folder/"series.pending", draft)
            draft_sha = sha(draft)
        return dict(stop=report["stop"], frames=len(self.samples), trace_sha256=sha(trace),
                    draft_sha256=draft_sha, replay_scope=self.pin.scope)


def _worker(req, folder, run_id, cutoff, send, injected):
    """All native calls, image processing and source I/O are in the killable child."""
    def arm(deadline):
        deadline = min(deadline, cutoff)
        need(time.monotonic_ns() < deadline, "deadline")
        send.send_bytes(WIRE.pack(deadline))

    try:
        arm(cutoff)
        if injected is None:
            need(sys.platform == "win32", "windows_required")
            backend, kind = (window._probe, window._grab), "retained_window"
        else:
            backend, kind = injected, "fixture"
        capture = Capture(req, folder, window.Monotonic(), arm, backend)
        arm(cutoff)
        summary = capture.run(run_id, kind, cutoff)
    except Blocked as exc:
        summary = dict(stop=exc.code)
    except (OSError, RuntimeError, ValueError, KeyError, IndexError, TypeError, AttributeError):
        summary = dict(stop="capture_setup_or_storage_error")
    fresh(folder/"worker.json", encode(dict(run_id=run_id, **summary)))


def _foreground_check(hwnd):
    # Only the foreground handle. No screen read, activation or global input hook.
    import ctypes
    from ctypes import wintypes
    user = ctypes.WinDLL("user32", use_last_error=True)
    current = user.GetForegroundWindow
    current.restype = wintypes.HWND
    return lambda: current() == hwnd


def _arm(focused, until):
    # No worker or capture until the owner has explicitly switched to the game.
    timer = threading.Event()
    while not focused():
        remaining = (until-time.monotonic_ns())/1e9
        if remaining <= 0:
            return False
        timer.wait(min(remaining, FOCUS_POLL))
    return True


def _monitor(process, signals, cutoff, focused=None):
    """Use independent OS waits. No join without a bound and no image IPC."""
    deadline = cutoff
    while True:
        remaining = deadline-time.monotonic_ns()
        if remaining <= 0:
            return "hard_timeout" if deadline == cutoff else "frame_timeout"
        if focused is not None and not focused():
            return "foreground_lost"
        timeout = remaining/1e9
        ready = wait([process.sentinel, signals],
                     timeout=min(timeout, FOCUS_POLL) if focused is not None else timeout)
        if time.monotonic_ns() >= deadline:
            return "hard_timeout" if deadline == cutoff else "frame_timeout"
        if process.sentinel in ready:
            process.join(timeout=0.1)
            return None if process.exitcode == 0 else "worker_exit"
        if signals in ready:
            try:
                deadline = min(cutoff, WIRE.unpack(signals.recv_bytes(WIRE.size))[0])
            except EOFError:
                process.join(timeout=min(.2, max(0, (deadline-time.monotonic_ns())/1e9)))
                return None if process.exitcode == 0 else "worker_exit"


def _commit(folder, result):
    """Only the supervisor can publish a completed, replayable PNG manifest."""
    worker = parse_display_evidence(payload(folder/"worker.json"))
    need(worker["run_id"] == result["run_id"], "mixed_run")
    result["stop"] = worker["stop"]
    if "trace_sha256" not in worker:
        return
    data = payload(folder/"trace.json", 4*1024*1024)
    need(sha(data) == worker["trace_sha256"], "trace_hash")
    trace = parse_display_evidence(data)
    need(trace["run_id"] == result["run_id"] and trace["stop"] == worker["stop"]
         and trace["source"] == result["source"] and trace["replay_scope"] == worker["replay_scope"]
         and trace["input_sent"] is False, "mixed_run")
    result.update(frames=worker["frames"], trace_sha256=worker["trace_sha256"])
    if worker["draft_sha256"] is None:
        return
    raw = payload(folder/"series.pending", 2*1024*1024)
    need(sha(raw) == worker["draft_sha256"], "manifest_hash")
    doc = parse_display_evidence(raw)
    need(doc["run_id"] == result["run_id"] and doc["status"] == "uncommitted"
         and doc["kind"] == result["source"] and doc["replay_scope"] == trace["replay_scope"]
         and len(doc["samples"]) == len(trace["frames"]) == result["frames"]
         and worker["stop"] in {"terminal_candidate", "frame_limit"}, "mixed_run")
    for n, (sample, row) in enumerate(zip(doc["samples"], trace["frames"], strict=True)):
        need(sample["index"] == row["index"] == n
             and sample["sha256"] == row["screenshot_sha256"]
             and sample["replay_scope"] == trace["replay_scope"]
             and all(sample[k] == trace["window"][k] for k in ("pid","hwnd","generation","size")),
             "mixed_frame")
    doc["status"] = "completed_samples"
    committed = encode(doc)
    fresh(folder/"series.json", committed)
    result.update(series_committed=True, series_sha256=sha(committed))


def supervise(req: Request, directory, *, injected=None):
    """Only programmatic tests can inject a backend. Those outputs stay fixtures."""
    need(injected is not None or sys.platform == "win32", "windows_required")
    req.check()
    folder = local(directory)
    need(not folder.exists() and folder.parent.is_dir(), "new_directory_required")
    local(req.profile)
    local(req.replay)
    folder.mkdir(mode=0o700)
    ctx = mp.get_context("spawn")
    signals, send = ctx.Pipe(duplex=False)
    run_id = uuid.uuid4().hex
    start = time.monotonic_ns()
    cutoff = start+req.limits.total_ms*MS
    stop_at = cutoff-REAP_MS*MS
    process = ctx.Process(target=_worker, args=(req, folder, run_id, stop_at, send, injected),
                          name="window-only-capture", daemon=True)
    result = dict(schema="vg.capture-supervisor.v1", run_id=run_id, started_ns=start,
                  cutoff_ns=cutoff, stop_at_ns=stop_at,
                  source="fixture" if injected is not None else "retained_window",
                  frames=0, series_committed=False, hard_stop_requested=False,
                  accepted_for_index=False, input_sent=False, usable_receipts_per_min=None)
    reason = "worker_start_failed"
    try:
        focused = _foreground_check(req.hwnd) if injected is None else None
        if focused is not None and not _arm(focused, start+req.arm_ms*MS):
            reason = "foreground_not_armed"
        elif time.monotonic_ns() >= stop_at:
            reason = "hard_timeout"
        else:
            process.start()
            send.close()
            reason = _monitor(process, signals, stop_at, focused)
    except KeyboardInterrupt:
        reason = "cancelled"
    except (OSError, RuntimeError, ValueError, struct.error):
        reason = "supervisor_error"
    finally:
        send.close()
        signals.close()
        launched = process.pid is not None
        if launched and process.is_alive():
            result.update(hard_stop_requested=True, stop_requested_ns=time.monotonic_ns())
            try:
                process.kill()  # Only this runner's own child, never the game PID.
            except OSError:
                # A simultaneous exit is possible. Verify it before reporting.
                pass
            process.join(timeout=1)
        ended = time.monotonic_ns()
        stopped = launched and not process.is_alive()
        result.update(worker_started=launched, worker_stopped=stopped,
                      worker_within_budget=stopped and ended <= cutoff,
                      ended_ns=ended, elapsed_ms=(ended-start)/MS,
                      exit_code=process.exitcode)
        if stopped:
            process.close()
    if launched and not stopped:
        reason = "worker_stop_unconfirmed"
    elif reason is None and ended >= stop_at:
        reason = "hard_timeout"
    if reason is not None:
        result["stop"] = reason
    else:
        try:
            _commit(folder, result)
        except (OSError, ValueError, KeyError, TypeError):
            result["stop"] = "commit_rejected"
    fresh(folder/"supervisor.json", encode(result))
    return result
