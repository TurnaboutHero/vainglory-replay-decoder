"""Small, local ROI readers. Never turn a target time or a filename into a clock."""
from __future__ import annotations

from collections import OrderedDict
from dataclasses import fields

from PIL import ImageChops
from vg.tools.native_frames import need, sha, uint
from .engine import BOARD, FINAL, HUD, Reading

# Only static text may use a brightness mask. Never approximate numeric clocks.
STATIC = {(68, 677, 95, 702): (145, "1X"), (1172, 682, 1241, 700): (125, "EXITREPLAY")}


class CachedRegions:
    """Bounded, session-local cache around native_replay_pixels._OCR.region."""
    def __init__(self, ocr, *, controls=False):
        self.ocr, self.controls = ocr, controls
        self.entries = OrderedDict()
        self.calls = self.hits = self.mask_hits = 0

    def region(self, image, box, scale=4, threshold=False):
        tile = image.crop(box).convert("L")
        key = box, scale, threshold
        saved = self.entries.get(key)
        self.calls += 1
        if saved:
            old, result, reuse = saved
            delta = ImageChops.difference(tile, old).getextrema()[1]
            if delta == 0:
                self.hits += 1
                return result
            if self.controls and box in STATIC and reuse < 4 and delta <= 8:
                cutoff, label = STATIC[box]
                lut = [int(x >= cutoff) for x in range(256)]
                mask = old.point(lut).tobytes()
                if (result[1] >= 90 and result[0].upper() == label
                        and 8 <= sum(mask) <= len(mask)-8
                        and tile.point(lut).tobytes() == mask):
                    self.entries[key] = (old, result, reuse+1)
                    self.mask_hits += 1
                    return result
        result = self.ocr.region(image, box, scale, threshold)
        self.entries[key] = (tile, result, 0)
        if len(self.entries) > 40:
            self.entries.popitem(last=False)
        return result

    def close(self):
        self.ocr.close()


class StockReader:
    """Uses the exact upstream reader and layouts. No Wine panel by default."""
    def __init__(self, *, cached=True, panel=None):
        from vg.tools import native_replay_pixels as stock
        if panel is not None:
            stock.check_panel(panel)
        self.panel, self.pixels = panel, stock.Pixels()
        if cached:
            self.pixels.text = CachedRegions(self.pixels.text, controls=True)
            self.pixels.digit = CachedRegions(self.pixels.digit)

    def close(self):
        self.pixels.close()

    def inspect(self, image):
        raw = self.pixels.inspect(image, self.panel)
        if raw["stage"] not in {"home", HUD, BOARD, FINAL}:
            return Reading()
        return Reading(**{item.name: raw[item.name] for item in fields(Reading)
                          if item.name in raw}, confidence=95)


# Roles are evidence, never buttons. No point in this module is an input target.
CUES = {"home_brand", "home_menu", "load_caption", "load_track",
        "speed_1x", "pause", "exit_replay", "board_left", "board_right",
        "close", "rate", "replay_button", "victory_banner", "defeat_banner",
        "crash_dialog", "crash_title", "other_speed", "show_board"}
CLOCKS = {"hud_second", "playhead_second", "scrubber_total", "panel_second"}
CONTROLS = {"speed_1x", "pause", "exit_replay"}
BOARD_CUES = {"board_left", "board_right", "close"}


def _box(box, size):
    need(type(box) is list and len(box) == 4 and all(uint(v, 4096) for v in box), "bad_roi")
    x, y, r, b = box
    need(0 <= x < r <= size[0] and 0 <= y < b <= size[1]
         and 6 <= r-x <= 512 and 6 <= b-y <= 192, "bad_roi")
    return tuple(box)


def _signature(tile):
    # Require real contrast and both ink and background. Exact local luma.
    lo, hi = tile.getextrema()
    if hi-lo < 48:
        return None
    count = sum(tile.histogram()[(lo+hi)//2+1:])
    if min(count, tile.width*tile.height-count) < 8:
        return None
    return sha(tile.tobytes())


class DigitAtlas:
    """An optional exact, fixed-pitch M:SS or MM:SS alphabet per clock region."""
    def __init__(self, chars, box):
        width = box[2]-box[0]
        need(uint(chars) and chars in (4, 5) and width % chars == 0
             and width//chars >= 4, "bad_clock_pitch")
        self.pitch, self.count, self.glyphs = width//chars, chars, {}

    def signatures(self, tile):
        for x in range(0, tile.width, self.pitch):
            glyph = tile.crop((x, 0, x+self.pitch, tile.height))
            lo, hi = glyph.getextrema()
            yield sha(glyph.tobytes()) if hi-lo >= 48 else None

    def learn(self, tile, seconds):
        label = f"{seconds//60:0{self.count-3}d}:{seconds%60:02d}"
        need(len(label) == self.count, "bad_clock_width")
        for sig, char in zip(self.signatures(tile), label, strict=True):
            need(sig and self.glyphs.get(sig, char) == char, "ambiguous_glyph")
            self.glyphs[sig] = char

    def read(self, tile):
        text = "".join(self.glyphs.get(sig, "?") for sig in self.signatures(tile))
        if (text[-3] == ":" and text[:-3].isdigit() and text[-2:].isdigit()
                and int(text[-2:]) < 60):
            return int(text[:-3])*60+int(text[-2:])
        return None


class Templates:
    """Portable, opt-in, exact ROI atlas from separately supplied local PNGs.

    Each clock box has its own dictionary. Unknown glyphs stay unreadable.
    A profile is a calibration aid, never proof of identity or consent.
    """
    def __init__(self, profile, get_image):
        need(set(profile)-{"digit_columns"} == {"schema", "size", "boxes", "references"}
             and profile["schema"] == "vg.window-templates.v1", "bad_profile")
        self.size = tuple(profile["size"])
        boxes, refs = profile["boxes"], profile["references"]
        need(len(self.size) == 2 and all(uint(v, 4096) for v in self.size)
             and type(boxes) is dict and 2 <= len(boxes) <= len(CUES|CLOCKS)
             and set(boxes) <= CUES | CLOCKS and type(refs) is list
             and 1 <= len(refs) <= 128, "bad_profile")
        self.boxes = {role: _box(box, self.size) for role, box in boxes.items()}
        # A speed or outcome can replace the previous glyph in the same tile.
        alternatives = ({"speed_1x", "other_speed"}, {"victory_banner", "defeat_banner"},
                        {"rate", "replay_button"})
        for role, (x, y, r, b) in self.boxes.items():
            for other, (x2, y2, r2, b2) in self.boxes.items():
                if role != other:
                    shared = ({role, other} in alternatives and self.boxes[role] == self.boxes[other])
                    need(shared or r <= x2 or r2 <= x or b <= y2 or b2 <= y, "overlapping_roi")
        columns = profile.get("digit_columns", {})
        need(type(columns) is dict and set(columns) <= CLOCKS & boxes.keys(), "bad_columns")
        self.digits = {k: DigitAtlas(count, self.boxes[k]) for k,count in columns.items()}
        self.bank = {key: {} for key in boxes}
        for ref in refs:
            need(type(ref) is dict and set(ref) == {"filename", "sha256", "labels"}
                 and type(ref["labels"]) is dict and 0 < len(ref["labels"])
                 and set(ref["labels"]) <= boxes.keys(), "bad_reference")
            im = get_image(ref["filename"], ref["sha256"])
            need(im.mode == "RGB" and im.size == self.size, "reference_size")
            for role, value in ref["labels"].items():
                need((uint(value, 5999) if role in CLOCKS else value is True), "bad_label")
                tile = im.crop(self.boxes[role]).convert("L")
                if role in self.digits:
                    self.digits[role].learn(tile, value)
                sig = _signature(tile)
                need(sig is not None and self.bank[role].get(sig, value) == value,
                     "uninformative_or_ambiguous_template")
                self.bank[role][sig] = value
        need(all(self.bank.values()), "empty_role")
        for a, b in alternatives:
            if a in boxes and b in boxes and boxes[a] == boxes[b]:
                need(self.bank[a].keys().isdisjoint(self.bank[b]), "ambiguous_template")

    def inspect(self, image):
        need(image.mode == "RGB" and image.size == self.size, "uncalibrated_size")
        found = {}
        for role, box in self.boxes.items():
            tile = image.crop(box).convert("L")
            if role in self.digits:
                number = self.digits[role].read(tile)
                if number is not None:
                    found[role] = number
            else:
                sig = _signature(tile)
                if sig in self.bank[role]:
                    found[role] = self.bank[role][sig]
        roles = set(found) - CLOCKS
        clocks = {k: found[k] for k in found if k in CLOCKS}
        if {"crash_dialog", "crash_title"} <= roles:
            return Reading("crash", 100)
        if roles == {"home_brand", "home_menu"} and not clocks:
            return Reading("home", 100)
        if roles == {"load_caption", "load_track"} and not clocks:
            return Reading("loading", 100)
        if roles in (CONTROLS, CONTROLS | {"show_board"}, CONTROLS | BOARD_CUES):
            return Reading(BOARD if "close" in roles else HUD, 100, **clocks,
                           speed=1, in_play_controls=True, show_board="show_board" in roles,
                           hide_board="close" in roles)
        for banner in ("victory_banner", "defeat_banner"):
            if (roles == BOARD_CUES | {"rate", banner}
                    and clocks.keys() == {"panel_second"}
                    and CONTROLS | {"replay_button"} <= self.bank.keys()):
                return Reading(FINAL, 100, panel_second=clocks["panel_second"],
                               result_second=clocks["panel_second"], terminal_cue=banner)
        # A partial match cannot approve anything. Conflicting complete anchor
        # sets, a replay button, and positive non-1x evidence stop immediately.
        families = sum(group <= roles for group in
                       ({"home_brand", "home_menu"}, {"load_caption", "load_track"},
                        CONTROLS, BOARD_CUES | {"rate"}))
        return Reading(conflict=bool(families > 1 or roles & {"replay_button", "other_speed"}
                                     or roles >= {"victory_banner", "defeat_banner"}
                                     or roles & {"victory_banner", "defeat_banner"}
                                     and roles & CONTROLS))
