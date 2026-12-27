"""Offline explicit capture-media ingestion; no live input or external OCR.

A selected decoded video frame is not a verified render/server tick. Source
bytes and source frame ordinal are retained independently of display clock.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import io
import json
from pathlib import Path
import sys
import time
import unicodedata

from vg.core.display_values import parse_display_evidence
from vg.core.replay_output import ReportInputs, validate_report_outputs
from vg.tools import screen_validation as sv


def _sha(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _normalize(name):
    return unicodedata.normalize("NFC", name).casefold().strip() if isinstance(name, str) else ""


def ingest(replay, media, screenshot, receipt, stage, *, frame_index=None, display_time=None):
    """Normalize explicit image or sequentially decode one local video frame."""
    from PIL import Image
    replay, media, screenshot, receipt = map(Path, (replay, media, screenshot, receipt))
    inputs = ReportInputs(files=(media,), replays=(replay,))
    validate_report_outputs(inputs, (screenshot, receipt))
    if screenshot.exists() or receipt.exists():
        raise FileExistsError("Use new output paths")
    source_sha, replay_scope = _sha(media), sv._scope(replay)
    if frame_index is None:
        with Image.open(media) as raw:
            if raw.format not in ("PNG", "JPEG") or getattr(raw, "n_frames", 1) != 1:
                raise ValueError("Use a single local PNG or JPEG")
            original_format = raw.format
            image = raw.convert("RGB")
        frame_info = None
        backend = "retained_image"
    else:
        import cv2
        if type(frame_index) is not int or not 0 <= frame_index <= 100_000:
            raise ValueError("Use bounded nonnegative decoded frame index")
        if media.suffix.lower() not in (".mp4", ".mkv", ".mov", ".avi", ".webm"):
            raise ValueError("Use a supported local video file")
        cap = cv2.VideoCapture(str(media))
        try:
            if not cap.isOpened():
                raise ValueError("Cannot decode local video")
            for ordinal in range(frame_index + 1):
                ok, frame = cap.read()
                if not ok:
                    raise ValueError("Video ended before requested decoded ordinal")
            reported_ms = float(cap.get(cv2.CAP_PROP_POS_MSEC))
            if not (0 <= reported_ms < float("inf")):
                reported_ms = None
            image = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
        finally:
            cap.release()
        original_format = None
        frame_info = dict(decoded_ordinal=frame_index, decoder_reported_ms=reported_ms,
                          exact_render_frame_verified=False, server_tick_verified=False,
                          display_clock_inferred=False)
        backend = "retained_video_frame"
    buf = io.BytesIO()
    image.save(buf, "PNG")
    inputs.recheck()
    if _sha(media) != source_sha or sv._scope(replay) != replay_scope:
        raise ValueError("Source changed after decode")
    capture = dict(source_sha256=source_sha, source_size=media.stat().st_size,
                   source_image_format=original_format, selected_frame=frame_info,
                   captured_at_utc=None, original_capture_time_unknown=True)
    sv._publish(inputs, screenshot, buf.getvalue())
    return sv.prepare(replay, screenshot, stage, receipt, backend=backend, capture=capture,
                      expected_scope=replay_scope, display_time=display_time,
                      expected_image_sha=sv._sha(buf.getvalue()))


def capture_series(replay, pid, directory, *, count=10, interval=1.0, delay=3.0):
    """Bounded unattended sampling of the explicitly foreground game window.

    Stops on the first switched window or unreadable image. No input,
    focus change, launch, or full desktop fallback. Independent stage/clock
    review happens afterward; sampled frames are not continuous video.
    """
    from PIL import ImageGrab
    replay, directory = Path(replay), Path(directory)
    if sys.platform != "win32" or type(pid) is not int or pid <= 0:
        raise ValueError("Requires Windows and explicit game PID")
    if type(count) is not int or not 1 <= count <= 120 or not 0.25 <= interval <= 10 or not 0 <= delay <= 30 or count*interval > 180:
        raise ValueError("Use at most 120 samples over at most 180 seconds")
    if directory.exists():
        raise FileExistsError("Use a new private directory")
    inputs = ReportInputs(replays=(replay,))
    validate_report_outputs(inputs,(directory,))
    scope = sv._scope(replay)
    directory.mkdir()
    time.sleep(delay)
    started = time.monotonic()
    rows = []
    status = "completed_samples"
    hwnd = None
    for n in range(count):
        try:
            current = sv._foreground(pid)
            if hwnd is None:
                hwnd = current
            if current != hwnd:
                raise RuntimeError("Game window changed")
            image = ImageGrab.grab(window=hwnd)
            if sv._foreground(pid) != hwnd:
                raise RuntimeError("Foreground switched")
            if image.convert("RGB").getbbox() is None:
                raise RuntimeError("Black or empty image")
            buf = io.BytesIO()
            image.save(buf,"PNG")
            data = buf.getvalue()
            name = f"sample-{n:03}.png"
            sv._publish(inputs,directory/name,data)
            rows.append(dict(filename=name,sha256=sv._sha(data),size=list(image.size),
                             wall_capture_utc=sv.utc_now(),elapsed_monotonic_seconds=time.monotonic()-started))
        except (ValueError,OSError,RuntimeError):
            status = "stopped_capture_guard"
            break
        if n+1 < count:
            time.sleep(max(0,started+(n+1)*interval-time.monotonic()))
    try:
        inputs.recheck()
        if scope != sv._scope(replay):
            raise ValueError("Source changed")
    except (ValueError,OSError):
        status = "reject_source_changed"
    manifest = dict(schema="vg.window-sample-series.v1",replay_scope=scope,pid=pid,status=status,
                    samples=rows,requested_count=count,requested_interval_seconds=interval,
                    stage="unclassified",capture_clock="elapsed_monotonic_wall_seconds",
                    continuous_video_verified=False,accepted_for_index=False)
    # The only intended output is a newly created private directory. If replay
    # changed, no sample is accepted as evidence; this manifest records rejection.
    sv._publish(inputs,directory/"series.json",sv._json(manifest))
    return manifest


def candidate_alignment(parsed, players):
    """Use unique exact OCR roster names and screen side only; not score matching.

    Partial name matches are reported but never interpreted as verified games.
    """
    by_name = {}
    for p in players:
        key = _normalize(p.name)
        if key:
            by_name.setdefault(key, []).append(p)
    rows = [(side, r) for side in ("left", "right") for r in parsed[side]]
    counts = Counter(_normalize(r.get("name")) for _, r in rows)
    matched, side_votes = [], {"left": set(), "right": set()}
    name_candidates, native_team_unavailable = 0, 0
    for side, row in rows:
        key = _normalize(row.get("name"))
        options = by_name.get(key, [])
        if key and counts[key] == 1 and len(options) == 1:
            p = options[0]
            name_candidates += 1
            # The native team byte is supported, while UI left/right is
            # intentionally unresolved. Derive the mapping only from unique
            # exact roster names, never from K/D/A.
            group = getattr(p,"team_id",None)
            support = getattr(p,"field_status",{}).get("team_id")
            if group in (1,2) and getattr(support,"status",None) == "supported":
                side_votes[side].add(group)
                matched.append((side,row,p))
            else:
                native_team_unavailable += 1
    group_counts=Counter(getattr(p,"team_id",None) for p in players)
    mapping_ok = (group_counts in ({1:3,2:3},{1:5,2:5}) and all(len(v) == 1 for v in side_votes.values()) and
                  len(set.union(*side_votes.values())) == 2)
    complete = mapping_ok and len(rows) == len(matched) == len(players)
    result = Counter(withheld=4 * (len(players) - len(matched)))
    for _, row, p in matched:
        for field, native in (("kills", "kills"), ("deaths", "deaths"), ("assists", "assists"),
                              ("minion_kills", "minion_kills")):
            observed, predicted = row.get(field), getattr(p, native)
            support = getattr(p,"field_status",{}).get("minion_kills" if field=="minion_kills" else "kda")
            if not mapping_ok or getattr(support,"status",None) != "supported" or type(observed) is not int or type(predicted) is not int:
                result["withheld"] += 1
            elif observed == predicted:
                result["equal"] += 1
            else:
                result["unequal"] += 1
    return dict(scope="ocr_candidate_only", expected_players=len(players), recognized_rows=len(rows),
                exact_unique_name_candidates=name_candidates, native_team_unavailable=native_team_unavailable,
                exact_unique_identity_candidates=len(matched), mapping_consistent=mapping_ok,
                complete_ocr_roster_candidate=complete, comparison_counts=dict(result),
                independent_player_identity_verified=False, accepted_for_index=False)


def raw_row_alignment(tokens,width,height,players):
    """Conservative exact raw OCR name token in a geometric KDA row.

    No fuzzy names, no score-derived identity. A numeric KDA token only
    identifies the row shape; its values never influence the association.
    """
    from vg.ocr.tournament_ocr import _cluster_rows, _extract_player_from_row, _is_kda
    names={_normalize(p.name) for p in players if p.name}
    parsed={}
    for side in ("left","right"):
        rows=_cluster_rows([t for t in tokens if (t.x<width/2)==(side=="left")],height)
        parsed[side]=[]
        for row in rows:
            if sum(_is_kda(t.text) is not None for t in row)!=1:
                continue
            found={_normalize(t.text) for t in row}&names
            if len(found)!=1:
                continue
            value=_extract_player_from_row(row)
            value["name"]=next(iter(found))
            parsed[side].append(value)
    report=candidate_alignment(parsed,players)
    report["method"]="geometric_row_exact_raw_name_token"
    return report


def classify_scoreboard_stage(tokens, parsed, width, height):
    """Detect explicit terminal evidence; missing terminal cues never permit EOF.

    A surrender button is not an end banner. Language/OCR uncertainty leads
    to withheld, not a guess based on file name, declared stage, or score.
    """
    from vg.ocr.tournament_ocr import _is_kda
    rows=[t for t in tokens if _is_kda(t.text)]
    last=max((t.y for t in rows),default=height)
    footer={_normalize(t.text) for t in tokens if t.y>last}
    surrender={"surrender","投降","항복"}
    social={"social","社交","소셜"}
    close={"close","关闭","關閉","닫기"}
    in_play=bool(footer&surrender and footer&(social|close))
    info=parsed.get("match_info",{})
    result=info.get("result_display")
    time=info.get("duration_seconds")
    paired=any(t.x<width/2 for t in rows) and any(t.x>=width/2 for t in rows)
    if in_play:
        return dict(status="in_play_candidate",basis="surrender_action_and_footer",terminal_eof_permitted=False)
    if paired and isinstance(result,str) and result and type(time) is int and time>=0:
        return dict(status="terminal_candidate",basis="recognized_result_banner_and_aligned_clock",
                    terminal_eof_permitted=True)
    return dict(status="unclassified",basis="no_unambiguous_terminal_banner_and_clock",
                terminal_eof_permitted=False)


def ocr_align(replay,screenshot,receipt_file,output,*,language="ko",reader=None):
    from vg.decoder_v2.player_state import decode_player_state
    from vg.ocr.tournament_ocr import _parse_image,_tokenize
    replay,screenshot,receipt_file,output=map(Path,(replay,screenshot,receipt_file,output))
    inputs=ReportInputs(files=(screenshot,receipt_file),replays=(replay,))
    receipt=sv._validate(replay,screenshot,receipt_file)
    if receipt["capture_stage"] not in ("final_screen","mid_scoreboard"):
        raise ValueError("OCR roster candidate requires scoreboard stage")
    if reader is None:
        import easyocr
        reader=easyocr.Reader(["en"] if language=="en" else [language,"en"],gpu=False,verbose=False,download_enabled=False)
    tokens=_tokenize(reader.readtext(str(screenshot)))
    state=decode_player_state(replay)
    size=receipt["image_size"]
    parsed=_parse_image(tokens,*size)
    stage=classify_scoreboard_stage(tokens,parsed,*size)
    permitted=(receipt["capture_stage"]=="final_screen" and stage["terminal_eof_permitted"])
    report=dict(schema="vg.screen-ocr-roster-candidates.v1",capture=receipt,
                native_support=state.support_status,stage_classification=stage,
                comparison_status="candidate_only" if permitted else "withheld_stage",
                parsed_name_candidate=candidate_alignment(parsed,state.players) if permitted else None,
                raw_name_token_candidate=raw_row_alignment(tokens,*size,state.players) if permitted else None,
                withheld_fields=0 if permitted else len(state.players)*4,
                historical_or_new="not_asserted",review_required=True,accepted_for_index=False)
    inputs.recheck()
    sv._publish(inputs,output,sv._json(report))
    return report


def compare_frozen(replay, screenshot, receipt_file, prediction_file, observation_file, output, *, prediction_sha256):
    """Compare prior frozen EOF values only after manual complete roster check."""
    paths = tuple(map(Path, (screenshot, receipt_file, prediction_file, observation_file)))
    inputs = ReportInputs(files=paths, replays=(Path(replay),))
    receipt = sv._validate(Path(replay), paths[0], paths[1])
    if _sha(paths[2]) != prediction_sha256:
        raise ValueError("Frozen prediction digest does not match prior commitment")
    pred = parse_display_evidence(paths[2].read_bytes())
    obs = parse_display_evidence(paths[3].read_bytes())
    if obs.get("schema_version") != "vg.final-screen-observation.v1":
        raise ValueError("Unknown observation schema")
    if receipt["capture_stage"] != "final_screen" or obs.get("capture_stage") != "final_screen":
        raise ValueError("Frozen EOF prediction requires final-screen observation")
    if pred.get("schema") != "vgr.local-prediction-freeze.v1" or pred.get("scope") != receipt["replay_scope"]:
        raise ValueError("Frozen prediction replay scope mismatch")
    if receipt.get("declared_display_time") is not None and obs.get("duration_display") != receipt["declared_display_time"]:
        raise ValueError("Manual clock differs from capture declaration")
    if obs.get("replay_scope") != receipt["replay_scope"] or obs.get("screenshot_sha256") != receipt["screenshot_sha256"]:
        raise ValueError("Manual observation different scope or screen")
    if obs.get("terminal_screen_confirmed") is not True or obs.get("terminal_cue") not in ("victory_banner","defeat_banner","explicit_terminal_result_summary"):
        raise ValueError("Independent terminal screen confirmation and positive cue required")
    if obs.get("provenance", {}).get("transcription_method") != "manual_visual":
        raise ValueError("Independent manual visual transcription required")
    if obs.get("independently_checked_both_rosters") is not True:
        raise ValueError("Explicit independent roster check required")
    mapping = obs.get("screen_side_to_native_team_id")
    if not isinstance(mapping, dict) or set(mapping) != {"blue", "orange"} or any(type(v) is not int for v in mapping.values()) or set(mapping.values()) != {1,2}:
        raise ValueError("Independent distinct team-side mapping required")
    pp, oo = pred["players"], obs["players"]
    if not pp or not oo or any(type(p.get("native_actor_id")) is not int or p["native_actor_id"] <= 0 for p in pp) or any(type(p.get("entity_id_be")) is not int or p["entity_id_be"] <= 0 for p in oo):
        raise ValueError("Invalid recorded actor identities")
    # bool and float keys can compare equal to the numbered teams in a Counter.
    if any(type(p.get("team_id")) is not int for p in pp):
        raise ValueError("Recorded team IDs must be integers")
    # The report only carries this label. Distinct actors must remain distinguishable.
    labels = [p.get("key") for p in pp]
    if (any(not isinstance(k, str) or not k.strip() for k in labels)
            or len({k.strip() for k in labels}) != len(pp)):
        raise ValueError("Distinct nonempty frozen player labels required")
    team_counts = Counter(p.get("team_id") for p in pp)
    if team_counts not in ({1:3,2:3},{1:5,2:5}):
        raise ValueError("Require a complete standard 3v3 or 5v5 roster")
    pred_ids = {p["native_actor_id"]: p for p in pp}
    obs_ids = {p["entity_id_be"]: p for p in oo}
    if len(pred_ids) != len(pp) or len(obs_ids) != len(oo) or pred_ids.keys() != obs_ids.keys():
        raise ValueError("Complete nonduplicate recorded actor roster required")
    rows = []
    for key, p in pred_ids.items():
        o = obs_ids[key]
        if mapping.get(o.get("screen_side")) != p["team_id"]:
            raise ValueError("Screen-side roster conflicts with frozen prediction")
        fields = {}
        for field in ("kills", "deaths", "assists", "cs"):
            predicted, observed = p.get(field), o.get(field)
            support = p.get("fields", {}).get("minion_kills" if field == "cs" else "kda", {}).get("status")
            if (type(observed) is not int or observed < 0
                    or type(predicted) is not int or predicted < 0 or support != "supported"):
                status = "withheld"
            else:
                status = "equal" if predicted == observed else "unequal"
            fields[field] = dict(predicted=predicted, observed=observed, status=status)
        rows.append(dict(player=p["key"], fields=fields))
    counts = Counter(f["status"] for row in rows for f in row["fields"].values())
    report = dict(schema="vg.frozen-screen-comparison.v1", replay_scope=receipt["replay_scope"],
                  screenshot_sha256=receipt["screenshot_sha256"], prediction_sha256=_sha(paths[2]),
                  observation_sha256=_sha(paths[3]), decoder_commit=pred["decoder_commit"],
                  stage="final_screen", comparison_counts=dict(counts), rows=rows,
                  independent_visual_transcription="caller_attested", accepted_for_index=False,
                  verified_server_tick=False, match_result_authenticated=False)
    inputs.recheck()
    sv._publish(inputs, Path(output), sv._json(report))
    return report


def select_clock(replay, screenshot, receipt_file, output):
    """Report record-local tick candidates in the displayed whole second.

    No exact UI timestamp is inferred. Unknown or reversed projections are
    withheld. A frozen EOF report cannot be substituted for midgame state.
    """
    from vg.decoder_v2.match_timeline import decode_timeline
    from vg.decoder_v2.timeline_checks import MAX_GAP_SECONDS
    replay, screenshot, receipt_file, output = map(Path,(replay,screenshot,receipt_file,output))
    inputs = ReportInputs(files=(screenshot,receipt_file),replays=(replay,))
    receipt = sv._validate(replay,screenshot,receipt_file)
    if receipt["capture_stage"] == "final_screen" or receipt.get("declared_display_time") is None:
        raise ValueError("Use a midgame stage and independently read display clock")
    minute, second = map(int, receipt["declared_display_time"].split(":"))
    target = 60 * minute + second
    data = decode_timeline(replay)
    clock = data["clock"]
    ticks = clock["ticks"]
    eligible = clock.get("status") == "accepted" and not clock.get("projection_reversals") and bool(ticks)
    if eligible:
        candidates = [i for i, (_,_,t) in enumerate(ticks) if t is not None and target <= t < target+1]
        # A rounded display interval is not an exact game-clock cutoff.
        # Refuse a bucket crossed by a record gap or missing bracket.
        first = candidates[0] if candidates else 0
        last = candidates[-1] if candidates else 0
        eligible = bool(candidates) and first > 0 and last+1 < len(ticks) and all(
            0 <= ticks[i][1]-ticks[i-1][1] <= MAX_GAP_SECONDS for i in range(first,last+2))
    else:
        candidates = []
    report = dict(schema="vg.screen-clock-candidates.v1", capture=receipt,
                  display_second=target, status="candidate_interval" if eligible else "withheld",
                  ticks=[dict(local_tick=i,section=ticks[i][0],record_time=ticks[i][1],
                              projected_game_time=ticks[i][2]) for i in candidates] if eligible else [],
                  verified_render_frame=False, verified_server_tick=False, accepted_for_index=False)
    inputs.recheck()
    sv._publish(inputs,output,sv._json(report))
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("ingest")
    p.add_argument("replay", type=Path)
    p.add_argument("media", type=Path)
    p.add_argument("--screenshot", type=Path, required=True)
    p.add_argument("--receipt", type=Path, required=True)
    p.add_argument("--stage", required=True, choices=sv.STAGES)
    p.add_argument("--frame-index", type=int)
    p.add_argument("--display-time")
    p = sub.add_parser("compare-frozen")
    for name in ("replay", "screenshot", "receipt", "prediction", "observation", "output"):
        p.add_argument(name, type=Path)
    p.add_argument("--prediction-sha256", required=True)
    p = sub.add_parser("ocr-align")
    for name in ("replay","screenshot","receipt","output"):
        p.add_argument(name,type=Path)
    p.add_argument("--language",choices=("ko","en","ja","ch_sim","ch_tra"),default="ko")
    p = sub.add_parser("capture-series")
    p.add_argument("replay",type=Path)
    p.add_argument("directory",type=Path)
    p.add_argument("--pid",type=int,required=True)
    p.add_argument("--count",type=int,default=10)
    p.add_argument("--interval",type=float,default=1)
    p.add_argument("--delay",type=float,default=3)
    p = sub.add_parser("select-clock")
    for name in ("replay", "screenshot", "receipt", "output"):
        p.add_argument(name, type=Path)
    args = parser.parse_args(argv)
    try:
        if args.cmd == "ingest":
            ingest(args.replay, args.media, args.screenshot, args.receipt, args.stage,
                   frame_index=args.frame_index, display_time=args.display_time)
        elif args.cmd == "ocr-align":
            result=ocr_align(args.replay,args.screenshot,args.receipt,args.output,language=args.language)
            print(json.dumps({"status":result["comparison_status"],"stage":result["stage_classification"],"candidate":result["parsed_name_candidate"]}))
            return 1 if result["comparison_status"]=="withheld_stage" else 0
        elif args.cmd == "capture-series":
            result = capture_series(args.replay,args.pid,args.directory,count=args.count,interval=args.interval,delay=args.delay)
            print(json.dumps({"status":result["status"],"samples":len(result["samples"])}))
            return 1 if result["status"] != "completed_samples" else 0
        elif args.cmd == "select-clock":
            result = select_clock(args.replay,args.screenshot,args.receipt,args.output)
            print(json.dumps({"status":result["status"],"candidate_count":len(result["ticks"])}))
            return 1 if result["status"] == "withheld" else 0
        else:
            result = compare_frozen(args.replay, args.screenshot, args.receipt, args.prediction, args.observation, args.output,prediction_sha256=args.prediction_sha256)
            print(json.dumps(result["comparison_counts"]))
            return 1 if result["comparison_counts"].get("unequal") or result["comparison_counts"].get("withheld") else 0
    except (ValueError, OSError, RuntimeError, ImportError, KeyError, TypeError) as exc:
        print(f"screen ingest: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
