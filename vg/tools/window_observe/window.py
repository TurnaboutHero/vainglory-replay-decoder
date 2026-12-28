"""Capture-only backend. Never changes foreground or sends input."""
from __future__ import annotations

from datetime import datetime, timezone
import io
import sys
import time

from vg.tools import screen_validation as sv, windows_window_capture as wc
from vg.tools.native_frames import Blocked, need, sha, uint
from .engine import Frame, Pin


class Monotonic:
    def __init__(self):
        self.epoch = time.monotonic_ns()

    def now_ms(self):
        return (time.monotonic_ns()-self.epoch)//1_000_000


def _probe(pin):
    """Verify process lifetime, visible uncloaked foreground, executable and geometry."""
    import ctypes as c
    from ctypes import wintypes as w
    need(sys.platform == "win32", "windows_required")
    kernel = c.WinDLL("kernel32", use_last_error=True)
    user = c.WinDLL("user32", use_last_error=True)
    dwm = c.WinDLL("dwmapi", use_last_error=True)
    kernel.OpenProcess.argtypes = (w.DWORD, w.BOOL, w.DWORD)
    kernel.OpenProcess.restype = w.HANDLE
    kernel.CloseHandle.argtypes = (w.HANDLE,)
    kernel.GetProcessTimes.argtypes = (w.HANDLE,) + (c.POINTER(w.FILETIME),)*4
    kernel.GetExitCodeProcess.argtypes = (w.HANDLE, c.POINTER(w.DWORD))
    handle = kernel.OpenProcess(0x1000, False, pin.pid)
    if not handle:
        raise Blocked("crash_or_exit" if c.get_last_error() == 87 else "unreadable_process")
    try:
        code = w.DWORD()
        need(kernel.GetExitCodeProcess(handle, c.byref(code)), "unreadable_process")
        need(code.value == 259, "crash_or_exit")
        stamps = [w.FILETIME() for _ in range(4)]
        need(kernel.GetProcessTimes(handle, *(c.byref(x) for x in stamps)), "process_time")
        created = (stamps[0].dwHighDateTime << 32) | stamps[0].dwLowDateTime
        need(created == pin.generation, "process_replaced")
        try:
            hwnd = sv._foreground(pin.pid)
        except RuntimeError as exc:
            raise Blocked("foreground_lost") from exc
        need(hwnd == pin.hwnd, "wrong_window")
        user.IsWindowVisible.argtypes = (w.HWND,)
        user.GetWindowRect.argtypes = (w.HWND, c.POINTER(w.RECT))
        dwm.DwmGetWindowAttribute.argtypes = (w.HWND, w.DWORD, w.LPVOID, w.DWORD)
        rect, hidden = w.RECT(), w.DWORD()
        need(user.IsWindowVisible(hwnd) and user.GetWindowRect(hwnd, c.byref(rect))
             and dwm.DwmGetWindowAttribute(hwnd, 14, c.byref(hidden), c.sizeof(hidden)) == 0
             and not hidden.value, "hidden_window")
        return wc.normalize_window_rect(rect.left, rect.top, rect.right, rect.bottom)
    finally:
        kernel.CloseHandle(handle)


def _grab(*, window):
    need(sys.platform == "win32" and uint(window) and window > 0, "windows_required")
    from inspect import signature
    from PIL import ImageGrab
    need("window" in signature(ImageGrab.grab).parameters, "window_capture_unsupported")
    return ImageGrab.grab(window=window)  # No screen fallback, including older Pillow.


class WindowSource:
    """For an externally authorized, supervised owner only. No claim of admission.

    Pass the same clock to Observer.run. The owner supplies a stop Event, a
    preverified Pin, and a private PNG sink. No worker is spawned. The owner must
    enforce an independent cutoff for native calls that might never return.
    """
    def __init__(self, pin: Pin, clock, cancel, sink, *, interval_ms,
                 probe=_probe, grab=_grab):
        pin.check()
        need(pin.hwnd is not None and uint(interval_ms, 1000)
             and interval_ms >= 50 and callable(sink), "unverified_owner")
        self.pin, self.clock, self.cancel, self.sink = pin, clock, cancel, sink
        self.probe, self.grab = probe, grab
        self.interval, self.due, self.index = interval_ms, clock.now_ms(), 0

    def _check(self, deadline):
        need(not self.cancel.is_set(), "cancelled")
        need(self.clock.now_ms() < deadline, "capture_deadline")

    def take(self, deadline_ms):
        self._check(deadline_ms)
        wait = min(deadline_ms, self.due) - self.clock.now_ms()
        if wait > 0:
            self.cancel.wait(wait/1000)
        self._check(deadline_ms)
        before = self.probe(self.pin)
        l, t, r, b = before
        need(0 < r-l <= 4096 and 0 < b-t <= 2400 and (r-l)*(b-t) <= 8_400_000,
             "unsafe_window_extent")
        self._check(deadline_ms)
        at = self.clock.now_ms()
        stamp = datetime.now(timezone.utc).isoformat()
        self.grab_started_ns = time.monotonic_ns()
        image = self.grab(window=self.pin.hwnd)
        # API return is the first local image availability, not a client render timestamp.
        self.frame_created_ns = time.monotonic_ns()
        need(self.probe(self.pin) == before, "window_moved")
        self._check(deadline_ms)
        need(image.size == self.pin.size, "wrong_image")
        image = image.convert("RGB")
        need(any(lo < hi for lo, hi in image.getextrema()), "blank_image")
        buf = io.BytesIO()
        image.save(buf, "PNG", compress_level=1)
        data = buf.getvalue()
        record = Frame(self.index, self.pin, at, stamp, image, sha(data))
        self._check(deadline_ms)
        self.sink(record, data)
        self._check(deadline_ms)
        self.due, self.index = at+self.interval, self.index+1
        return record
