"""Read the stock English replay UI from pixels. No desktop access or game control.

All image analysis is local. A single OCR object is bound to one host thread.
A retained post-match photo with REPLAY is never proof of replay termination.
An uncalibrated overlay cannot be promoted to a Wine capture.
"""
from __future__ import annotations

import ctypes as C
from dataclasses import dataclass
import os
from pathlib import Path
import re
import threading

from PIL import Image, ImageOps
from vg.tools.native_frames import need

LIB = Path("/usr/lib/x86_64-linux-gnu/libtesseract.so.5")
LANG = Path("/usr/share/tesseract-ocr/5/tessdata/eng.traineddata")
CLOCK = re.compile(r"([0-9]{1,2}):([0-5][0-9])")
KDA = re.compile(r"[0-9]{1,2}/[0-9]{1,2}/[0-9]{1,2}")
WINE = (1280, 720)
HUD = (620, 27, 653, 40)
HEAD = (329, 682, 362, 698)
TOTAL = (366, 682, 405, 698)


class _OCR:
    """Tesseract public C API. Only small UI regions are passed to the recognizer."""
    def __init__(self, numeric):
        p, i, s = C.c_void_p, C.c_int, C.c_char_p
        self.lib = C.CDLL(str(LIB))
        def use(name, args, result=None):
            proc = getattr(self.lib, name)
            proc.argtypes = args
            proc.restype = result
            return proc
        self.delete = use("TessBaseAPIDelete", [p])
        self.set_image = use("TessBaseAPISetImage", [p, s, i, i, i, i])
        self.get_text = use("TessBaseAPIGetUTF8Text", [p], p)
        self.score = use("TessBaseAPIMeanTextConf", [p], i)
        self.release = use("TessDeleteText", [p])
        self.clear = use("TessBaseAPIClear", [p])
        init = use("TessBaseAPIInit3", [p, s, s], i)
        setting = use("TessBaseAPISetVariable", [p, s, s], i)
        mode = use("TessBaseAPISetPageSegMode", [p, i])
        self.handle = h = use("TessBaseAPICreate", [], p)()
        try:
            need(h and init(h, os.fsencode(LANG.parent), b"eng") == 0, "tesseract_init")
            need(setting(h, b"debug_file", b"/dev/null"), "tesseract_debug")
            need(setting(h, b"classify_enable_learning", b"0"), "tesseract_learning")
            if numeric:
                need(setting(h, b"tessedit_char_whitelist", b"0123456789:"), "digits")
            mode(h, 7)
        except BaseException:
            self.close()
            raise

    def close(self):
        if self.handle:
            self.delete(self.handle)
            self.handle = None

    def region(self, image, box, scale=4, threshold=False):
        x, y, r, b = box
        need(self.handle and 0 <= x < r <= image.width and 0 <= y < b <= image.height
             and r-x <= 240 and b-y <= 96 and scale in (3, 4, 8), "bad_region")
        tile = image.crop(box).convert("L")
        if threshold:
            levels = sorted(tile.tobytes())
            limit = levels[(len(levels)-1)*4//5]
        tile = tile.resize((tile.width*scale, tile.height*scale), Image.Resampling.BICUBIC)
        if threshold:
            tile = tile.point(lambda pixel: 0 if pixel > limit else 255)
        else:
            tile = ImageOps.invert(ImageOps.autocontrast(tile))
        tile = ImageOps.expand(tile, 16, fill=255)
        buf = tile.tobytes()
        h = self.handle
        self.set_image(h, buf, tile.width, tile.height, 1, tile.width)
        ptr = None
        try:
            ptr = self.get_text(h)
            if not ptr:
                return "", 0
            return "".join(C.string_at(ptr).decode().split()), self.score(h)
        finally:
            if ptr:
                self.release(ptr)
            self.clear(h)


def _seconds(text):
    m = CLOCK.fullmatch(text)
    return int(m[1])*60+int(m[2]) if m else None


def _pause(image):
    # Two bright, separated vertical bars mean the button offers PAUSE.
    def levels(box):
        return image.crop(box).convert("L").getextrema()
    return (levels((632,681,636,700))[0] >= 150 and
            levels((644,681,648,700))[0] >= 150 and
            levels((638,681,642,700))[1] < 75)


@dataclass(frozen=True)
class Panel:
    """Geometry supplied by a separately verified owner. No commands or predictions."""
    extent: tuple
    banner: tuple
    clock: tuple
    left: tuple
    right: tuple
    button_left: tuple
    button_right: tuple
    # First blue row, width, height, displacement to red, pitch in tenths.
    grid: tuple


def check_panel(panel):
    """Structural guard only. Independent Wine samples and an owner pin are mandatory."""
    need(type(panel) is Panel and panel.extent == WINE and type(panel.extent) is tuple
         and all(type(v) is int for v in panel.extent), "wine_panel_unverified")
    boxes = (panel.banner, panel.clock, panel.left, panel.right,
             panel.button_left, panel.button_right)
    need(type(panel.grid) is tuple and len(panel.grid) == 6
         and all(type(v) is int for v in panel.grid), "wine_panel_unverified")
    x, y, width, height, dx, pitch = panel.grid
    need(0 < width <= dx < WINE[0] and 0 < height*10 <= pitch <= WINE[1]*10,
         "wine_panel_unverified")
    for start in (x, x+dx):
        for i in range(5):
            top = round(y+i*pitch/10)
            boxes += ((start,top,start+width,top+height),)
    for box in boxes:
        need(type(box) is tuple and len(box) == 4 and all(type(v) is int for v in box),
             "wine_panel_unverified")
        a,b,c,d = box
        need(0 <= a < c <= WINE[0] and 0 <= b < d <= WINE[1]
             and c-a <= 240 and d-b <= 96, "wine_panel_unverified")
    need(len(set(boxes)) == len(boxes), "wine_panel_unverified")


# Two archived phone/tablet photos. Never used for a desktop/Wine session.
PHOTOS = {
    (1280,960): Panel((1280,960), (580,136,702,182), (606,185,675,213),
                      (507,137,567,188), (710,137,752,188),
                      (79,784,193,816), (1086,784,1189,816),
                      (214,207,85,32,740,1105)),
    (1280,576): Panel((1280,576), (614,14,713,49), (640,53,691,72),
                      (555,12,606,56), (720,13,772,54),
                      (109,531,201,561), (1117,528,1204,559),
                      (321,70,78,24,697,884))
}


def _ok(item, pattern, minimum=80):
    return item[1] >= minimum and re.fullmatch(pattern, item[0], re.I) is not None


def _base():
    return dict(stage="unknown", speed=None, pause_button=False, exit_replay=False,
                hud_second=None, playhead_second=None, scrubber_total=None,
                result_second=None, terminal_cue=None, in_play_controls=False,
                rosters_checked=False, observed_record_us=None, record_basis="not_exposed")


class Pixels:
    def __init__(self):
        self.owner = threading.get_ident()
        # No network, runtime setup, system package installation or implicit login.
        need(LIB.is_file() and LANG.is_file(), "system_ocr_missing")
        self.text = _OCR(False)
        try:
            self.digit = _OCR(True)
        except BaseException:
            self.text.close()
            raise

    def close(self):
        self.text.close()
        self.digit.close()

    def __enter__(self):
        return self

    def __exit__(self, *unused):
        self.close()

    def _check(self, image, extent):
        need(self.owner == threading.get_ident() and image.mode == "RGB" and
             image.size == extent, "unsupported_display")

    def clock(self, image, box):
        pairs = [self.digit.region(image, box, 8, flag) for flag in (True, False)]
        seen = {_seconds(s) for s, _ in pairs}
        seen.discard(None)
        return next(iter(seen)) if len(seen) == 1 else None

    def controls(self, image):
        self._check(image, WINE)
        fields = _base()
        rate = self.text.region(image, (68,677,95,702), 8)
        exit_ui = self.text.region(image, (1172,682,1241,700), 8)
        fields.update(pause_button=_pause(image),
                      exit_replay=_ok(exit_ui, "EXITREPLAY", 85),
                      speed=1 if _ok(rate, "1x", 85) else None)
        active = fields["pause_button"] and fields["exit_replay"] and fields["speed"] == 1
        if active:
            # The three readings are independent. Never transfer a value across boxes.
            fields.update(in_play_controls=True, hud_second=self.clock(image, HUD),
                          playhead_second=self.clock(image, HEAD),
                          scrubber_total=self.clock(image, TOTAL))
            if fields["hud_second"] is not None or fields["playhead_second"] is not None:
                fields["stage"] = "replay_hud"
        return fields

    def _panel(self, image, geometry, right=None):
        self._check(image, geometry.extent)
        right = right or self.text.region(image, geometry.button_right, 3)
        if not _ok(right, "FINISH|CLOSE|DONE"):
            return {}
        left = self.text.region(image, geometry.button_left, 3)
        title = self.text.region(image, geometry.banner, 3)
        moment = self.digit.region(image, geometry.clock, 3)
        totals = [self.digit.region(image, r, 3) for r in (geometry.left, geometry.right)]
        if not (_ok(moment, CLOCK.pattern) and
                all(_ok(n, "[0-9]{1,3}") for n in totals)):
            return {}
        x,y,w,h,dx,pitch = geometry.grid
        good = []
        for start in (x, x+dx):
            hits = 0
            for i in range(5):
                top = round(y+i*pitch/10)
                cell = self.text.region(image, (start,top,start+w,top+h))
                hits += int(_ok(cell, KDA.pattern))
            good.append(hits)
        if min(good) < 2 or sum(good) < 7:
            return {}
        cue = next((name for label, name in (
            ("Victory","victory_banner"), ("Defeat","defeat_banner"),
            ("Surrender","explicit_terminal_result_summary"))
            if _ok(title, label)), None)
        return dict(panel_second=_seconds(moment[0]), panel_cue=cue,
                    team_kills=[int(p[0]) for p in totals],
                    confident_kda_rows=good, replay_button=_ok(left, "REPLAY"),
                    close_button=_ok(right, "CLOSE|DONE"),
                    finish_button=_ok(right,"FINISH"), rate_button=_ok(left, "RATE"))

    def inspect(self, image, wine_panel=None):
        """A visual reading, never a claim that a game session exists or opened a file."""
        if image.size in PHOTOS:
            pane = self._panel(image, PHOTOS[image.size])
            stage = ("postgame_with_replay" if pane.get("panel_cue") and
                     pane["replay_button"] and pane["finish_button"] else "unknown")
            return _base() | pane | dict(stage=stage)
        f = self.controls(image)
        if wine_panel is not None:
            need(wine_panel.extent == WINE, "uncalibrated_panel")
            pane = self._panel(image, wine_panel)
            if pane:
                f.update(pane)
                # Never click REPLAY in a results page to import another recording.
                f["stage"] = "unknown"
                if pane["replay_button"]:
                    f["stage"] = "postgame_with_replay"
                elif (pane["panel_cue"] and pane["close_button"] and pane["rate_button"]
                      and not any((f["pause_button"], f["exit_replay"], f["speed"]))):
                    f.update(stage="final_screen", result_second=pane["panel_second"],
                             terminal_cue=pane["panel_cue"])
                elif (not pane["panel_cue"] and pane["close_button"] and
                      not pane["rate_button"] and f["in_play_controls"] and
                      f["hud_second"] == pane["panel_second"]):
                    f["stage"] = "mid_scoreboard"
                return f
        if f["stage"] == "unknown" and not f["exit_replay"]:
            for name, label, box in (("home","PLAY",(1075,628,1166,675)),
                                     ("hero_choice","LOCKIN",(596,685,682,709)),
                                     ("skin_choice","DEFAULTSKIN",(591,108,692,130))):
                if _ok(self.text.region(image, box),label,90):
                    f["stage"] = name
                    break
        return f


def host_fields(visual, *, verified_source, last_visible_speed, roster_verified):
    """Convert an observed UI reading to native_capture's exact fields. No guesses."""
    stage = visual["stage"]
    need(verified_source is True and stage in ("replay_hud","mid_scoreboard","final_screen"),
         "unconfirmed_ui")
    if stage in ("mid_scoreboard", "final_screen"):
        need(roster_verified is True, "unverified_panel_roster")
    if stage == "final_screen":
        # The result has no speed widget. The final speed is continuity metadata.
        need(last_visible_speed == 1 and visual["speed"] is None and
             visual["terminal_cue"] and visual["result_second"] is not None and
             not visual["in_play_controls"], "terminal_not_confirmed")
    else:
        a, b, total = (visual[k] for k in ("hud_second","playhead_second","scrubber_total"))
        need(visual["speed"] == 1 and visual["in_play_controls"] and
             None not in (a,b,total) and a == b and a <= total > 0, "clock_unconfirmed")
    keep = ("stage","hud_second","playhead_second","scrubber_total","result_second",
            "terminal_cue","in_play_controls","observed_record_us","record_basis")
    return {k:visual[k] for k in keep} | dict(
        source_open=True, ready=True, speed=1, seek_id=0,
        rosters_checked=stage != "replay_hud" and roster_verified is True)
