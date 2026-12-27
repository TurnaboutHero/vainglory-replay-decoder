"""One local operation from an approved replay host to a blinded scoreboard handoff.

This tool does not launch, patch, install or authorize a client, copy into a
practice slot, control a user desktop, contact a provider, or assume a match
is new. A separate approved normal read-only replay host is required.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import struct
import subprocess

from vg.core.replay_input import replay_sections
from vg.core.replay_output import ReportInputs
from vg.decoder_v2.hud_clock import HudClock
from vg.decoder_v2.record_inspection import Inspection
from vg.tools import native_bridge as bridge
from vg.tools import native_frames as frames
from vg.tools import screen_audit
from vg.tools.native_frames import (
    Blocked, HASH, document, encode, fresh, need, payload, pin_window, sha, uint,
)
from vg.tools.wine_practice_control import digest, private_dir


ROUTES = ("sequential-1x", "sequential-5x", "post-seek")
FINISH = ("auto", "require", "skip")
RESERVE = 120                # close and evidence preservation before the stop request
BURST_MS = 150               # request cadence, not measured throughput
MAX_BURST = 48
CLOCK_AGREEMENT_MS = 2000    # same-host UTC vs monotonic receipt consistency
FRAME_KEYS = {
    "index", "row", "received_sha256", "compressed", "before", "after", "stage",
    "start_ns", "end_ns", "hud_second", "playhead_second", "scrubber_total",
    "result_second", "terminal_cue", "in_play_controls", "rosters_checked",
    "speed", "seek_id", "ready", "observed_record_us", "record_basis",
}
NS = bridge.NS


def clock_label(second):
    return f"{second//60}:{second%60:02d}"


def source_inventory(replay):
    """Reproduce the existing private acquisition fingerprint over actual ordered fragment bytes."""
    replay = Path(replay).absolute()
    private_dir(replay.parent)
    parts = replay_sections(replay, require_contiguous=True)
    need(1 <= len(parts) <= 1000 and
         sum(p.stat().st_size for _, p in parts) <= 256*1024**2, "recording_limits")
    order = hashlib.sha256(b"vgr-fragment-order-v1\0")
    base = replay.name[:-6]
    for i, p in parts:
        need(not p.is_symlink() and p.name == f"{base}.{i}.vgr", "ambiguous_fragment_name")
        raw = payload(p, 32*1024**2)
        order.update(struct.pack(">II", i, len(raw)) + hashlib.sha256(raw).digest())
    return len(parts), order.hexdigest()


def bracket(w):
    """Never present projected record evidence as the observed render timestamp."""
    return {key: {k: w[key][k] for k in ("tick", "section", "seq", "record_time",
                                         "projected_time", "anchor")}
            for key in ("left", "last", "following")}


def stable_count(window):
    return sum(cell["status"] == "stable" for fields in window.get("fields", {}).values()
               for k, cell in fields.items() if k != "gold_balance")


def build_plan(replay, target, route, finish, seek_to=None):
    need(route in ROUTES and finish in FINISH, "plan_mode")
    need((route == "post-seek") == (seek_to is not None), "unexpected_seek")
    need(route == ROUTES[0] or finish == "skip", "scout_must_skip_result")
    inputs = ReportInputs(replays=(replay,))
    count, order = source_inventory(replay)
    view = Inspection(replay)
    clock = HudClock(view)
    need(not clock.blockers and len(view.book) > 0 and len(clock.teams) in (6, 10), "recording_coverage")
    end = view.book.position(len(view.book)-1)
    need(all(p is not None and math.isfinite(p) and 0 < p <= 86400
             for p in (end.record_time, end.projected_time)), "unavailable_record_clock")
    total = int(end.projected_time)
    capacity = 4*len(clock.teams)
    if target == "auto":
        # Preselect the first stable early interval, without looking at any observed counter.
        limit = min(180, total - 1)
        begin = 45 if limit >= 45 else 2
        target = next((s for s in range(begin, limit+1)
                       if stable_count(clock.window(s, context=route)) == capacity), None)
        need(target is not None, "no_stable_early_interval")
    need(uint(target) and 2 <= target < total, "target_outside_recording")
    if seek_to is not None:
        need(uint(seek_to) and 0 < seek_to < target-1, "seek_range")
    window = clock.window(target, context=route)
    need(not window["reasons"] and stable_count(window) > 0, "target_clock_barrier")
    # Software rendering can run slower than real time. This estimate is not a permission.
    nominal = math.ceil(max(end.record_time, end.projected_time))
    can_finish = bridge.READY + nominal + RESERVE < bridge.STOP
    need(finish != "require" or can_finish, "result_would_exceed_stop_budget")
    lead = max(1, target-3)
    speed = 5 if route == "sequential-5x" else 1
    need(bridge.READY + (target-(seek_to or 0))/speed + RESERVE < bridge.STOP,
         "target_would_exceed_stop_budget")
    view.recheck()
    inputs.recheck()
    return dict(schema="vg.local-replay-plan.v1", route=route, finish=finish,
                seek_to=seek_to, target=target, lead=lead, burst_ms=BURST_MS,
                max_burst=MAX_BURST, stage="mid_scoreboard", team_size=len(clock.teams)//2,
                scope=view.book.scope, order_sha256=order, sections=count,
                record_end=end.record_time, projected_end=end.projected_time,
                record_bracket=bracket(window), projected_stable=stable_count(window),
                nominal_seconds=nominal, request_result=finish != "skip" and can_finish,
                terminal_prediction_second=total, estimated_load_limit=bridge.READY,
                stop_at=bridge.STOP, hard_limit=bridge.MAXIMUM)


def plan_summary(plan):
    return {k: plan[k] for k in ("route", "sections", "target", "lead", "seek_to",
                                 "projected_stable", "team_size", "request_result",
                                 "nominal_seconds", "stop_at", "hard_limit")}


def check_source(replay, plan, inputs):
    try:
        need(source_inventory(replay) == (plan["sections"], plan["order_sha256"]),
             "source_changed")
        inputs.recheck()
    except (OSError, ValueError, RuntimeError) as error:
        raise Blocked("source_changed") from error


def prepare_job(args):
    need(args.allow_controlled_replay or args.validate_only, "approval_required")
    need(not (args.allow_controlled_replay and args.validate_only), "ambiguous_operation")
    need(all(HASH.fullmatch(x) for x in
             (args.plan_sha256, args.lease_sha256, args.client_sha256)), "explicit_pins_required")
    private_dir(args.plan.absolute().parent)
    plan = document(args.plan, args.plan_sha256)
    channel, output = bridge.exchange_paths(args.channel, args.out)
    for path in (args.replay, args.client, args.plan):
        need(not path.is_symlink() and path.is_file() and path.resolve() == path.absolute()
             and not path.resolve().is_relative_to(channel)
             and not path.resolve().is_relative_to(output), "unsafe_job_path")
    need(not output.is_relative_to(args.replay.parent.resolve()) and
         not channel.is_relative_to(args.replay.parent.resolve()), "interleaved_sources")
    lease = document(channel/"lease.json", args.lease_sha256)
    bridge.check_lease(lease, plan, args.client_sha256, args.plan_sha256, synthetic=args.synthetic)
    if not args.synthetic:
        from vg.tools.native_contract import check_live
        need(hasattr(args, "host_sha256"), "native_job_required")
        supervisor = check_live(channel, lease, args.lease_sha256, args.host_sha256)
    budget = bridge.Budget(lease)
    port = bridge.Exchange(channel, output, lease, args.lease_sha256, budget)
    if not args.synthetic:
        port.host_sha256 = args.host_sha256
        port.supervisor_pid = supervisor
    port.guard()
    need(digest(args.client) == args.client_sha256, "wrong_client")
    inputs = ReportInputs(files=(args.client, args.plan), replays=(args.replay,))
    actual = build_plan(args.replay, plan["target"], plan["route"], plan["finish"], plan["seek_to"])
    need(encode(plan) == encode(actual), "plan_no_longer_matches")
    check_source(args.replay, plan, inputs)
    if not args.synthetic:
        from vg.tools.native_job import require_readonly
        require_readonly(args.replay)
        need(sha(payload(args.job_path)) == args.job_sha256, "job_changed")
        need(sha(payload(channel/"runtime.json")) == lease["runtime_sha256"], "runtime_changed")
        need(check_live(channel, lease, args.lease_sha256, args.host_sha256) == supervisor,
             "supervisor_changed")
    port.guard()
    return plan, port, inputs


def _clock_values(row):
    for key in ("hud_second", "playhead_second", "scrubber_total", "result_second"):
        need(row[key] is None or uint(row[key], 86400), "clock_type")
    record = row["observed_record_us"]
    need((record is None and row["record_basis"] == "not_exposed") or
         (uint(record, 86400*10**6) and row["record_basis"] == "host_record_cursor"),
         "record_cursor_origin")
    need(type(row["rosters_checked"]) is bool and type(row["in_play_controls"]) is bool,
         "screen_attestation_type")
    need(row["scrubber_total"] is None or row["playhead_second"] is None or
         row["playhead_second"] <= row["scrubber_total"], "playhead_out_of_range")


def _continuity(previous, current):
    """Only dense acquisitions purport to cover successive display seconds."""
    errors = []
    if previous["pixel_sha256"] == current["pixel_sha256"]:
        errors.append("duplicate_pixels")
    if current["receipt_ms"]-previous["receipt_ms"] > 1000:
        errors.append("sample_gap")
    for key in ("hud_second", "playhead_second"):
        a, b = previous[key], current[key]
        if a is not None and b is not None and b < a:
            errors.append("clock_reversal")
        if a is not None and b is not None and b > a+1:
            errors.append("skipped_seconds")
    a, b = previous["observed_record_us"], current["observed_record_us"]
    if a is not None and b is not None and b < a:
        errors.append("record_reversal")
    return set(errors)


def result_fits(elapsed_ns, current, finish, coarse_rate):
    """Do not assume nominal 1x is real-time throughput on a software renderer."""
    if not math.isfinite(coarse_rate) or coarse_rate <= 0 or current is None or current >= finish:
        return False
    predicted_seconds = elapsed_ns/NS + (finish-current)*max(1.0, coarse_rate) + RESERVE
    return predicted_seconds < bridge.STOP


class Session:
    """The only state machine that issues actions. No practice clicks or focus changes."""
    def __init__(self, plan, exchange):
        self.plan, self.port = plan, exchange
        self.parent = exchange.output/"samples"
        self.parent.mkdir(mode=0o700)
        self.rows = []
        self.selected = {}
        self.problems = {"mid_scoreboard": set(), "final_screen": set()}
        self.speed, self.seek = 1, 0
        self.total = None
        self.open_confirmed = False
        self.goal = plan["target"]
        self.explore = plan["route"] != "sequential-1x"
        if self.explore:
            self.problems["mid_scoreboard"].add("exploration_only")

    def invoke(self, op, expected, timeout, **args):
        reply, start = self.port.call(op, timeout, **args)
        need(reply.get("state") == expected, "unexpected_" + op)
        return reply, start

    def stable_state(self, reply):
        need(uint(reply.get("speed")) and reply["speed"] == self.speed and
             uint(reply.get("seek_id")) and reply["seek_id"] == self.seek and
             reply.get("source_open") is True, "unexpected_speed_seek_or_source")

    def collect(self, op, stage, timeout, low, high, **args):
        expected = "mid_scoreboard" if op == "open_scoreboard" else stage
        reply, start = self.invoke(op, expected, timeout, **args)
        self.stable_state(reply)
        data = reply.get("frames")
        need(type(data) is list and low <= len(data) <= high, "missing_or_excess_frames")
        result = []
        for tick in data:
            self.port.guard()
            need(type(tick) is dict and set(tick) == FRAME_KEYS, "frame_schema")
            index = len(self.rows)+1
            need(uint(tick["index"]) and tick["index"] == index and
                 tick["stage"] == stage and tick["ready"] is True, "frame_order_or_stage")
            need(uint(tick["speed"]) and tick["speed"] == self.speed and
                 uint(tick["seek_id"]) and tick["seek_id"] == self.seek, "frame_route")
            need(pin_window(tick["before"]) == pin_window(tick["after"]) ==
                 self.port.lease["window"], "window_swapped")
            need(uint(tick["start_ns"]) and uint(tick["end_ns"]) and
                 start <= tick["start_ns"] <= tick["end_ns"] <= reply["observed_ns"],
                 "stale_or_future_frame")
            if op == "open_scoreboard":
                from vg.tools.native_contract import fresh_input
                stamp = reply.get("input_ns")
                need(uint(stamp) and tick["end_ns"] <= stamp <= reply["observed_ns"],
                     "bad_receipt_time")
                fresh_input(tick["start_ns"], stamp)
            need(type(tick["compressed"]) is bool and isinstance(tick["row"], str) and
                 "\n" not in tick["row"] and "\r" not in tick["row"], "frame_receipt")
            row = frames.row4(tick["row"])
            need(row[0] == index and row[2] >= bridge.MIN_FREE_KIB, "frame_index_or_disk")
            need(row[1] == (tick["end_ns"]-self.port.lease["start_mono_ns"])//NS,
                 "wrong_elapsed_time")
            need(document(self.port.channel/f"sample-{index:03d}.json") == tick,
                 "capture_reply_changed")
            wall_ms = (self.port.lease["start_utc_ns"] + tick["end_ns"] -
                       self.port.lease["start_mono_ns"]) // 1_000_000
            need(abs(wall_ms - row[-1]) <= CLOCK_AGREEMENT_MS, "wall_mono_disagreement")
            if self.rows:
                prior = self.rows[-1]
                need(tick["start_ns"] > prior["end_ns"] and row[3] > prior["receipt_ms"]
                     and row[1] >= prior["elapsed"], "acquisition_time_order")
            _clock_values(tick)
            if self.rows:
                need(tick["record_basis"] == prior["record_basis"], "record_cursor_changed")
                if tick["observed_record_us"] is not None and op != "settle":
                    need(tick["observed_record_us"] >= prior["observed_record_us"], "record_reversal")
            name = f"sample-{index:03d}.xwd" + (".gz" if tick["compressed"] else "")
            raw = payload(self.port.channel/name, frames.FILE_MAX)
            need(raw.startswith(b"\x1f\x8b") == tick["compressed"], "compression_receipt")
            rec = frames.keep_sample(self.parent, index, raw, tick["received_sha256"], row)
            rec.update(tick, command_id=self.port.count, capture_op=op)
            fresh(self.parent/f"{index:06d}"/"receipt.json", encode(rec))
            self.rows.append(rec)
            result.append(rec)
        return result

    def check_hud(self, row):
        a, b = row["hud_second"], row["playhead_second"]
        need(a is not None and b is not None and a == b, "hud_clock_inconsistent")
        need(row["scrubber_total"] is not None and row["scrubber_total"] > 0 and
             row["result_second"] is None and row["terminal_cue"] is None and
             row["in_play_controls"] is True, "hud_cues")
        if self.total is None:
            self.total = row["scrubber_total"]
        need(row["scrubber_total"] == self.total, "scrubber_total_changed")
        return a

    def drive(self):
        p, budget = self.plan, self.port.budget
        self.invoke("bind", "isolated_window", 10)
        opened, opening_ns = self.invoke("open_file", "loaded", 240,
                                sections=p["sections"], source="pinned_read_only_family")
        need(opened.get("opened_order_sha256") == p["order_sha256"] and
             opened.get("opened_scope") == p["scope"] and uint(opened.get("opened_sections")) and
             opened["opened_sections"] == p["sections"] and opened.get("source_read_only") is True,
             "file_open_not_proven")
        if self.port.lease["kind"] == "native":
            need(opened.get("normal_open_observed") is True and
                 opened.get("open_basis") in ("application_receipt", "confirmed_file_selection")
                 and uint(opened.get("observed_open_ns"))
                 and opening_ns <= opened["observed_open_ns"] <= opened["observed_ns"],
                 "file_open_not_observed")
        self.open_confirmed = True
        self.stable_state(opened)
        first = self.collect("play_1x", "replay_hud", 180, 1, 1, from_beginning=True)[0]
        start_second = self.check_hud(first)
        need(start_second <= 1, "not_from_beginning")
        if p["route"] == "sequential-5x":
            changed, _ = self.invoke("speed_5x", "playing", 15)
            self.speed = 5
            self.stable_state(changed)
        if p["route"] == "post-seek":
            goal = p["seek_to"]
            sought, _ = self.invoke("seek", "seeking", 15, target=goal)
            self.seek = self.port.count
            need(uint(sought.get("seek_id")) and sought["seek_id"] == self.seek and
                 sought.get("target") == goal and uint(sought["target"]), "seek_not_acknowledged")
            landed = self.collect("settle", "replay_hud", 45, 1, 1, seek_id=self.seek)[0]
            need(self.check_hud(landed) == goal, "wrong_seek_landing")
            start_second, first = goal, landed
        # Actual 1x play has started. Long waits are bounded by the same outer clock.
        self.port.mark_ready()
        lead = max(start_second+1, p["lead"])
        need(lead < self.goal, "target_already_passed")
        limit = min(bridge.STOP, max(20, 3*(lead-start_second)+20))
        advanced = self.collect("progress", "replay_hud", limit, 1, 1,
                                stop_at=lead, show_controls=True)[0]
        second = self.check_hud(advanced)
        need(start_second < second < self.goal and second >= lead, "wrong_progress_clock")
        if self.port.lease["kind"] == "native":
            need(second == lead, "missed_scoreboard_open")
        need(advanced["pixel_sha256"] != first["pixel_sha256"], "frozen_playback")
        rate = (advanced["end_ns"]-first["end_ns"]) / NS / (second-start_second)
        if not self.explore:
            need(rate >= 0.5 or second-start_second < 4, "progress_too_fast")
        if self.port.lease["kind"] == "native":
            verified = self.collect("open_scoreboard", "replay_hud", 8, 1, 1)[0]
            need(self.check_hud(verified) == lead, "missed_scoreboard_open")
        else:
            opened, _ = self.invoke("open_scoreboard", "mid_scoreboard", 8)
            self.stable_state(opened)
        shots = self.collect("burst", "mid_scoreboard", 12, 2, MAX_BURST,
                             target=self.goal, begin=second, through=self.goal+2,
                             requested_ms=BURST_MS, max_frames=MAX_BURST)
        closed, _ = self.invoke("close_scoreboard", "replay_hud", 8)
        self.stable_state(closed)
        self.assess_mid(shots, advanced)
        if p["request_result"]:
            latest = shots[-1]["hud_second"]
            if not result_fits(budget.sample(), latest, p["nominal_seconds"], rate):
                self.problems["final_screen"].add("insufficient_time_for_result")
            else:
                limit = max(1, int(budget.remaining()-20))
                result = self.collect("wait_result", "final_screen", limit, 1, 1,
                                      first_terminal_only=True)[0]
                self.assess_final(result)
        close, _ = self.invoke("close_replay", "closed", 10)
        need(close.get("source_open") is False, "replay_close_not_confirmed")

    def assess_mid(self, shots, advanced):
        problems = self.problems["mid_scoreboard"]
        previous = None
        eligible = []
        seen = set()
        for row in shots:
            a, b = row["hud_second"], row["playhead_second"]
            if row["terminal_cue"] is not None or row["result_second"] is not None or not row["in_play_controls"]:
                raise Blocked("wrong_scoreboard")
            if not row["rosters_checked"]:
                problems.add("roster_unchecked")
            if None in (a, b, row["scrubber_total"]):
                problems.add("obscured_clock")
            elif a != b or row["scrubber_total"] != self.total:
                problems.add("clock_disagreement")
            if row["pixel_sha256"] in seen:
                problems.add("duplicate_pixels")
            seen.add(row["pixel_sha256"])
            if previous is not None:
                problems.update(_continuity(previous, row))
            elif a is not None and a < advanced["hud_second"]:
                problems.add("clock_reversal")
            if a == b == self.goal:
                cursor = row["observed_record_us"]
                limits = self.plan["record_bracket"]
                if cursor is not None and not (round(limits["left"]["record_time"]*10**6)
                                               <= cursor < round(limits["following"]["record_time"]*10**6)):
                    problems.add("record_outside_bracket")
                eligible.append(row)
            previous = row
        if not eligible:
            problems.add("target_not_observed")
        if not any(r["hud_second"] is not None and r["hud_second"] < self.goal for r in shots):
            problems.add("missing_before")
        if not any(r["hud_second"] is not None and r["hud_second"] > self.goal for r in shots):
            problems.add("missing_after")
        if not problems:
            # First observed eligible frame only. Never pick the one whose decoded values agree.
            self.selected["mid_scoreboard"] = eligible[0]

    def assess_final(self, row):
        problems = self.problems["final_screen"]
        if (row["terminal_cue"] not in screen_audit.TERMINAL or row["in_play_controls"] or
                any(row[k] is not None for k in ("playhead_second", "hud_second", "scrubber_total"))):
            raise Blocked("wrong_terminal_screen")
        if not row["rosters_checked"]:
            problems.add("roster_unchecked")
        if row["result_second"] != self.plan["terminal_prediction_second"]:
            problems.add("terminal_clock_uncertain")
        if row["pixel_sha256"] in {r["pixel_sha256"] for r in self.rows[:-1]}:
            problems.add("duplicate_pixels")
        if not problems:
            self.selected["final_screen"] = row


def _blank_review(session, replay, stage, row):
    out = session.port.output
    image = frames.recovered_image(session.parent, row)
    source = "synthetic" if session.port.lease["kind"] == "synthetic" else "retained"
    media, form = out/(stage+".png"), out/(stage+".review.json")
    fresh(media, frames.png_bytes(image))
    observed = row["hud_second"] if stage == "mid_scoreboard" else row["result_second"]
    frozen = screen_audit.freeze(replay, media, form, stage=stage,
                                 clock=clock_label(observed), source=source)
    return dict(stage=stage, source=source, clock=clock_label(observed), index=row["index"],
                png_sha256=digest(media), original_xwd_sha256=row["xwd_sha256"],
                original_receipt_sha256=sha(encode(row)), **frozen)


def _after_stop(session, replay):
    """Do slow OCR and decoding only after stop confirmation. No prefilled answers."""
    handed = {}
    port = session.port
    ledger = payload(port.channel/"samples.tsv")
    need(frames.ledger(ledger) == [frames.row4(r["row"]) for r in session.rows], "ledger_mismatch")
    fresh(port.output/"samples.tsv", ledger)
    for name in ("stopped.json", "stop-now", "lease.json", "ready.json"):
        data = payload(port.channel/name)
        if name == "lease.json":
            need(sha(data) == port.lease_sha, "changed_lease")
        elif name == "stopped.json":
            ack = document(port.channel/name, sha(data))
            need(all(ack.get(k) == v for k,v in port.stop_binding.items()) and
                 ack.get("state") == "stopped" and ack.get("engine_closed") is True and
                 ack.get("provider_confirmed") is True, "changed_stop_receipt")
        fresh(port.output/name, data)
    trace = ["binding.json", "samples.tsv", "stopped.json", "stop-now", "lease.json", "ready.json"]
    if port.lease["kind"] == "native":
        from vg.tools.native_contract import measured_runtime
        host = payload(port.channel/"host-ready.json")
        need(sha(host) == port.host_sha256, "host_evidence_changed")
        runtime_pin = port.lease["runtime_sha256"]
        runtime = document(port.channel/"runtime.json", runtime_pin)
        need(not measured_runtime(runtime), "host_runtime_failed")
        fresh(port.output/"host-ready.json", host)
        # Keep the digest and verdict. Private runtime logs stay with the operator.
        fresh(port.output/"runtime-check.json", encode(dict(runtime_sha256=runtime_pin,
                                                            smoke_passed=True)))
        trace.extend(("host-ready.json", "runtime-check.json"))
    for index in range(1, port.count+1):
        trace.extend((f"request-{index:03d}.json", f"reply-{index:03d}.json"))
    bad_hud = False
    for row in session.rows:
        folder = session.parent/f"{row['index']:06d}"
        need(encode(row) == payload(folder/"receipt.json"), "changed_frame_metadata")
        image = frames.recovered_image(session.parent, row)
        if session.port.lease["kind"] == "native" and row["stage"] == "replay_hud":
            try:
                top, bottom = frames.read_hud(image)
                bad_hud |= (top is None or bottom is None or
                            (top, bottom) != (row["hud_second"], row["playhead_second"]))
                fresh(folder/"ocr.json", encode(dict(hud_second=top, playhead_second=bottom,
                                                      independent_truth=False)))
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
                bad_hud = True
    if bad_hud:
        session.problems["mid_scoreboard"].add("hud_ocr_not_confirmed")
    for stage, row in session.selected.items():
        if session.problems[stage]:
            continue
        try:
            handed[stage] = _blank_review(session, replay, stage, row)
        except (OSError, ValueError, RuntimeError, KeyError, ImportError, IndexError, TypeError):
            session.problems[stage].add("comparison_preconditions")
    private = dict(schema="vg.replay-capture-handoff.v1", scope=session.plan["scope"],
                   plan_sha256=session.port.lease["plan_sha256"], route=session.plan["route"],
                   receipt_hashes=[sha(encode(r)) for r in session.rows], forms=handed,
                   trace_hashes={name: sha(payload(port.output/name)) for name in trace},
                   independent_review_required=True, accepted_for_index=False)
    fresh(session.port.output/"handoff.json", encode(private))
    return sorted(handed)


SAFE_ERRORS = (OSError, RuntimeError, ValueError, KeyError, ImportError, IndexError,
               TypeError, ArithmeticError, SyntaxError, EOFError, subprocess.SubprocessError)


def masked(**result):
    return dict(schema="vg.native-capture-summary.v1", new_independent_games=0,
                verified_server_tick=False, automatic_ground_truth=False,
                accepted_for_index=False, **result)


def failure(error):
    return error.code if isinstance(error, Blocked) else (
        "operator_stop" if isinstance(error, KeyboardInterrupt) else "invalid_or_unavailable_input")


def run(args):
    plan, port, inputs = prepare_job(args)
    if args.validate_only:
        return masked(status="preflight_ready", actions=0, frames_retained=0,
                      source_kind=port.lease["kind"], plan=plan_summary(plan))
    session, stop, problem, reviewed = None, "unconfirmed", None, []
    try:
        port.claim()
        fresh(port.output/"plan.json", encode(plan))
        session = Session(plan, port)
        session.drive()
    except (*SAFE_ERRORS, KeyboardInterrupt) as error:
        problem = failure(error)
    finally:
        if port.claimed:
            try:
                stop = port.close()
            except (*SAFE_ERRORS, KeyboardInterrupt) as error:
                stop = "unconfirmed"
                problem = problem or failure(error)
    if not port.claimed:
        raise Blocked(problem or "claim_failed")
    if stop != "stopped_confirmed":
        problem = problem or "stop_not_verified"
    if session and not problem:
        try:
            check_source(args.replay, plan, inputs)
            reviewed = _after_stop(session, args.replay)
            check_source(args.replay, plan, inputs)
        except SAFE_ERRORS as error:
            problem = failure(error)
            reviewed = []
    issues = {k: sorted(v) for k, v in session.problems.items() if v} if session else {}
    rows = session.rows if session else []
    outcome = ("failed" if problem else "withheld" if not reviewed
               else "partial" if issues else "pending_independent_review")
    result = masked(status=outcome, reason=problem, stop=stop, route=plan["route"],
                    source_kind=port.lease["kind"], actions=port.count,
                    frames_retained=len(rows), frames_by_stage=dict(Counter(r["stage"] for r in rows)),
                    native_frames_reported_by_host=0 if args.synthetic else len(rows),
                    handoff=reviewed, withheld=issues,
                    source_host_attested=bool(session and session.open_confirmed),
                    record_cursor_frames=sum(row["observed_record_us"] is not None for row in rows),
                    aligned_hud_pairs=sum(row["hud_second"] is not None and
                                          row["hud_second"] == row["playhead_second"] for row in rows),
                    record_bracket_is_projection=True)
    fresh(port.output/"summary.json", encode(result))
    return result


def check_review(args):
    """Reuse the pinned prediction and separately committed independent review."""
    root = private_dir(args.out)
    summary = document(root/"summary.json")
    stage = args.stage
    need(summary["status"] in ("partial", "pending_independent_review")
         and summary["stop"] == "stopped_confirmed" and stage in summary["handoff"],
         "no_approved_handoff")
    plan = document(root/"plan.json", args.plan_sha256)
    handoff = document(root/"handoff.json", args.handoff_sha256)
    need(handoff["plan_sha256"] == args.plan_sha256 and
         handoff["scope"] == plan["scope"] and handoff["route"] == plan["route"] == "sequential-1x",
         "handoff_binding")
    keys = {"binding.json", "samples.tsv", "stopped.json", "stop-now", "lease.json", "ready.json"}
    if summary["source_kind"] == "native":
        keys.update(("host-ready.json", "runtime-check.json"))
    need(uint(summary["actions"], 16), "trace_length")
    for index in range(1, summary["actions"]+1):
        keys.update((f"request-{index:03d}.json", f"reply-{index:03d}.json"))
    need(set(handoff["trace_hashes"]) == keys and
         all(sha(payload(root/name)) == handoff["trace_hashes"][name] for name in keys),
         "trace_changed")
    receipts = handoff["receipt_hashes"]
    need(2 <= len(receipts) == summary["frames_retained"] <= MAX_BURST+4 and
         not (root/"samples").is_symlink(), "receipt_count")
    for number, expected_hash in enumerate(receipts, 1):
        row = document(root/"samples"/f"{number:06d}"/"receipt.json", expected_hash)
        need(row["index"] == number and row["speed"] == 1 and row["seek_id"] == 0, "frame_route")
        frames.recovered_image(root/"samples", row)
    item = handoff["forms"][stage]
    need(item["stage"] == stage and uint(item["index"]) and 1 <= item["index"] <= len(receipts)
         and receipts[item["index"]-1] == item["original_receipt_sha256"], "selected_receipt")
    source = "synthetic" if summary["source_kind"] == "synthetic" else "retained"
    need(item["source"] == source and summary["source_kind"] == document(root/"lease.json")["kind"],
         "source_label")
    rec = document(root/"samples"/f"{item['index']:06d}"/"receipt.json",
                   item["original_receipt_sha256"])
    need(rec["stage"] == stage and rec["index"] == item["index"] and
         rec["xwd_sha256"] == item["original_xwd_sha256"], "review_source")
    image = frames.recovered_image(root/"samples", rec)
    media = root/(stage+".png")
    from PIL import Image
    need(digest(media) == item["png_sha256"], "png_digest")
    with Image.open(media) as png:
        need(png.format == "PNG" and png.size == image.size and
             png.convert("RGB").tobytes() == image.tobytes(), "derivative_mismatch")
    need(source_inventory(args.replay) == (plan["sections"], plan["order_sha256"]),
         "review_recording_changed")
    report = screen_audit.check(args.replay, media, root/(stage+".review.json"),
                                stage=stage, clock=item["clock"], source=source,
                                plan_sha256=item["plan_sha256"], review_sha256=args.review_sha256)
    return report | dict(new_independent_games=0, record_basis=rec["record_basis"],
                         record_bracket_is_projection=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    sub = parser.add_subparsers(dest="cmd", required=True)
    plan = sub.add_parser("plan", allow_abbrev=False)
    plan.add_argument("replay", type=Path)
    plan.add_argument("--target", default="auto", help="display mm:ss or auto")
    plan.add_argument("--route", choices=ROUTES, default=ROUTES[0])
    plan.add_argument("--finish", choices=FINISH, default="auto")
    plan.add_argument("--seek-to", help="scouting only, mm:ss")
    plan.add_argument("--save", type=Path, required=True)
    live = sub.add_parser("job", allow_abbrev=False,
                          help="inspect one pinned Linux job or request its single 1x pass")
    live.add_argument("request", type=Path)
    live.add_argument("--sha256", required=True)
    live.add_argument("--allow-controlled-replay", action="store_true")
    job = sub.add_parser("run", allow_abbrev=False, help="low-level synthetic adapter checks")
    job.add_argument("replay", type=Path)
    for name in ("plan", "client", "channel", "out"):
        job.add_argument("--"+name, type=Path, required=True)
    for name in ("plan", "client", "lease"):
        job.add_argument("--"+name+"-sha256", required=True)
    job.add_argument("--validate-only", action="store_true")
    job.add_argument("--allow-controlled-replay", action="store_true")
    job.add_argument("--synthetic", action="store_true", help="requires a fixture-only lease")
    recover = sub.add_parser("recover", allow_abbrev=False)
    recover.add_argument("--channel", type=Path, required=True)
    recover.add_argument("--out", type=Path, required=True)
    recover.add_argument("--lease-sha256", required=True)
    review = sub.add_parser("review", allow_abbrev=False)
    review.add_argument("replay", type=Path)
    review.add_argument("--out", type=Path, required=True)
    review.add_argument("--stage", choices=screen_audit.STAGES, required=True)
    for name in ("plan", "handoff", "review"):
        review.add_argument("--"+name+"-sha256", required=True)
    args = parser.parse_args(argv)
    try:
        if args.cmd == "plan":
            dest = args.save.absolute()
            private_dir(dest.parent)
            need(dest.suffix == ".json" and not dest.is_relative_to(args.replay.parent.resolve()),
                 "private_plan_path")
            target = args.target if args.target == "auto" else screen_audit.seconds(args.target)
            seek = None if args.seek_to is None else screen_audit.seconds(args.seek_to)
            prepared = build_plan(args.replay, target, args.route, args.finish, seek)
            fresh(dest, encode(prepared))
            report = masked(status="planned", actions=0, frames_retained=0, plan=plan_summary(prepared))
        elif args.cmd == "job":
            from vg.tools import native_job
            report = native_job.run(args)
        elif args.cmd == "run":
            report = run(args)
        elif args.cmd == "review":
            report = check_review(args)
        else:
            report = masked(**bridge.recover(args.channel, args.out, args.lease_sha256))
    except (*SAFE_ERRORS, KeyboardInterrupt) as error:
        report = masked(status="blocked", reason=failure(error))
    print(json.dumps(report, sort_keys=True, allow_nan=False))
    if report["status"] in ("matched", "planned", "preflight_ready", "stopped_confirmed",
                            "pending_independent_review"):
        return 0
    if report["status"] in ("mismatch", "partial", "withheld"):
        return 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
