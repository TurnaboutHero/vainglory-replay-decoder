"""Read only under an explicit minion-icon gate on an archived score panel."""
from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np
from PIL import Image

from . import read_archive as A
from . import read_totals as T


@dataclass(frozen=True)
class Field:
    slot: str
    cs: int | None
    reason: str
    icon: tuple | None = None
    digits: tuple | None = None


def _shape(icon):
    """Two raised outer corners, bright forehead, lower eye band, tapered jaw."""
    h, w = icon.shape
    if min(h, w)<8 or not .77 <= w/h <= 1.23:
        return False
    y, x = np.mgrid[:h,:w]+.5
    y /= h
    x /= w
    edge = abs(x-.5)
    forehead = icon[(edge<.36)&(y>.21)&(y<.46)].mean()
    mid = icon[(y<.12)&(edge<.25)].mean()
    corners = min(icon[(y<.12)&(x<.17)].mean(), icon[(y<.12)&(x>.83)].mean())
    jaw = icon[(y>.81)&(edge<.20)].mean()
    lower_edges = icon[(y>.81)&(edge>.31)].mean()
    eyes = icon[(y>.52)&(y<.73)&(edge<.26)].mean()
    return bool(forehead > .86 and corners > .28 and corners-mid > .12
                and jaw-lower_edges > .37 and jaw > .57 and forehead-eyes > .045
                and .58 < icon.mean() < .89)


def _flat_cover(plane, pix):
    """A solid overlay can erase the final digit, leaving a convincing prefix."""
    if plane.size == 0:
        return True
    flat = np.ptp(plane, axis=0) == 0
    for left, right in A._spans(flat):
        if right - left < max(2, round(.10 * pix)):
            continue
        color = int(np.median(plane[:, left:right]))
        if color <= 2 or color >= 250:
            return True
        if left > 0 and right < plane.shape[1]:
            edges = [abs(int(np.median(plane[:, j])) - color) for j in (left - 1, right)]
            if min(edges) >= 5:
                return True
    return False


def _locate(im, layout, cell):
    """Obtain source-pixel rectangles using the immutable row anchor and local ink."""
    def held(reason, icon=None):
        return Field(cell.slot, None, reason, icon), 0
    if cell.source is None:
        return held("no_row")
    desk = layout in ("desktop_5", "desktop_3")
    compact = im.size == (1280, 576)
    if not desk and layout != "legacy_photo":
        return held("unsupported_layout")
    # Search distances from the frozen cell's left edge, in a 1280-wide view.
    # The narrow desktop and the mobile UI use different font/icon scales.
    if desk:
        start, end, unit = 143, 186, 8.8
    elif compact:
        start, end, unit = 192, 260, 11
    else:
        start, end, unit = 240, 310, 15.4
    scale = im.width/1280
    x, y, _, bottom = cell.source
    left, right = x+round(start*scale), min(im.width, x+round(end*scale))
    if not (0<=left<right<=im.width and 0<=y<bottom<=im.height
            and right-left<=240 and bottom-y<=96):
        return held("extent")
    tile = np.asarray(im.crop((left, y, right, bottom)).convert("L"))
    lo, hi = np.percentile(tile, (20, 92))
    if hi-lo<38:
        return held("contrast")
    norm = ((tile.astype(float)-lo)/(hi-lo)).clip(0, 1)
    mask = norm>.50
    clusters = A._spans(mask.sum(0)>=2)
    if not clusters:
        return held("no_icon")
    a, b = clusters[0]
    ys = np.flatnonzero(mask[:, a:b].sum(1)>=2)
    pix = scale*unit
    if not len(ys) or not .16*pix <= a <= 1.25*pix or not .77*pix <= b-a <= 1.23*pix:
        return held("icon_position")
    top, foot = int(ys[0]), int(ys[-1])+1
    if not (.76*pix<=foot-top<=1.25*pix and 0<top<foot<tile.shape[0]
            and abs(top+foot-tile.shape[0])<.73*pix and _shape(norm[top:foot, a:b])):
        return held("icon_shape")
    icon = (left+a, y+top, left+b, y+foot)
    # Compact panels have no confirmed positive exemplar. A number alone
    # cannot establish that any other mode, icon or terminal screen is CS.
    if compact:
        return held("compact_unsupported", icon)
    before = max(0, top-round(.29*pix))
    after = min(tile.shape[0], foot+round(.15*pix))
    # Check the expected field, including the area after the last visible glyph.
    margin = max(1, round(.15*pix))
    if _flat_cover(tile[before+margin:after-margin, b+1:], pix):
        return held("occlusion", icon)
    ink = norm[before:after, b+1:]
    groups = A._spans((ink>.65).sum(0)>=max(2, round(.13*pix)))
    if not 1 <= len(groups) <= 3:
        return held("digit_count", icon)
    first = groups[0][0]+1
    last = groups[-1][1]+1
    if not (.10*pix<=first<=.56*pix and last<=3.18*pix and b+last<tile.shape[1]):
        return held("digit_position", icon)
    for i, (l, r) in enumerate(groups):
        if not .12*pix<=r-l<=.98*pix:
            return held("digit_width", icon)
        if i and l-groups[i-1][1]>.77*pix:
            return held("digit_gap", icon)
        rows = np.flatnonzero((ink[:, l:r]>.52).sum(1)>=1)
        if not len(rows) or not .65*pix<=rows[-1]-rows[0]+1<=1.40*pix:
            return held("digit_height", icon)
    # Keep the icon outside the OCR window and clip adjacent gear/portrait art.
    pad = max(1, round(.19*pix))
    x1 = left+b+max(1, first-pad)
    x2 = min(right, left+b+last+pad)
    if x2-x1<3:
        return held("digits_missing", icon)
    area = (x1, y+before, x2, y+after)
    return Field(cell.slot, None, "candidate", icon, area), len(groups)


def _observe(reader, im, field, n):
    tile = im.crop(field.digits).convert("L")
    observations = []
    for h in (16, 18, 20, 22, 24):
        w = round(tile.width*h/tile.height)
        if not 2<=w<=240:
            return None
        view = tile.resize((w, h), Image.Resampling.LANCZOS)
        for binary in (False, True):
            text, conf = reader.digit.region(view, (0, 0,*view.size), 3, binary)
            observations.append((h, binary, text, conf))
    # Preserve the existing veto on any disagreement at confidence >=80.
    # Require observations from at least three heights in addition to both renderings.
    if len({h for h, _, value, score in observations if score>=80 and value})<3:
        return None
    return T._agree(observations, n)


def _read_board(reader, im, board):
    if board.state!="rows" or board.layout not in ("desktop_3", "desktop_5", "legacy_photo"):
        return ()
    found = {c.slot:_locate(im, board.layout, c) for c in board.cells}
    sides = [sum(f.icon is not None for f, _ in found.values() if f.slot.startswith(s)) for s in "LR"]
    out = []
    for c in board.cells:
        f, n = found[c.slot]
        if not n:
            out.append(f)
            continue
        # A missing K/D/A observation never supplies a CS value. If the K/D/A
        # is uncertain, demand the opposite row's icon at the same height.
        peer = found[("R" if c.slot[0]=="L" else "L")+c.slot[1:]][0]
        if min(sides)<2 or (not c.kda and (not peer.icon or
                abs((f.icon[1]+f.icon[3])-(peer.icon[1]+peer.icon[3])) > im.width/100)):
            out.append(Field(f.slot, None, "uncorroborated_row", f.icon, f.digits))
            continue
        value = _observe(reader, im, f, n)
        out.append(Field(f.slot, value, "read" if value is not None else "ocr_hold", f.icon, f.digits))
    return tuple(out)


def summary(reader, im):
    """Read a complete image, never a user-supplied layout or player mapping."""
    board = A.analyze(reader, im)
    rows = _read_board(reader, im, board)
    accepted = sum(f.cs is not None for f in rows)
    state = "held" if not accepted else "complete" if accepted==len(rows) else "partial"
    return dict(state=state, layout=board.layout, source_size=im.size, accepted=accepted,
                account_identified=False, team_identity_confirmed=False,
                observations=[asdict(f) for f in rows])
