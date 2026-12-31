"""Bounded, offline archive OCR. No input events, identity lookup or live-session claims."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from io import BytesIO
import os
import stat
import struct
import warnings
import zlib

import numpy as np
from PIL import Image

from . import archived_kda as original
from vg.tools import native_replay_pixels as V

MAX_BYTES = 16 * 1024 * 1024
MAX_PIXELS = 8_300_000
ANALYSIS_WIDTH = 1280


class Rejected(ValueError):
    """Input was rejected before analysis."""


def validate_size(size):
    w, h = size
    if (type(w) is not int or type(h) is not int or not 1200 <= w <= 3840
            or not 540 <= h <= 2400 or w*h > MAX_PIXELS
            or ((w,h) not in V.PHOTOS and not 130*h <= 100*w <= 180*h)):
        raise Rejected("size_or_aspect")


def decode(data):
    if not isinstance(data, bytes) or not 0 < len(data) <= MAX_BYTES:
        raise Rejected("encoded_length")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            for verify in (True, False):
                with Image.open(BytesIO(data), formats=("PNG", "JPEG")) as im:
                    validate_size(im.size)  # before conversion, raster load or thumbnail
                    if (im.mode != "RGB" or getattr(im, "n_frames", 1) != 1
                            or "transparency" in im.info):
                        raise Rejected("unsupported_image")
                    if verify:
                        im.verify()
                    else:
                        if im.getexif().get(274, 1) != 1:
                            raise Rejected("rotated_source")
                        im.load()
                        return im.copy()
    except Rejected:
        raise
    except (OSError, ValueError, SyntaxError, RuntimeError, OverflowError, EOFError, struct.error, zlib.error,
            Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise Rejected("bad_image") from exc


def load(path):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_CLOEXEC)
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode) or not 0 < st.st_size <= MAX_BYTES:
                raise Rejected("not_bounded_regular_file")
            with os.fdopen(fd, "rb", closefd=False) as f:
                data = f.read(MAX_BYTES+1)
            end = os.fstat(fd)
            if len(data) != st.st_size or end.st_mtime_ns != st.st_mtime_ns or end.st_size != st.st_size:
                raise Rejected("changed_input")
        finally:
            os.close(fd)
    except OSError as exc:
        raise Rejected("unreadable_input") from exc
    return decode(data)


def remap(rect, before, after):
    """Map a half-open pixel rectangle outwards. Reject invalid rectangles."""
    x, y, r, b = rect
    w, h = before
    new_w, new_h = after
    if (any(type(i) is not int for i in (x,y,r,b,w,h,new_w,new_h))
            or not (0 <= x < r <= w and 0 <= y < b <= h and new_w > 0 and new_h > 0)):
        raise Rejected("invalid_rectangle")
    return (x*new_w//w, y*new_h//h, (r*new_w+w-1)//w, (b*new_h+h-1)//h)


@dataclass(frozen=True)
class Cell:
    slot: str
    normalized: tuple | None
    source: tuple | None
    kda: str | None


@dataclass(frozen=True)
class Result:
    state: str
    layout: str
    source_size: tuple
    analysis_size: tuple
    cells: tuple

    def summary(self, include_rows=False):
        data = dict(state=self.state, layout=self.layout, source_size=self.source_size,
                    analysis_size=self.analysis_size, identified_accounts=False,
                    accepted=sum(c.kda is not None for c in self.cells))
        if include_rows:
            data["cells"] = [asdict(c) for c in self.cells]
        return data


def _spans(binary):
    edges = np.flatnonzero(np.diff(np.r_[False,binary,False].astype("int8")))
    return [(int(x), int(y)) for x,y in edges.reshape(-1,2)]


def _layouts(a):
    # Find two broad, nearly black horizontal strips. Small interruptions are
    # expected from text and button outlines. Require a unique, centred pair.
    h, _ = a.shape
    merged = []
    for start, end in _spans((a < 20).mean(1) > .88):
        if merged and start - merged[-1][1] <= 3:
            merged[-1] = (merged[-1][0], end)
        else:
            merged.append((start,end))
    bands = [(s,e) for s,e in merged if 29 <= e-s <= 57 and s >= h*.09 and e <= h*.91]
    layouts = []
    for top, end in bands:
        for foot, bottom in bands:
            if end >= foot or abs((top+bottom-h)/2) > 48:
                continue
            for n in (1,3,5):
                # Compare both the outer span and the beginning of the footer.
                if (abs(bottom-top-(95+65*n)) <= 6 and abs(foot-top-(48+65*n)) <= 7):
                    pitch = round((foot-top-48)/n)
                    if 62 <= pitch <= 68:
                        layouts.append((top, n, pitch))
    return layouts


def _header(reader, im, a, extent, top):
    # Require ink in both numeric team headers. The displayed clock corroborates
    # the panel only. Never infer a score, game phase or a record tick from it.
    for x in (592,663):
        if not 35 <= np.count_nonzero(a[top+9:top+27,x:x+24] > 70) <= 230:
            return False
    box = remap((617,top+31,664,top+50), extent, im.size)
    def observe(offset):
        x, y, right, bottom = box
        region = x, y+offset, right, bottom+offset
        tries = [reader.digit.region(im,region,scale,flag)
                 for scale,flag in ((3,False),(4,False),(3,True),(4,True))]
        return [val for val,conf in tries if V._ok((val,conf), V.CLOCK.pattern, 80)]

    # Vertical rounding by up to one preview pixel can shift the source crop.
    # Keep strong centre decisions. A weak centre needs both opposite offsets
    # to pass separately and every valid clock, including the centre, to agree.
    return _clock_supported(observe,max(1,im.height//extent[1]))


def _clock_supported(observe, step):
    centre = observe(0)
    if len(centre) >= 2:
        return len(set(centre)) == 1
    up, down = observe(-step), observe(step)
    return (min(len(up),len(down)) >= 2 and len(set(centre+up+down)) == 1)


def _locate(a, x, y):
    # Search strips are expressed in the analysis image. The actual start and
    # vertical centre of each line come from contrast and foreground support.
    tile = a[y-9:y+10,x:x+78]
    if tile.shape != (19,78):
        return None
    low, high = np.percentile(tile, (20,97))
    if high-low < 32:
        return None
    mask = tile > low+(high-low)*.52
    ys = np.nonzero(mask)[0]
    hot = np.flatnonzero(mask.sum(0) >= 2)
    if (not 28 <= len(ys) <= 430 or not len(hot) or not 22 <= hot[-1]-hot[0] <= 58
            or not 5 <= hot[0] <= 27 or not 6 <= int(ys.max()-ys.min()+1) <= 16):
        return None
    center = int(round(float(np.median(ys)+y-9)))
    if abs(center-y) > 4:
        return None
    left = x+int(hot[0])-10
    return left,center-8,left+77,center+11


def _enough(values, n):
    left = sum(bool(v) for v in values[:n])
    right = sum(bool(v) for v in values[n:])
    if n == 1:
        return left + right == 1
    return min(left,right) >= 2 and left+right >= (7 if n == 5 else 5)


def analyze(reader, im):
    """Only accept an upright RGB source. Never modify its pixels."""
    validate_size(im.size)
    if (im.mode != "RGB" or getattr(im, "n_frames", 1) != 1
            or "transparency" in im.info or im.getexif().get(274, 1) != 1):
        raise Rejected("unsupported_image")
    reader._check(im, im.size)
    extent = (ANALYSIS_WIDTH, round(im.height*ANALYSIS_WIDTH/im.width))
    preview = im.convert("L").resize(extent, Image.Resampling.BOX)
    array = np.asarray(preview)
    candidates = _layouts(array)

    def held(reason):
        return Result("held",reason,im.size,extent,())

    if not candidates:
        if im.width > 2048:
            return held("no_layout")
        # Preserve the frozen reader on its original phone/tablet domain.
        values = original.read_rows(reader,im)
        if not any(values):
            return held("no_layout")
        boxes = original.boxes(im)
        slots = tuple(Cell(f"{side}{k+1}",boxes[j],boxes[j],values[j])
                      for j,(side,k) in enumerate((s,i) for s in "LR" for i in range(5)))
        return Result("rows","legacy_photo",im.size,im.size,slots)
    if len(candidates) != 1:
        return held("ambiguous_layout")
    top, n, pitch = candidates[0]
    if not _header(reader,im,array,extent,top):
        return held("header")
    found = [_locate(array,x,top+56+pitch*k) for x in (380,1074) for k in range(n)]
    if not _enough(found,n):
        return held("insufficient_anchors")
    centers = []
    for side in (found[:n],found[n:]):
        starts = [r[0] for r in side if r]
        if starts and max(starts)-min(starts) > 5:
            return held("misaligned_column")
        if starts:
            centers.append(float(np.median(starts)))
    if n > 1:
        if abs(centers[1]-centers[0]-694) > 6:
            return held("column_gap")
        for l, r in zip(found[:n],found[n:],strict=True):
            if l and r and abs(l[1]-r[1]) > 3:
                return held("row_mismatch")
    else:
        # A single visible row needs a corroborating empty opposite side.
        x = 710 if found[0] else 16
        if np.count_nonzero(array[top+49:top+70,x:x+475] > 80) > 20:
            return held("ambiguous_single_row")
    cells = []
    for j, rect in enumerate(found):
        slot = ("L" if j < n else "R") + str(1+j%n)
        src = remap(rect,extent,im.size) if rect else None
        value = original._row(reader,im,src) if src else None
        cells.append(Cell(slot,rect,src,value))
    if not _enough([c.kda for c in cells],n):
        return held("insufficient_agreement")
    return Result("rows",f"desktop_{n}",im.size,extent,tuple(cells))
