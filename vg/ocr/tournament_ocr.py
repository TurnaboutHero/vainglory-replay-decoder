#!/usr/bin/env python3
"""
OCR-based mapper for tournament result images to replay files.
Review the OCR candidates, player grouping and source pairing before importing any values.
"""

from __future__ import annotations

import argparse
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    import easyocr
except ImportError:
    easyocr = None


RESULT_WORDS = {"VICTORY", "DEFEAT", "勝利", "敗北", "胜利", "失败", "승리", "패배", "항복"}
UI_WORDS = {"REPLAY", "RATE", "SOCIAL", "FINISH", "SHARE"} | RESULT_WORDS
GOLD_LABEL = re.compile(r"[0-9]+(?:\.[0-9]+)?[ ]*[kK]")
CS_LABEL = re.compile(r"(?:CS\s*:?\s*[0-9]+|[0-9]+\s*CS)", re.IGNORECASE)


@dataclass
class Token:
    text: str
    x: float
    y: float
    w: float
    h: float
    conf: float


def _center(box: List[List[float]]) -> Tuple[float, float, float, float]:
    xs = [p[0] for p in box]
    ys = [p[1] for p in box]
    x = sum(xs) / len(xs)
    y = sum(ys) / len(ys)
    w = max(xs) - min(xs)
    h = max(ys) - min(ys)
    return x, y, w, h


def _normalize_text(text: str) -> str:
    cleaned = text.strip()
    cleaned = cleaned.replace("’", "'").replace("`", "'")
    cleaned = cleaned.replace("|", "/").replace("\\", "/")
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned


def _is_kda(text: str) -> Optional[str]:
    match = re.search(r"(\d{1,2})\s*/\s*(\d{1,2})\s*/\s*(\d{1,2})", text)
    if not match:
        return None
    return f"{match.group(1)}/{match.group(2)}/{match.group(3)}"


def _parse_time(text: str) -> Optional[int]:
    match = re.fullmatch(r"([0-9]{1,2}):([0-5][0-9])", text)
    if not match:
        return None
    minutes = int(match.group(1))
    seconds = int(match.group(2))
    return minutes * 60 + seconds


def _parse_int(text: str) -> Optional[int]:
    cleaned = re.sub(r"[^\d]", "", text)
    if not cleaned:
        return None
    try:
        return int(cleaned)
    except ValueError:
        return None


def _tokenize(results: List[Any]) -> List[Token]:
    tokens: List[Token] = []
    for box, text, conf in results:
        x, y, w, h = _center(box)
        tokens.append(Token(_normalize_text(text), x, y, w, h, conf))
    return tokens


def _cluster_rows(tokens: List[Token], height: int) -> List[List[Token]]:
    if not tokens:
        return []
    tokens = sorted(tokens, key=lambda t: t.y)
    threshold = max(18.0, height * 0.05)
    rows: List[List[Token]] = [[tokens[0]]]
    row_y = tokens[0].y
    for token in tokens[1:]:
        if abs(token.y - row_y) > threshold:
            rows.append([token])
            row_y = token.y
        else:
            rows[-1].append(token)
            row_y = sum(t.y for t in rows[-1]) / len(rows[-1])
    return rows


def _extract_player_from_row(tokens: List[Token]) -> Dict[str, Any]:
    name_parts: List[Tuple[float, str]] = []
    kda: Optional[str] = None
    gold_labels: List[str] = []
    cs_values: List[Optional[int]] = []

    for token in sorted(tokens, key=lambda t: t.x):
        text = token.text
        upper = text.upper()
        if not text or upper in UI_WORDS:
            continue

        kda_match = _is_kda(text)
        if kda_match:
            kda = kda_match
            prefix = re.sub(r"\s*/\s*", "/", text).split(kda_match, 1)[0].strip()
            if prefix:
                name_parts.append((token.x, prefix))
            continue

        if kda is not None:
            # An icon outside the OCR text can change the last column's meaning.
            if GOLD_LABEL.fullmatch(text):
                gold_labels.append(text)
            elif CS_LABEL.fullmatch(text):
                cs_values.append(_parse_int(text))
            continue

        if re.search(r"\w", text):
            name_parts.append((token.x, text))

    name_parts = sorted(name_parts, key=lambda x: x[0])
    name_text = " ".join(p[1] for p in name_parts).strip()
    name_text = name_text.replace(" ", "_")
    name_text = re.sub(r"__+", "_", name_text)
    name_text = name_text.strip("_")
    name_text = re.sub(r"\W+", "", name_text)
    segments = name_text.split("_")
    if len(segments) >= 3 and segments[0].isdigit() and len(segments[0]) <= 3 and segments[1].isdigit():
        name_text = "_".join(segments[1:])

    kills = deaths = assists = None
    if kda:
        parts = kda.split("/")
        if len(parts) == 3:
            kills, deaths, assists = (int(parts[0]), int(parts[1]), int(parts[2]))

    return {
        "name": name_text or None,
        "kills": kills,
        "deaths": deaths,
        "assists": assists,
        "gold": None,
        "gold_display": gold_labels[0] if len(gold_labels) == 1 else None,
        "minion_kills": cs_values[0] if len(cs_values) == 1 else None,
    }


def _header_stats(header: List[Token], banner: Token, side: int) -> Tuple[Optional[int], Optional[str]]:
    """Read the label and the single score between it and the banner."""
    row = [t for t in header if (t.x - banner.x) * side > 0
           and abs(t.y - banner.y) <= (t.h + banner.h) / 2]
    totals = [t for t in row if GOLD_LABEL.fullmatch(t.text)]
    if len(totals) != 1:
        return None, None
    counts = [t for t in row if (totals[0].x - t.x) * side > 0
              and re.fullmatch(r"[0-9]+", t.text)]
    score = _parse_int(counts[0].text) if len(counts) == 1 else None
    return score, totals[0].text


def _has_result_footer(tokens: List[Token], width: int, last_row: float) -> bool:
    # A surrender action is also available during play. Require both
    # post-match controls, on the same line below the scoreboard.
    rate = [t for t in tokens if t.text == "평가" and t.y > last_row]
    close = [t for t in tokens if t.text == "닫기" and t.y > last_row]
    return (len(rate) == len(close) == 1 and rate[0].x < width / 2 < close[0].x
            and abs(rate[0].y - close[0].y) <= (rate[0].h + close[0].h) / 2)


def _parse_match_info(tokens: List[Token], width: int, height: int) -> Dict[str, Any]:
    rows = [t for t in tokens if _is_kda(t.text)]
    first_row = min((t.y for t in rows), default=height)
    two_columns = any(t.x < width / 2 for t in rows) and any(t.x > width / 2 for t in rows)
    # The whole scoreboard may be vertically centered in the viewport.
    limit = height * 0.22
    header = [t for t in tokens if t.y < first_row and (two_columns or t.y < limit)]
    clocks = [t for t in header if _parse_time(t.text) is not None]
    clock = clocks[0] if len(clocks) == 1 else None
    banners = [t for t in header if t.text.upper() in RESULT_WORDS
               and abs(t.x - width / 2) <= t.w / 2]
    banner = banners[0] if len(banners) == 1 else None
    aligned = (clock and banner and banner.y < clock.y
               and abs(clock.x - banner.x) <= banner.w / 2)
    left = right = (None, None)
    if banner:
        left = _header_stats(header, banner, -1)
        right = _header_stats(header, banner, 1)
        padded = banner.y >= limit or (clock and clock.y >= limit)
        surrender = banner.text == "항복"
        if padded or surrender:
            complete = two_columns and aligned and left[0] is not None and right[0] is not None
            if not complete or (surrender and not _has_result_footer(tokens, width, max(t.y for t in rows))):
                banner = None
                left = right = (None, None)
    return {
        "duration_display": clock.text if clock else None,
        "duration_seconds": _parse_time(clock.text) if banner and aligned else None,
        "result_display": banner.text if banner else None,
        # The banner does not identify the viewer's team.
        "winner": None,
        "score_left": left[0],
        "score_right": right[0],
        "gold_display_left": left[1],
        "gold_display_right": right[1],
    }


def _parse_image(tokens: List[Token], width: int, height: int) -> Dict[str, Any]:
    usable = [t for t in tokens if t.text and t.text.upper() not in UI_WORDS]
    left_tokens = [t for t in usable if t.x < width * 0.5]
    right_tokens = [t for t in usable if t.x >= width * 0.5]

    left_rows = _cluster_rows(left_tokens, height)
    right_rows = _cluster_rows(right_tokens, height)

    left_players = []
    for row in left_rows:
        player = _extract_player_from_row(row)
        if player["name"] and player["kills"] is not None:
            left_players.append(player)

    right_players = []
    for row in right_rows:
        player = _extract_player_from_row(row)
        if player["name"] and player["kills"] is not None:
            right_players.append(player)

    left_players = sorted(left_players, key=lambda p: p["name"])
    right_players = sorted(right_players, key=lambda p: p["name"])

    return {
        "match_info": _parse_match_info(tokens, width, height),
        "left": left_players,
        "right": right_players,
    }


def _read_image_size(path: Path) -> Tuple[int, int]:
    from PIL import Image
    with Image.open(path) as im:
        return im.size


def build_mapping(root: Path) -> List[Tuple[Path, Path]]:
    pairs = []
    for img in root.rglob("result*"):
        if img.suffix.lower() not in {".png", ".jpg", ".jpeg"}:
            continue
        if "__MACOSX" in img.parts:
            continue
        vgrs = [p for p in img.parent.glob("*.0.vgr") if p.is_file()]
        if len(vgrs) != 1:
            continue
        pairs.append((img, vgrs[0]))
    return pairs


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="OCR tournament result images and map to replays.")
    parser.add_argument("root", help="Root folder with result images and .vgr files")
    parser.add_argument("--output", default="tournament_truth.json", help="Output truth JSON")
    parser.add_argument("--raw-output", default="tournament_ocr_raw.json", help="Raw OCR JSON")
    parser.add_argument("--gpu", action="store_true", help="Use GPU if available")
    parser.add_argument("--language", choices=("en", "ko", "ja", "ch_sim", "ch_tra"), default="en",
                        help="Read English or add a locally installed scoreboard language")
    args = parser.parse_args(argv)

    root = Path(args.root)
    if not root.exists():
        print(f"Path not found: {root}")
        return 1

    pairs = build_mapping(root)
    if not pairs:
        print("No unambiguous image and replay pairs found.")
        return 1
    if easyocr is None:
        print("easyocr is not installed.")
        return 1

    if args.language == "en":
        reader = easyocr.Reader(["en"], gpu=args.gpu, verbose=False)
    else:
        reader = easyocr.Reader([args.language, "en"], gpu=args.gpu, verbose=False, download_enabled=False)

    matches = []
    raw_dump = []

    for img, vgr in pairs:
        width, height = _read_image_size(img)
        results = reader.readtext(str(img))
        tokens = _tokenize(results)
        parsed = _parse_image(tokens, width, height)

        raw_dump.append({
            "result_image": str(img),
            "match_info": parsed["match_info"],
            "tokens": [
                {
                    "text": t.text,
                    "x": float(t.x),
                    "y": float(t.y),
                    "w": float(t.w),
                    "h": float(t.h),
                    "conf": float(t.conf),
                }
                for t in tokens
            ],
        })
        if parsed["match_info"]["result_display"] is None:
            raw_dump[-1]["review_reason"] = "unconfirmed_screen"
            continue
        names = [p["name"].casefold() for p in parsed["left"] + parsed["right"]]
        if len(set(names)) != len(names):
            # The legacy player map is keyed by name and cannot encode this roster.
            raw_dump[-1]["review_reason"] = "duplicate_player_name"
            continue

        players: Dict[str, Any] = {}
        for side in ("left", "right"):
            for player in parsed[side]:
                players[player["name"]] = {
                    "team": side,
                    "hero_name": "Unknown",
                    "kills": player["kills"],
                    "deaths": player["deaths"],
                    "assists": player["assists"],
                    "gold": player["gold"],
                    "gold_display": player["gold_display"],
                    "minion_kills": player["minion_kills"],
                }

        matches.append({
            "replay_name": vgr.stem.rsplit(".", 1)[0],
            "replay_file": str(vgr),
            "result_image": str(img),
            "match_info": parsed["match_info"],
            "players": players,
        })

    Path(args.output).write_text(json.dumps({"matches": matches}, indent=2), encoding="utf-8")
    Path(args.raw_output).write_text(json.dumps({"images": raw_dump}, indent=2), encoding="utf-8")
    print(f"Wrote {len(matches)} candidate matches to {args.output}. "
          f"Kept {len(raw_dump) - len(matches)} screens for review in {args.raw_output} only.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
