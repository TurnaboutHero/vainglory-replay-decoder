"""Local screen-side team totals, with no roster or account resolution."""
from __future__ import annotations

from dataclasses import dataclass
import re

import numpy as np
from PIL import Image

from . import read_archive as A


@dataclass(frozen=True)
class Window:
    box: tuple
    digits: int


def _groups(mask, gap):
    # Join strokes of a number or banner. Separate the adjacent gold column.
    spans = A._spans((mask.sum(0) >= 2))
    clusters = []
    for start,end in spans:
        if clusters and start-clusters[-1][1] <= gap:
            left,_,count = clusters[-1]
            clusters[-1] = left,end,count+1
        else:
            clusters.append((start,end,1))
    return clusters


def _find(im, layout):
    """Locate totals flanking the central banner on a confirmed score panel."""
    width = 1280
    extent = (width, round(im.height*width/im.width))
    gray = np.asarray(im.convert("L").resize(extent,Image.Resampling.BOX))
    if layout in ("desktop_3","desktop_5"):
        candidates = A._layouts(gray)
        if len(candidates) != 1:
            return (None,None)
        top,n,_ = candidates[0]
        if layout != "desktop_"+str(n):
            return (None,None)
        start,stop,gap = top+6,top+37,9
        min_h,max_h,min_gap,max_gap,pad = 17,25,10,20,4
    elif layout == "legacy_photo":
        small = im.size == (1280,576)
        top = max(0,round((extent[1]-720)/2))
        start,stop,gap = top+8,top+(52 if small else 62),16
        min_h,max_h,min_gap,max_gap,pad = 26,43,17,32,6
    else:
        return (None,None)
    mask = gray[start:stop,:] > 65
    groups = _groups(mask,gap)
    centres = [i for i,(a,b,_) in enumerate(groups) if a<=width//2<=b]
    if len(centres)!=1:
        return (None,None)
    c = centres[0]
    ll,rr,_ = groups[c]
    if not 22 <= rr-ll <= 128 or c < 2 or c+2 >= len(groups):
        return (None,None)
    out = []
    for offset in (-1,1):
        x,r,count = groups[c+offset]
        delta = ll-r if offset < 0 else x-rr
        # If a digit disappears, the gap to the adjacent gold label or
        # to the central banner becomes implausibly large. Never read the gold.
        u,v,bars = groups[c+2*offset]
        outside = x-v if offset < 0 else u-r
        lo,hi = (14,30) if layout.startswith("desktop") else (20,48)
        if (not 1<=count<=3 or not min_gap <= delta <= max_gap
                or not lo <= outside <= hi or not 28 <= v-u <= 110 or bars < 3):
            out.append(None)
            continue
        ys = np.flatnonzero(mask[:,x:r].sum(1)>=2)
        if not len(ys):
            out.append(None)
            continue
        y,b = start+int(ys[0]),start+int(ys[-1])+1
        if not min_h <= b-y <= max_h or not .20 <= (r-x)/(b-y) <= 2.6:
            out.append(None)
            continue
        if x-pad < 0 or r+pad > width or y-pad < 0 or b+pad > extent[1]:
            out.append(None)
            continue
        out.append(Window(A.remap((x-pad,y-pad,r+pad,b+pad),extent,im.size),count))
    return tuple(out)


def _agree(records, count):
    # Count distinct sizes AND both rendering methods, not repetitions.
    strong = [(s,m,v) for s,m,v,c in records if c>=80 and v]
    if len(strong)<3 or len({s for s,m,v in strong})<2 or len({m for s,m,v in strong})<2:
        return None
    strings = {v for s,m,v in strong}
    if len(strings) != 1:
        return None
    value = next(iter(strings))
    if not re.fullmatch(r"0|[1-9][0-9]{0,2}",value) or len(value)!=count:
        return None
    return int(value)


def _digits(reader, im, win):
    if win is None:
        return None
    ink = im.crop(win.box).convert("L")
    records = []
    for h in (16,20,24):
        tile = ink.resize((round(ink.width*h/ink.height),h),Image.Resampling.LANCZOS)
        for binary in (False,True):
            text,conf = reader.digit.region(tile,(0,0,*tile.size),3,binary)
            records.append((h,binary,text,conf))
    return _agree(records,win.digits)


def read(reader, im):
    """Use only an image and the frozen layout. No names, inferred scores or time."""
    board = A.analyze(reader,im)
    windows = _find(im,board.layout) if board.state == "rows" else (None,None)
    values = tuple(_digits(reader,im,w) for w in windows)
    return board,windows,values


def summary(reader, im):
    board, windows, values = read(reader,im)
    n = sum(v is not None for v in values)
    return {"state":("held","partial","both")[n], "layout":board.layout,
            "account_identified":False, "team_identity_confirmed":False,
            "source_size":list(im.size), "observations":[
                {"screen_side":side,"team_kills":value,
                 "source_box":list(win.box) if win is not None else None}
                for side,win,value in zip(("left","right"),windows,values,strict=True)]}
