"""Admission rules shared by the original replay host, supervisor and CLI.

These checks do not grant access. The isolated operator must authenticate the
adapter and independently pin the job, lease, measured runtime and provider.
No dynamic imports, executable commands, UI coordinates or network transport.
"""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import time

from vg.tools.native_frames import Blocked, HASH, document, encode, need, pin_window, sha, uint

READY_SCHEMA = "vg.native-host-ready.v1"
JOB_SCHEMA = "vg.native-replay-job.v1"
NS = 1_000_000_000


def measured_runtime(report):
    """Read the existing Linux host kit's measured smoke results, never its launchers."""
    x, wine = report.get("x11", {}), report.get("wow64_console", {})
    failures = []
    if type(x) is not dict:
        x = {}
    if type(wine) is not dict:
        wine = {}
    if "native_allowed" in report and report["native_allowed"] is not True:
        failures.append("observation_only_runtime")
    if (x.get("ready") is not True or x.get("stopped") is not True
            or x.get("geometry") != "1280x720x24"):
        failures.append("x11_socket_denied" if "Cannot establish any listening sockets" in
                        str(x.get("log", "")) else "private_display_unverified")
    if (report.get("prefix_initialized") is not True or wine.get("marker_ok") is not True
            or not uint(wine.get("exit")) or wine["exit"] != 0
            or report.get("temporary_directory_removed") is not True):
        failures.append("wine_socket_denied" if "socket: Operation not permitted" in
                        str(wine.get("log", "")) else "wow64_unverified")
    if not (report.get("linux_only") is True and report.get("game_network") is False
            and report.get("desktop_used") is False and report.get("game_client_started") is False):
        failures.append("runtime_scope_unverified")
    return failures


def capture_tools():
    """Passive inventory of the exact paths the Linux capture code uses."""
    missing = []
    for tool in ("xprop", "xwininfo", "xdotool", "xwd"):
        exe = Path("/usr/bin") / tool
        if not exe.is_file() or not os.access(exe, os.X_OK):
            missing.append("missing_" + tool)
    if not shutil.which("tesseract"):
        missing.append("missing_clock_reader")
    try:
        from PIL import Image  # noqa: F401
    except ImportError:
        missing.append("missing_image_reader")
    return missing


def host_problems(row):
    """An observation-only inventory can document blockers but never arm a replay."""
    if row.get("schema_version") == "vgr.linux_host.preflight.v1":
        reasons = ["observation_only_host"]
        client = row.get("client_check")
        if type(client) is not dict or client.get("reference_match") is not True:
            reasons.append("original_client_unverified")
        return reasons
    if row.get("schema") != READY_SCHEMA or row.get("backend") != "normal_read_only_open":
        return ["unsupported_host"]
    return []


def order_token(plan):
    """Private structured recording index, distinct from the decoder's scope."""
    return sha(("vgr-private-match-order-check-v1/segments/" + plan["order_sha256"]).encode())


def match_policy(plan, policy):
    need(type(policy) is dict and set(policy) == {"order_token", "sections", "team_size",
         "lead", "target", "nominal_seconds"}, "job_policy")
    need(policy["order_token"] == order_token(plan), "unrecognized_family")
    for key in ("sections", "team_size", "lead", "target", "nominal_seconds"):
        need(uint(policy[key]) and policy[key] == plan[key], "unexpected_recording_or_schedule")
    need(plan["route"] == "sequential-1x" and plan["seek_to"] is None and
         plan["finish"] == "require" and plan["request_result"] is True and
         plan["lead"] + 3 == plan["target"] and plan["projected_stable"] == 8*plan["team_size"],
         "unsafe_capture_plan")


def approach(lead, hud, playhead, *, opening=False):
    """Compare the observed pair, never interpolate a missing second or click late."""
    need(uint(lead, 86400) and uint(hud, 86400), "clock_error")
    need(hud <= lead and (not opening or hud == lead), "missed_scoreboard_open")
    if playhead is not None or hud == lead:
        need(uint(playhead, 86400) and playhead == hud, "clock_error")
    return hud == lead


def fresh_input(sample_start, now):
    """Do not send input based on a frame at least a display second old."""
    need(uint(sample_start) and uint(now) and 0 <= now-sample_start < NS,
         "stale_display_before_input")


def authorize_profile(lease, plan):
    """Require independently supplied, pinned evidence before the live handshake."""
    match_policy(plan, lease["policy"])
    need(isinstance(lease.get("runtime_sha256"), str) and HASH.fullmatch(lease["runtime_sha256"]),
         "runtime_not_pinned")
    need(all(lease.get(k) is True for k in (
        "normal_offline_boot_verified", "normal_open_verified", "host_control_verified",
        "dedicated_display_verified", "local_tools_verified", "provider_stop_verified",
    )), "unconfirmed_live_capabilities")


def scope_receipt(lease, lease_sha):
    return dict(schema=READY_SCHEMA, backend="normal_read_only_open", lease_sha256=lease_sha,
                session=lease["session"], provider_target_sha256=lease["provider_target_sha256"],
                plan_sha256=lease["plan_sha256"], client_sha256=lease["client_sha256"],
                adapter_sha256=lease["adapter_sha256"], runtime_sha256=lease["runtime_sha256"],
                source_sha256=lease["source_sha256"], window=pin_window(lease["window"]))


def watchdog_process(watch, lease, lease_sha):
    pid = watch.get("supervisor_pid")
    need(uint(pid, 2**31-1) and pid > 0 and pid != os.getpid() and
         watch.get("lease_sha256") == lease_sha and
         watch.get("provider_target_sha256") == lease["provider_target_sha256"] and
         watch.get("session") == lease["session"], "independent_supervisor_missing")
    return pid


def validate_ready(row, lease, lease_sha, supervisor_pid):
    from vg.tools.native_normal_binding import require_ready
    require_ready(row, lease, lease_sha)
    expected = scope_receipt(lease, lease_sha)
    need(set(row) == set(expected) | {"host_pid", "supervisor_pid", "ready_ns", "normal_ui"} and
         encode({k: row[k] for k in expected}) == encode(expected) and not host_problems(row),
         "wrong_host_session")
    pid = row["host_pid"]
    need(uint(pid, 2**31-1) and pid > 0 and uint(row["supervisor_pid"]) and
         row["supervisor_pid"] == supervisor_pid and
         len({pid, supervisor_pid, os.getpid(), lease["window"]["pid"]}) == 4,
         "host_process_not_independent")
    need(uint(row["ready_ns"]) and
         lease["start_mono_ns"] <= row["ready_ns"] <= time.monotonic_ns(), "host_clock")


def pulse(path):
    """Allow an atomic heartbeat replacement, never a changed immutable record."""
    try:
        return document(path)
    except Blocked as error:
        if error.code != "file_changed":
            raise
        return document(path)


def check_live(channel, lease, lease_sha, ready_sha):
    row = document(channel/"host-ready.json", ready_sha)
    supervisor = watchdog_process(pulse(channel/"watchdog.json"), lease, lease_sha)
    validate_ready(row, lease, lease_sha, supervisor)
    host_alive(channel, ready_sha, row)
    return supervisor


def host_alive(channel, ready_sha, row):
    """A running game is insufficient if its capture process died during a long wait."""
    beat = pulse(channel/"host-alive.json")
    need(beat.get("ready_sha256") == ready_sha and uint(beat.get("host_pid"))
         and beat["host_pid"] == row["host_pid"] and uint(beat.get("mono_ns"))
         and row["ready_ns"] <= beat["mono_ns"]
         and 0 <= time.monotonic_ns()-beat["mono_ns"] <= 5*NS, "host_not_live")
    return beat["mono_ns"]
