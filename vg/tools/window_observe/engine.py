"""Bounded, observation-only replay state machine. No platform or input APIs."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
import re
import time
from typing import Protocol

from vg.tools.native_frames import Blocked, need, sha, uint

HUD, BOARD, FINAL = "replay_hud", "mid_scoreboard", "final_screen"
STATES = {"home", "loading", HUD, BOARD, FINAL, "unknown", "crash"}
TERMINALS = {"victory_banner", "defeat_banner", "explicit_terminal_result_summary"}
SCOPE = re.compile(r"sha256:[0-9a-f]{64}")


@dataclass(frozen=True)
class Pin:
    pid: int
    hwnd: int | None
    generation: int | None
    scope: str
    size: tuple[int, int]

    def check(self):
        need(uint(self.pid, 2**32-1) and self.pid > 0 and type(self.scope) is str
             and SCOPE.fullmatch(self.scope), "bad_pin")
        need(all(x is None or uint(x) and x > 0 for x in (self.hwnd, self.generation))
             and (self.hwnd is None) == (self.generation is None), "bad_window")
        w, h = self.size
        need(uint(w, 4096) and uint(h, 2400) and w >= 160 and h >= 90
             and w*h <= 8_400_000, "bad_extent")


@dataclass(frozen=True)
class Frame:
    index: int
    window: Pin
    at_ms: int                    # elapsed acquisition, not game time
    wall_utc: str
    image: object                 # RGB Pillow image
    png_sha256: str
    foreground: bool = True
    alive: bool = True


@dataclass(frozen=True)
class Reading:
    stage: str = "unknown"
    confidence: int = 0           # rule grade, not a calibrated probability
    hud_second: int | None = None
    playhead_second: int | None = None
    scrubber_total: int | None = None
    panel_second: int | None = None
    result_second: int | None = None
    speed: int | None = None
    in_play_controls: bool = False
    terminal_cue: str | None = None
    conflict: bool = False
    show_board: bool = False
    hide_board: bool = False


@dataclass(frozen=True)
class Limits:
    total_ms: int = 30_000
    settle_ms: int = 120
    unknown_ms: int = 1_500
    response_ms: int = 2_500
    stall_ms: int = 5_000
    max_gap_ms: int = 1_000
    max_age_ms: int = 350
    frames: int = 1200
    open_at: int | None = None
    capture_at: int | None = None

    def check(self):
        vals = (self.total_ms, self.settle_ms, self.unknown_ms, self.response_ms,
                self.stall_ms, self.max_gap_ms, self.max_age_ms, self.frames)
        need(all(uint(x, 180_000) and x > 0 for x in vals) and
             self.frames <= 3600 and 50 <= self.settle_ms <= self.max_gap_ms <= 1000
             and self.max_age_ms <= 1000, "bad_limits")
        need(self.open_at is self.capture_at is None or
             uint(self.open_at, 5999) and uint(self.capture_at, 5999)
             and self.open_at < self.capture_at, "bad_cues")


class Clock(Protocol):
    def now_ms(self) -> int: ...


class Source(Protocol):
    def take(self, deadline_ms: int) -> Frame | None:
        """Return one fresh window sample, None at EOF, or raise Blocked by deadline."""


class Reader(Protocol):
    def inspect(self, image) -> Reading: ...


class Advice(Protocol):
    def recommend(self, purpose: str, index: int) -> None:
        """Append a non-executable suggestion. Never a UI delivery mechanism."""


class MockAdvice:
    def __init__(self):
        self.items = []

    def recommend(self, purpose, index):
        self.items.append((purpose, index))


def utc_ms(text):
    need(type(text) is str and len(text) <= 48, "wall_clock")
    try:
        stamp = datetime.fromisoformat(text)
        need(stamp.tzinfo is not None and stamp.utcoffset().total_seconds() == 0,
             "wall_clock")
        return int((stamp - datetime(1970, 1, 1, tzinfo=timezone.utc))
                   // timedelta(milliseconds=1))
    except (TypeError, OverflowError, ValueError) as exc:
        raise Blocked("wall_clock") from exc


class Observer:
    """Single use. State changes require two distinct images and elapsed debounce."""

    def __init__(self, pin: Pin, limits: Limits, *, advice=None):
        pin.check()
        limits.check()
        self.pin, self.limits = pin, limits
        self.advice = advice if advice is not None else MockAdvice()
        self.trace, self.events, self.selected = [], [], {}
        self.stable, self.candidate, self.pending = None, None, None
        self.unknown_since = self.last_clock = self.progress = self.total = None
        self.used, self.seen, self.effects = set(), set(), set()
        self.last_wall = self.last_at = self.now = None
        self.hud_seen = False
        self.time_candidate = self.terminal_seen = None
        self.done = False

    def _event(self, what, **detail):
        self.events.append(dict(event=what, at_ms=self.now, **detail))

    def _deadline(self):
        l = self.limits
        ends = [(self.start + l.total_ms, "deadline")]
        if self.pending is not None:
            ends.append((self.pending[2], "effect_timeout"))
        if self.unknown_since is not None:
            ends.append((self.unknown_since+l.unknown_ms, "unknown_timeout"))
        if self.progress is not None:
            ends.append((self.progress+l.stall_ms, "stalled_clock"))
        return min(ends)

    def _tick(self, clock):
        now = clock.now_ms()
        need(uint(now) and (self.now is None or now >= self.now), "monotonic_reversal")
        self.now = now
        until, reason = self._deadline()
        need(now < until, reason)

    def _guard(self, f):
        need(f.alive is True, "crash_or_exit")
        need(f.foreground is True, "foreground_lost")
        need(type(f.window) is Pin, "wrong_window")
        f.window.check()
        need(f.window.scope == self.pin.scope, "scope_changed")
        need(f.window == self.pin, "wrong_window")
        need(uint(f.index) and f.index == len(self.trace), "acquisition_order")
        need(uint(f.at_ms) and self.start <= f.at_ms <= self.now and
             self.now-f.at_ms <= self.limits.max_age_ms, "stale_frame")
        wall = utc_ms(f.wall_utc)
        if self.last_at is not None:
            span = f.at_ms-self.last_at
            need(span > 0 and wall > self.last_wall, "capture_time_reversal")
            need(span <= self.limits.max_gap_ms, "sample_gap")
            need(abs(wall-self.last_wall-span) <= 2000, "wall_drift")
        self.last_at, self.last_wall = f.at_ms, wall
        need(type(f.png_sha256) is str and re.fullmatch("[0-9a-f]{64}", f.png_sha256),
             "png_hash")
        need(f.image.mode == "RGB" and f.image.size == self.pin.size, "wrong_image")
        need(any(a != b for a, b in f.image.getextrema()), "blank_image")

    def _hold(self, row, reason):
        row["decision"] = reason
        self.candidate = self.time_candidate = None
        if self.unknown_since is None:
            self.unknown_since = row["at_ms"]
            self._event("hold", reason=reason, index=row["index"])

    def _clock(self, v, at):
        times = (v.hud_second, v.playhead_second, v.scrubber_total,
                 v.panel_second, v.result_second)
        need(all(x is None or uint(x, 5999) for x in times), "invalid_clock")
        if v.stage == FINAL:
            need(v.terminal_cue in TERMINALS and v.in_play_controls is False
                 and v.speed is None and not any(x is not None for x in times[:3])
                 and v.result_second is not None and v.panel_second in (None, v.result_second),
                 "ambiguous_terminal")
            need(self.hud_seen and self.last_clock is not None, "orphan_terminal")
            current = v.result_second
        else:
            need(v.terminal_cue is v.result_second is None, "ambiguous_state")
            if v.speed is not None:
                need(type(v.speed) is int and v.speed == 1, "unexpected_speed")
            if self.last_clock is not None:
                need(all(x is None or x >= self.last_clock for x in times[:2]), "clock_reversal")
            if None not in times[:2]:
                need(v.hud_second == v.playhead_second, "clock_disagreement")
            if None in times[:3] or v.speed is None or v.in_play_controls is not True:
                return False
            need(v.scrubber_total > 0 and self.total in (None, v.scrubber_total),
                 "duration_changed")
            self.total = v.scrubber_total
            current = v.hud_second
            if v.stage == BOARD:
                if v.panel_second is None:
                    return False
                need(v.panel_second == current, "panel_clock_disagreement")
            else:
                need(v.panel_second is None, "ambiguous_state")
        need(self.total is not None and current <= self.total, "clock_overrun")
        if self.last_clock is not None:
            need(current >= self.last_clock, "clock_reversal")
            need(current-self.last_clock <= 1, "clock_jump")
        if self.last_clock != current:
            self.progress = at
        self.last_clock = current
        return True

    def _offer(self, name, expected, row, visible):
        if name in self.used or self.pending is not None:
            return
        if self.pin.hwnd is None or visible is not True:
            self._event("withhold", purpose=name, reason=(
                "legacy_window_unpinned" if self.pin.hwnd is None else "control_unconfirmed"))
        else:
            self.advice.recommend(name, row["index"])
            self._event("recommend_only", purpose=name, index=row["index"], sent=False)
            self.pending = (name, expected, self.now+self.limits.response_ms)
        self.used.add(name)

    def _accept(self, row, v):
        stage, index = v.stage, row["index"]
        if self.stable != stage:
            self._event("stable", stage=stage, index=index)
            self.stable = stage
        row["decision"] = "stable"
        if self.pending and stage == self.pending[1]:
            self._event("observed_after_advice", stage=stage, purpose=self.pending[0],
                        index=index, causal_link_verified=False)
            self.effects.add(self.pending[0])
            self.pending = None
        time_confirmed = (self.time_candidate is not None and
                          row["at_ms"]-self.time_candidate[1] >= self.limits.settle_ms)
        if stage == HUD:
            self.hud_seen = True
            if time_confirmed and self.last_clock == self.limits.open_at and BOARD not in self.selected:
                self._offer("open_scoreboard", BOARD, row, v.show_board)
        elif stage == BOARD:
            if (time_confirmed and self.limits.capture_at in (None, self.last_clock)
                    and BOARD not in self.selected):
                self.selected[BOARD] = index
                self._event("retain_candidate", stage=BOARD, index=index)
                if self.limits.capture_at is not None and "open_scoreboard" in self.effects:
                    self._offer("close_scoreboard", HUD, row, v.hide_board)
        elif stage == FINAL:
            need(self.pending is None, "unverified_effect")
            self.selected[FINAL] = index
            self._event("retain_candidate", stage=FINAL, index=index)
            self.done = True

    def _observe(self, row, v, repeated):
        need(type(v) is Reading and v.stage in STATES, "invalid_reading")
        need(v.stage != "crash", "crash")
        need(v.conflict is False and type(v.show_board) is type(v.hide_board) is bool
             and (not v.show_board or v.stage == HUD)
             and (not v.hide_board or v.stage == BOARD), "ambiguous_state")
        if v.stage == "unknown" or not uint(v.confidence, 100) or v.confidence < 90:
            return self._hold(row, "uncertain")
        if self.terminal_seen is not None:
            need(v.stage == FINAL and self.terminal_seen == (v.terminal_cue, v.result_second),
                 "terminal_changed")
        if self.stable in (HUD, BOARD) and v.stage in ("home", "loading"):
            raise Blocked("replay_lost")
        if v.stage in (HUD, BOARD, FINAL):
            if not self._clock(v, row["at_ms"]):
                return self._hold(row, "unconfirmed_clock_or_controls")
            if v.stage == BOARD and not self.hud_seen:
                return self._hold(row, "board_without_hud")
        if v.stage == FINAL:
            self.terminal_seen = (v.terminal_cue, v.result_second)
        if repeated:
            row["decision"] = "duplicate_pixels"
            return
        self.unknown_since = None
        clock_key = (v.stage, self.last_clock, v.show_board, v.hide_board)
        if not self.time_candidate or self.time_candidate[0] != clock_key:
            self.time_candidate = (clock_key, row["at_ms"])
        key = (v.stage, v.terminal_cue, v.result_second)
        if self.candidate is None or self.candidate[0] != key:
            self.candidate = (key, row["at_ms"])
        if row["at_ms"]-self.candidate[1] < self.limits.settle_ms:
            row["decision"] = "debouncing"
            return
        self._accept(row, v)

    def run(self, source: Source, clock: Clock, reader: Reader, *, after_decision=None):
        need(self.now is None, "single_use")
        self.start = clock.now_ms()
        need(uint(self.start), "bad_clock")
        reason = "frame_limit"
        try:
            for _ in range(self.limits.frames):
                self._tick(clock)
                frame = source.take(self._deadline()[0])
                self._tick(clock)
                if frame is None:
                    raise Blocked("eof_pending_effect" if self.pending else "eof_without_terminal")
                self._guard(frame)
                pixels = sha(frame.image.tobytes())
                row = dict(index=frame.index, at_ms=frame.at_ms, wall_utc=frame.wall_utc,
                           screenshot_sha256=frame.png_sha256, pixel_sha256=pixels,
                           observed_record_us=None, record_basis="not_exposed",
                           decision="blocked")
                self.trace.append(row)
                t0 = time.perf_counter_ns()
                visual = reader.inspect(frame.image)
                row.update(asdict(visual), classifier_us=(time.perf_counter_ns()-t0)//1000)
                self._tick(clock)
                need(self.now-frame.at_ms <= self.limits.max_age_ms, "stale_reading")
                self._observe(row, visual, pixels in self.seen)
                if after_decision is not None:
                    after_decision(frame, row)
                self.seen.add(pixels)
                self._tick(clock)
                if self.done:
                    reason = "terminal_candidate"
                    break
        except Blocked as exc:
            reason = exc.code
        except (OSError, RuntimeError, ValueError, TypeError, AttributeError, KeyError):
            reason = "capture_or_classifier_error"
        if self.limits.capture_at is not None and BOARD not in self.selected:
            self._event("withhold", reason="target_board_unconfirmed")
        self._event("stop", reason=reason)
        return dict(schema="vg.window-observer.v1",
                    window=asdict(self.pin) | {"size": list(self.pin.size)},
                    limits=asdict(self.limits), stop=reason, frames=self.trace,
                    events=self.events, selected=self.selected, elapsed_ms=self.now-self.start,
                    replay_scope=self.pin.scope, accepted_for_index=False,
                    authenticated_replay=False, verified_server_tick=False, input_sent=False)
