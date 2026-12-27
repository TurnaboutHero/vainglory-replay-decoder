"""Offline blind review of one retained scoreboard. No screen grab or client.

Freeze first without printing predictions. A separate reviewer reads the source,
records the roster, stage, clock and cells, and commits to the reviewed bytes.
Check repeats the prediction and compares against the two prior digests. These
digests protect the handoff, not the truthfulness or timing of an attestation.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from vg.core.display_values import parse_display_evidence
from vg.core.replay_input import replay_sections
from vg.core.replay_output import ReportInputs
from vg.decoder_v2 import match_timeline, player_state
from vg.tools import screen_ingest as ingest
from vg.tools import screen_validation as screen


SCHEMA = "vg.blind-scoreboard.v1"
FIELDS = ("kills", "deaths", "assists", "cs")
SIDES = ("blue", "orange")
STAGES = ("final_screen", "mid_scoreboard")
SOURCES = ("synthetic", "retained")
ATTEST = ("same_match_checked", "both_rosters_checked", "read_before_predictions",
          "read_without_ocr", "clock_read_on_screen")
TERMINAL = ("victory_banner", "defeat_banner", "explicit_terminal_result_summary")
MAX_JSON = 128 * 1024


class Rejected(ValueError):
    """Only fixed codes, never private details, reach the CLI."""

    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def require(ok, code):
    if not ok:
        raise Rejected(code)


def shape(obj, keys, code):
    require(isinstance(obj, dict) and set(obj) == set(keys), code)


def integer(x):
    return type(x) is int and 0 <= x < 2**31


def seconds(value):
    require(isinstance(value, str) and re.fullmatch(r"[0-9]{1,4}:[0-5][0-9]", value), "clock_format")
    minute, second = map(int, value.split(":"))
    return minute * 60 + second


def canonical(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode()


def _source_code():
    code = hashlib.sha256()
    for module in (player_state, match_timeline, ingest, screen):
        code.update(hashlib.sha256(Path(module.__file__).read_bytes()).digest())
    return code.hexdigest()


def _roster(state):
    require(state.support_status in ("supported", "partial"), "recording")
    players = state.players
    require(len(players) in (6, 10), "roster_size")
    n = len(players) // 2
    actors, names = set(), {}
    for p in players:
        require(all(p.field_status[k].status == "supported"
                    for k in ("name", "native_actor_id", "team_id")), "identity_support")
        key = ingest._normalize(p.name)
        require(key and key not in names, "ambiguous_name")
        require(integer(p.team_id) and p.team_id in (1, 2), "team_id")
        require(type(p.native_actor_id) is int and 0 < p.native_actor_id < 0xffffffff
                and p.native_actor_id not in actors, "actor_id")
        actors.add(p.native_actor_id)
        names[key] = p
    require(Counter(p.team_id for p in players) == {1: n, 2: n}, "team_size")
    return names


def _mid_predictions(replay, png, receipt, tmp, players, target):
    """Only stable values over the full bracket. Never substitute EOF or pick a best tick."""
    selected = ingest.select_clock(replay, png, receipt, tmp / "ticks.json")
    require(selected["status"] == "candidate_interval", "clock_coverage")
    data = match_timeline.decode_timeline(replay)
    ticks = data["clock"]["ticks"]
    require(data["team_status"] == "supported" and data["team_size"] * 2 == len(players),
            "timeline_roster")
    keys = [p["key"] for p in players]
    require([(p["key"], p["team"]) for p in data["players"]] ==
            [(p["key"], p["team_id"]) for p in players], "timeline_identity")
    first, last = (selected["ticks"][i]["local_tick"] for i in (0, -1))
    require(0 < first <= last < len(ticks) - 1 and
            ticks[first - 1][2] < target and ticks[last + 1][2] >= target + 1 and
            len({row[0] for row in ticks[first - 1:last + 2]}) == 1, "clock_bracket")
    values = {k: {} for k in keys}
    changed = set()
    for row in data["changes"]:
        if row["tick"] > last:
            break
        if "player" not in row:
            continue
        key = row["player"]
        for field, value in row["values"].items():
            f = "cs" if field == "minion_kills" else field
            if f in FIELDS:
                if row["tick"] >= first and values[key].get(f) != value:
                    changed.add((key, f))
                values[key][f] = value
    for p in players:
        for f in FIELDS:
            p[f] = None if (p["key"], f) in changed else values[p["key"]].get(f)


def _prepare(replay, media, tmp, stage, clock, source):
    from PIL import Image
    require(stage in STAGES and source in SOURCES, "capture_kind")
    target = seconds(clock)
    require(not replay.is_symlink() and not media.is_symlink(), "linked_source")
    sections = replay_sections(replay, require_contiguous=True)
    require(all(not p.is_symlink() for _, p in sections), "linked_section")
    with Image.open(media) as img:
        require(img.format in ("JPEG", "PNG") and getattr(img, "n_frames", 1) == 1 and
                160 <= img.width <= 8192 and 90 <= img.height <= 8192 and
                img.width * img.height <= 24_000_000, "screen_shape")
        low, high = img.convert("L").getextrema()
        require(low != high, "blank_screen")
    png, receipt = tmp / "normalized.png", tmp / "receipt.json"
    r = ingest.ingest(replay, media, png, receipt, stage, display_time=clock)
    require(screen._validate(replay, png, receipt) == r, "capture_receipt")
    state = player_state.decode_player_state(replay)
    coverage = state.query_timing["coverage"]
    require(state.replay_scope == r["replay_scope"] and coverage["starts_at_section_zero"]
            and not coverage.get("missing_section_ranges") and not coverage.get("duplicate_section_groups")
            and coverage["section_count"] == len(sections), "series_coverage")
    names = _roster(state)
    players = []
    for i, p in enumerate(state.players, 1):
        players.append(dict(
            native_actor_id=p.native_actor_id, team_id=p.team_id, key=f"P{i}",
            fields={k: {"status": p.field_status[k].status} for k in ("kda", "minion_kills")},
            kills=p.kills, deaths=p.deaths, assists=p.assists, cs=p.minion_kills))
    if stage == "final_screen":
        require(not coverage.get("unsupported_end_record_count")
                and [x.request_status for x in state.end_requests] == ["queued_request"], "terminal_record")
        # A conservative inclusion rule only. A withheld offset is not a decoder error.
        require(state.query_timing["clock_audit"]["game_time_mapping_valid"] and
                state.as_of_game_time is not None and int(state.as_of_game_time) == target,
                "terminal_clock")
    else:
        _mid_predictions(replay, png, receipt, tmp, players, target)
    prediction = dict(schema="vgr.local-prediction-freeze.v1" if stage == "final_screen"
                      else "vg.interval-prediction.v1", scope=r["replay_scope"],
                      decoder_commit=None, module_sha256=_source_code(), players=players)
    plan = dict(schema=SCHEMA, source=source, stage=stage, display_time=clock,
                replay_scope=r["replay_scope"], source_sha256=r["capture"]["source_sha256"],
                image_size=r["image_size"], team_size=len(players) // 2,
                prediction_sha256=screen._sha(canonical(prediction)))
    return plan, prediction, names, r


def freeze(replay, media, form, *, stage, clock, source):
    inputs = ReportInputs(files=(media,), replays=(replay,))
    with TemporaryDirectory() as folder:
        plan, _, _, _ = _prepare(replay, media, Path(folder), stage, clock, source)
    # Do not fill any assertion, name, side assignment, visible clock or value on behalf of the reader.
    review = dict(schema=SCHEMA, plan_sha256=screen._sha(canonical(plan)),
                  transcription_method=None, attestation=dict.fromkeys(ATTEST, False),
                  stage=None, clock=None, terminal_cue=None, in_play_controls=None,
                  screen_side_to_native_team_id=dict.fromkeys(SIDES),
                  players=[dict(screen_side=side, row=i, name=None, **dict.fromkeys(FIELDS))
                           for side in SIDES for i in range(1, plan["team_size"] + 1)])
    inputs.recheck()
    screen._publish(inputs, form, screen._json(review))
    return dict(status="plan_frozen", plan_sha256=review["plan_sha256"], team_size=plan["team_size"])


def _observation(doc, plan, names, receipt):
    shape(doc, {"schema", "plan_sha256", "transcription_method", "attestation", "stage", "clock",
                "terminal_cue", "in_play_controls", "screen_side_to_native_team_id", "players"},
          "review_shape")
    require(doc["schema"] == SCHEMA and doc["plan_sha256"] == screen._sha(canonical(plan)),
            "review_binding")
    require(doc["transcription_method"] == "manual_visual", "manual_required")
    shape(doc["attestation"], ATTEST, "attestation_fields")
    require(all(v is True for v in doc["attestation"].values()), "independent_review")
    require(doc["stage"] == plan["stage"], "screen_stage")
    require(seconds(doc["clock"]) == seconds(plan["display_time"]), "screen_clock")
    final = doc["stage"] == "final_screen"
    require((doc["terminal_cue"] in TERMINAL and doc["in_play_controls"] is False) if final else
            (doc["terminal_cue"] is None and doc["in_play_controls"] is True), "screen_cues")
    mapping = doc["screen_side_to_native_team_id"]
    shape(mapping, SIDES, "side_keys")
    require(all(type(v) is int for v in mapping.values()) and set(mapping.values()) == {1, 2},
            "side_mapping")
    rows = doc["players"]
    require(isinstance(rows, list) and len(rows) == len(names), "incomplete_roster")
    out, seen, positions = [], set(), set()
    for row in rows:
        shape(row, (*FIELDS, "screen_side", "name", "row"), "field_shape")
        side, pos, key = row["screen_side"], row["row"], ingest._normalize(row["name"])
        require(key in names and key not in seen, "unlinked_or_duplicate")
        require(side in SIDES and integer(pos) and 1 <= pos <= plan["team_size"]
                and (side, pos) not in positions, "row_position")
        p = names[key]
        require(mapping[side] == p.team_id, "side_conflict")
        seen.add(key)
        positions.add((side, pos))
        require(all(row[f] is None or integer(row[f]) for f in FIELDS), "counter_type")
        require(any(row[f] is not None for f in FIELDS), "empty_row")
        out.append(dict(entity_id_be=p.native_actor_id, screen_side=side,
                        **{f: row[f] for f in FIELDS}))
    return dict(schema_version="vg.final-screen-observation.v1" if final else "vg.mid-screen-observation.v1",
                capture_stage=doc["stage"], replay_scope=plan["replay_scope"],
                screenshot_sha256=receipt["screenshot_sha256"], duration_display=plan["display_time"],
                provenance=dict(transcription_method="manual_visual"),
                terminal_screen_confirmed=final, terminal_cue=doc["terminal_cue"],
                independently_checked_both_rosters=True, screen_side_to_native_team_id=mapping, players=out)


def _counts(labels):
    values = Counter(labels)
    shape_allowed = ("equal", "unequal", "unavailable", "not_observed", "rejected")
    require(not values.keys() - set(shape_allowed), "denominator_state")
    compared = values["equal"] + values["unequal"]
    return dict(expected=values.total(), compared=compared, withheld=values.total() - compared,
                **{key: values[key] for key in shape_allowed})


def _summary(columns, **extra):
    by_field = {f: _counts(columns[f]) for f in FIELDS}
    overall = _counts(v for f in FIELDS for v in columns[f])
    require(all(len(columns[f]) * len(FIELDS) == overall["expected"] for f in FIELDS),
            "denominator_size")
    return dict(schema="vg.masked-scoreboard-check.v1", totals=overall, fields=by_field,
                accepted_for_index=False, verified_server_tick=False, match_authenticated=False,
                automatic_ground_truth=False, **extra)


def _compare(replay, folder, plan, pred, obs):
    if plan["stage"] == "final_screen":
        # Feed the existing #49/#55 comparator only after checking the independent binding.
        frozen, observed = folder / "pred.json", folder / "observed.json"
        frozen.write_bytes(canonical(pred))
        observed.write_bytes(canonical(obs))
        reference = ingest.compare_frozen(
            replay, folder / "normalized.png", folder / "receipt.json", frozen, observed,
            folder / "internal.json", prediction_sha256=plan["prediction_sha256"])
    else:
        reference = None
    actual = {row["entity_id_be"]: row for row in obs["players"]}
    columns = {f: [] for f in FIELDS}
    for i, p in enumerate(pred["players"]):
        for f in FIELDS:
            observed = actual[p["native_actor_id"]][f]
            support = p["fields"]["minion_kills" if f == "cs" else "kda"]["status"]
            if observed is None:
                status = "not_observed"
            elif not integer(p[f]) or support != "supported":
                status = "unavailable"
            else:
                status = "equal" if p[f] == observed else "unequal"
            if reference is not None:
                original = reference["rows"][i]["fields"][f]["status"]
                expected = status if status in ("equal", "unequal") else "withheld"
                require(original == expected, "comparator_disagreement")
            columns[f].append(status)
    report = _summary(columns, stage=plan["stage"], source=plan["source"],
                      independent_review="synthetic" if plan["source"] == "synthetic"
                      else "manual_caller_attestation", screen_cues="manual_caller_attestation",
                      basis="recorded_end" if reference else "stable_bracket_only")
    totals = report["totals"]
    report["status"] = ("mismatch" if totals["unequal"] else "partial" if totals["withheld"]
                        else "matched")
    return report


def check(replay, media, form, *, stage, clock, source, plan_sha256, review_sha256):
    size = 0
    try:
        inputs = ReportInputs(files=(media, form), replays=(replay,))
        require(not form.is_symlink() and 0 < form.stat().st_size <= MAX_JSON, "review_size")
        raw = form.read_bytes()
        require(screen._sha(raw) == review_sha256, "review_digest")
        doc = parse_display_evidence(raw)
        with TemporaryDirectory() as temp:
            folder = Path(temp)
            plan, pred, names, receipt = _prepare(replay, media, folder, stage, clock, source)
            require(screen._sha(canonical(plan)) == plan_sha256, "plan_digest")
            size = len(names)
            obs = _observation(doc, plan, names, receipt)
            report = _compare(replay, folder, plan, pred, obs)
            inputs.recheck()
        return report
    except Rejected as error:
        reason = error.reason
    except (ValueError, OSError, RuntimeError, KeyError, TypeError, OverflowError, ImportError,
            IndexError, SyntaxError):
        reason = "invalid_input_or_unavailable_dependency"
    return _summary({f: ["rejected"] * size for f in FIELDS}, status="rejected", reason=reason,
                    roster_bound=bool(size), independent_review="none")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    sub = parser.add_subparsers(dest="cmd", required=True)
    for cmd in ("freeze", "check"):
        p = sub.add_parser(cmd, allow_abbrev=False)
        for key in ("replay", "media", "form"):
            p.add_argument(key, type=Path)
        p.add_argument("--source", choices=SOURCES, required=True)
        p.add_argument("--stage", choices=STAGES, required=True)
        p.add_argument("--clock", required=True)
        if cmd == "check":
            p.add_argument("--plan-sha256", required=True)
            p.add_argument("--review-sha256", required=True)
    args = vars(parser.parse_args(argv))
    method = args.pop("cmd")
    try:
        result = (freeze if method == "freeze" else check)(**args)
    except Rejected as exc:
        result = dict(status="rejected", reason=exc.reason)
    except (ValueError, OSError, RuntimeError, KeyError, TypeError, OverflowError, ImportError,
            IndexError, SyntaxError):
        result = dict(status="rejected", reason="invalid_input_or_unavailable_dependency")
    print(json.dumps(result, sort_keys=True, allow_nan=False))
    if result["status"] == "rejected":
        return 2
    return 0 if result["status"] in ("matched", "plan_frozen") else 1


if __name__ == "__main__":
    raise SystemExit(main())
