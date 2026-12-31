"""Read K/D/A candidates from archived images only. No native capture or UI control.

Use the same thread-local OCR and regular expression as the pinned implementation.
Results never confer identity, completeness, phase, time or terminal evidence.
"""
from __future__ import annotations

from PIL import Image
from vg.tools import native_replay_pixels as V

EMPTY = (None,) * 10


def boxes(im):
    if im.size in V.PHOTOS:
        x, y, width, height, delta, pitch = V.PHOTOS[im.size].grid
        return [(start, top, start + width, top + height)
                for start in (x, x + delta)
                for top in (round(y + row * pitch / 10) for row in range(5))]
    width, height = im.size
    if not (1200 <= width <= 2048 and 1.30 <= width / height <= 1.80):
        return []
    # A 16:9 panel may be centred in a taller image. Locate the first line on
    # both sides from the median vertical position of bright ink in a narrow strip.
    scale = width / 1280
    pad = (height - 720 * scale) / 2
    centers = []
    for offset in (0, 740):
        top = round(pad + 70 * scale)
        roi = (round((224 + offset) * scale), top,
               round((280 + offset) * scale), round(pad + 119 * scale))
        tile = im.crop(roi).convert("L")
        lo, hi = tile.getextrema()
        if hi - lo < 35:
            return []
        ys = [i // tile.width for i, pixel in enumerate(tile.tobytes()) if pixel > hi * .72]
        if len(ys) < 15:
            return []
        centers.append((ys[len(ys) // 2] + top - pad) / scale)
    center = sum(centers) / 2
    if abs(centers[0] - centers[1]) > 6 or not 84 <= center <= 109:
        return []
    return [(round(x * scale), round(pad + (y - 14) * scale),
             round((x + 86) * scale), round(pad + (y + 14) * scale))
            for x in (214, 954) for y in (center + 110.5 * n for n in range(5))]


def _trim(tile):
    # Suppress neighbouring horizontal borders before resizing small type.
    values = sorted(tile.tobytes())
    black = values[len(values) * 15 // 100]
    white = values[len(values) * 98 // 100]
    if white - black < 35:
        return None
    ink = tile.point(lambda v: min(255, max(0, round(400 * ((v-black)/(white-black)-.36)))))
    data = ink.tobytes()
    edges = []
    for y in range(ink.height + 1):
        count = sum(p > 108 for p in data[y*ink.width:(y+1)*ink.width])
        if (count >= 3) != (len(edges) % 2 == 1):
            edges.append(y)
    if not edges:
        return None
    top, end = max(zip(edges[::2], edges[1::2]), key=lambda pair: pair[1]-pair[0])
    if end - top < ink.height * .40:
        return None
    return ink.crop((0, top, ink.width, end))


def _views(tile):
    lo, hi = tile.getextrema()
    if hi - lo < 35:
        return
    for fraction, height in ((.50, 24), (.35, 20), (.40, 16)):
        floor = lo + (hi-lo) * fraction
        enhanced = tile.point(lambda p: min(255, max(0, round(300*(p-floor)/max(1, hi-floor)))))
        yield enhanced.resize((round(height * tile.width / tile.height), height),
                              Image.Resampling.LANCZOS)
    line = _trim(tile)
    if line is not None:
        for height, ratio in ((16, 1.0), (21, 1.2), (18, 1.4), (14, 1.0)):
            width = min(235, round(height * ratio * line.width / line.height))
            yield line.resize((width, height), Image.Resampling.BICUBIC)


def _row(reader, im, box):
    scores = [reader.text.region(im, box, scale) for scale in (4, 3)]
    for view in _views(im.crop(box).convert("L")):
        scores.append(reader.text.region(view, (0, 0, *view.size), 3))
    # Multiple transforms of one image are correlated. Keep the original
    # confidence cutoff and suppress any disagreement above that cutoff.
    hits = [item[0] for item in scores if V._ok(item, V.KDA.pattern, 80)]
    return hits[0] if len(hits) >= 2 and len(set(hits)) == 1 else None


def read_rows(reader, image):
    """Return ten row slots in left-then-right order. Nulls are deliberate."""
    reader._check(image, image.size)
    cells = boxes(image)
    if len(cells) != 10:
        return EMPTY
    return _gate(tuple(_row(reader, image, box) for box in cells))


def _gate(rows):
    left = sum(v is not None for v in rows[:5])
    right = sum(v is not None for v in rows[5:])
    if min(left, right) < 2 or left + right < 7:
        return EMPTY
    return rows
