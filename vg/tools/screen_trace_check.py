"""Conservative checks on already retained 1x HUD frames and local OCR candidates.

No acquisition, launching, external services or model downloads. A diagnostic
agreement is never an independent final-score observation. The historical
adapter in the offline kit supplies images, clock readings and receipt hashes.
"""
from collections import Counter
import io
import os
import re
import subprocess

from vg.tools import screen_audit as audit
from vg.tools import screen_ingest as ingest
from vg.tools import screen_validation as screen


def tesseract(image, *, table=False, digits=None):
    data = io.BytesIO()
    image.save(data, "PNG")
    cmd = ["tesseract", "stdin", "stdout", "-l", "eng", "--psm", "11" if table else "7"]
    if digits is not None:
        cmd += ["-c", "tessedit_char_whitelist=" + digits]
    if table:
        cmd.append("tsv")
    result = subprocess.run(cmd, input=data.getvalue(), capture_output=True, timeout=20,
                            env=dict(os.environ, OMP_THREAD_LIMIT="1"))
    audit.require(result.returncode == 0, "local_ocr")
    return result.stdout.decode().strip()


def read_clock(image, box):
    """One configured crop, no target-based tuning or guess for illegible digits."""
    from PIL import Image, ImageOps
    audit.require(len(box) == 4 and all(audit.integer(v) for v in box)
                  and 0 <= box[0] < box[2] <= image.width and 0 <= box[1] < box[3] <= image.height,
                  "clock_crop")
    tile = image.crop(box).convert("L")
    values = sorted(tile.tobytes())
    threshold = values[(len(values) - 1) * 4 // 5]
    tile = tile.resize((tile.width * 8, tile.height * 8), Image.Resampling.BICUBIC)
    binary = tile.point(lambda v: 0 if v > threshold else 255)
    contrast = ImageOps.invert(ImageOps.autocontrast(tile))
    readings = set()
    for sample in (binary, contrast):
        value = tesseract(ImageOps.expand(sample, 16, fill=255), digits="0123456789:")
        if re.fullmatch(r"[0-9]{1,2}:[0-5][0-9]", value):
            readings.add(audit.seconds(value))
    return next(iter(readings)) if len(readings) == 1 else None


def trace_guard(samples, target, *, context):
    """Never sort, repair a skipped target, or infer a HUD clock from a playhead."""
    audit.require(audit.integer(target) and 2 <= len(samples) <= 128, "trace_size_or_target")
    seen, issues = set(), Counter()
    previous = None
    observed, both, read = 0, 0, 0
    if context != "sequential-1x":
        issues["not_sequential_1x"] += 1
    for row in samples:
        i, wall = row["index"], row["time_ms"]
        hud, head = row["hud_second"], row["playhead_second"]
        digest = row["sha256"]
        audit.require(audit.integer(i) and type(wall) is int and wall >= 0 and
                      isinstance(digest, str) and re.fullmatch("[0-9a-f]{64}", digest) and
                      all(x is None or audit.integer(x) for x in (hud, head)), "invalid_frame")
        if digest in seen:
            issues["duplicate_frame"] += 1
        seen.add(digest)
        if row["ready"] is None:
            issues["readiness_unattested"] += 1
        elif row["ready"] is not True:
            issues["not_ready"] += 1
        if row["stage"] != "replay_hud":
            issues["wrong_stage"] += 1
        read += (hud is not None) + (head is not None)
        if None in (hud, head):
            issues["unreadable_clock"] += 1
        elif hud != head:
            issues["clock_disagreement"] += 1
        else:
            both += 1
            observed += hud == target
        if previous:
            diff = i - previous["index"]
            if diff <= 0:
                issues["out_of_order_or_duplicate"] += 1
            elif diff > 1:
                issues["missing_acquisitions"] += diff - 1
            if wall <= previous["time_ms"]:
                issues["non_increasing_time"] += 1
            elif wall - previous["time_ms"] > 1000:
                issues["sampling_gap"] += 1
            if any(a is not None and b is not None and b < a for a, b in
                   [(previous["hud_second"], hud), (previous["playhead_second"], head)]):
                issues["clock_reversal"] += 1
            if diff == 1 and any(a is not None and b is not None and b - a > 1 for a, b in
                                 [(previous["hud_second"], hud), (previous["playhead_second"], head)]):
                issues["skipped_seconds"] += 1
        previous = row
    if not observed:
        issues["target_not_observed"] += 1
    return dict(status="rejected" if issues else "diagnostic_only", reasons=dict(issues),
                frames=len(samples), clock_fields=2 * len(samples), readable=read, concordant_pairs=both,
                unreadable=2 * len(samples) - read, target_observations=observed, can_score_capture=False)


def diagnose(view, observation):
    """Re-evaluate historic annotations. Keep invariant and time-sensitive evidence apart."""
    from vg.decoder_v2.hud_clock import HudClock
    from vg.decoder_v2.hud_trace import trace_report
    trace = trace_report(view, observation)
    clock = HudClock(view)
    cells, rows = [], []
    for sample, result in zip(observation["samples"], trace["samples"], strict=True):
        columns = {f: [] for f in (*audit.FIELDS, "gold_balance", "team_kills")}
        window = None if result["reasons"] else clock.window(sample["hud_second"])
        for key, readings in sample.get("readings", {}).items():
            for f, observed in readings.items():
                cell = window["fields"][key][f] if window else None
                status = "unavailable"
                if cell and cell["status"] == "stable":
                    predicted = cell["stable_value"]
                    if f == "gold_balance":
                        predicted = round(predicted)
                    status = "equal" if predicted == observed else "unequal"
                columns["cs" if f == "minion_kills" else f].append(status)
        for i, value in enumerate(sample.get("team_kills", [])):
            actual = window["team_kills"][i] if window else None
            columns["team_kills"].append("unavailable" if actual is None
                                          else "equal" if actual == value else "unequal")
        flat = [v for col in columns.values() for v in col]
        audit.require(len(flat) == result["observed_cells"], "trace_denominator")
        rows.append(dict(second=sample["hud_second"], totals=audit._counts(flat),
                         fields={k: audit._counts(col) for k, col in columns.items()},
                         blockers=result["reasons"], simultaneous_ticks=result["tick_ends"]))
        cells.extend(flat)
    return trace, dict(totals=audit._counts(cells), frames=rows,
                       edge_blockers=[row["reasons"] for row in trace["edges"]],
                       ordered=trace["ordered"], can_score_capture=False, independent_fields=0,
                       gold_rounding="nearest_even", basis="historical_stable_cells_only")


def candidate(image, players, expected_second, grid):
    """Check calibrated KDA cells and exact, unique name tokens on the same rows.

    Preserve the expected population even if no identity or terminal cue survives.
    This is a separate diagnostic. It never creates an attested observation.
    """
    from vg.ocr.tournament_ocr import Token, _parse_image
    from PIL import ImageOps
    width, height = image.size
    audit.require(len(players) == grid["rows"] * 2, "ocr_roster_size")
    boxes = screen._grid_cells(grid, [width, height])

    def tokenize(img):
        tokens = []
        lines = tesseract(img.resize((width*2, height*2)), table=True).splitlines()
        for line in lines[1:]:
            parts = line.split("\t", 11)
            if len(parts) != 12 or not parts[11].strip():
                continue
            x, y, w, h = [int(v)/2 for v in parts[6:10]]
            tokens.append(Token(parts[11].strip(), x+w/2, y+h/2, w, h, float(parts[10])/100))
        return tokens

    tokens = tokenize(image)
    contrast = tokenize(ImageOps.invert(ImageOps.autocontrast(image.convert("L"))))
    parsed = _parse_image(tokens, width, height)
    stage = ingest.classify_scoreboard_stage(tokens, parsed, width, height)
    alternate = _parse_image(contrast, width, height)
    secondary_stage = ingest.classify_scoreboard_stage(contrast, alternate, width, height)
    other = alternate["match_info"]
    info = parsed["match_info"]
    ok = (stage["status"] == "terminal_candidate" and audit.integer(expected_second)
          and info.get("duration_seconds") == expected_second
          and secondary_stage["status"] != "in_play_candidate"
          and other.get("duration_seconds") in (None, expected_second)
          and (other.get("result_display") is None or
               ingest._normalize(other["result_display"]) == ingest._normalize(info.get("result_display"))))
    known = {ingest._normalize(p.name) for p in players}
    audit.require(len(known) == len(players) and "" not in known, "ambiguous_candidate_roster")
    rows = {"left": [], "right": []}
    first_pass = {"left": [], "right": []}
    for side, cells in boxes.items():
        for box in cells:
            def hits(reading):
                return [ingest._normalize(t.text) for t in reading
                        if (t.x < width/2) == (side == "left") and box[1] <= t.y < box[3]
                        and t.x < box[0] and ingest._normalize(t.text) in known]

            primary, secondary = hits(tokens), hits(contrast)
            # Neither pass sees decoder values. A conflict, even in just one pass, withholds.
            names = set(primary + secondary)
            unique = len(names) == 1 and max(len(primary), len(secondary)) == 1
            tile = image.crop(box).convert("L")
            tile = tile.resize((tile.width*4, tile.height*4))
            text = tesseract(ImageOps.expand(ImageOps.invert(ImageOps.autocontrast(tile)), 16, fill=255),
                             digits="0123456789/")
            triple = list(map(int, text.split("/"))) if re.fullmatch("[0-9]{1,2}/[0-9]{1,2}/[0-9]{1,2}", text) else [None]*3
            values = dict(kills=triple[0], deaths=triple[1], assists=triple[2], minion_kills=None)
            first_pass[side].append(dict(name=primary[0] if len(primary) == 1 else None, **values))
            rows[side].append(dict(name=next(iter(names)) if unique else None, **values))
    baseline = ingest.candidate_alignment(first_pass, players)
    alignment = ingest.candidate_alignment(rows, players)
    counts = (alignment["comparison_counts"] if ok else {"withheld": 4 * len(players)})
    total = len(players)*4
    equal, unequal, withheld = (counts.get(k, 0) for k in ("equal", "unequal", "withheld"))
    audit.require(equal + unequal + withheld == total, "ocr_denominator")
    complete = ok and alignment["complete_ocr_roster_candidate"]
    before = baseline["comparison_counts"] if ok else {"withheld": total}
    audit.require(sum(before.values()) == total, "ocr_baseline_denominator")
    by_field = None
    if complete:
        by_name = {ingest._normalize(p.name): p for p in players}
        columns = {field: [] for field in audit.FIELDS}
        for side in rows.values():
            for row in side:
                player = by_name[row["name"]]
                for field in audit.FIELDS:
                    key = "minion_kills" if field == "cs" else field
                    observed, predicted = row[key], getattr(player, key)
                    support = player.field_status["minion_kills" if field == "cs" else "kda"]
                    if observed is None:
                        status = "not_observed"
                    elif support.status != "supported" or not audit.integer(predicted):
                        status = "unavailable"
                    else:
                        status = "equal" if predicted == observed else "unequal"
                    columns[field].append(status)
        by_field = {k: audit._counts(v) for k, v in columns.items()}
        for name, count in (("equal", equal), ("unequal", unequal), ("withheld", withheld)):
            audit.require(sum(v[name] for v in by_field.values()) == count, "ocr_field_denominator")
    return dict(status="candidate_only" if complete else "rejected", terminal_clock_candidate=ok,
                stage=stage["status"], full_mapping=complete, roster_size=len(players),
                exact_unique=alignment["exact_unique_identity_candidates"],
                sides_consistent=alignment["mapping_consistent"], independent_fields=0,
                baseline=dict(exact_unique=baseline["exact_unique_identity_candidates"],
                              expected=total, compared=total-before.get("withheld", 0),
                              equal=before.get("equal", 0), unequal=before.get("unequal", 0),
                              withheld=before.get("withheld", 0)),
                fields=by_field,
                diagnostic_only=dict(expected=total, compared=equal+unequal, equal=equal, unequal=unequal,
                                     withheld=withheld), accepted_for_index=False)
