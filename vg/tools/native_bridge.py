"""Fail-closed, local replay-host protocol. No cloud API, network, process launch or input.

An independently authorized host must implement this interface. A reply is
an attestation, not proof the sender is an authentic game. Control and media
live in a fresh 0700 exchange directory, on the SAME Linux monotonic clock.
"""
from __future__ import annotations

import re
import secrets
import shutil
import time

from vg.tools.native_frames import (
    Blocked, HASH, document, encode, fresh, need, payload, pin_window, refresh, sha, uint,
)
from vg.tools.wine_practice_control import private_dir


NS = 1_000_000_000
READY, STOP, ESCALATE, MAXIMUM = 540, 1800, 1980, 2100
MIN_FREE_KIB = 1024*1024
TIMEOUT = {"bind": 10, "open_file": 240, "play_1x": 180, "speed_5x": 15,
           "seek": 15, "settle": 45, "progress": STOP, "open_scoreboard": 8,
           "burst": 12, "close_scoreboard": 8, "wait_result": STOP, "close_replay": 10}
ALLOWED = frozenset(TIMEOUT)
REQUIRED = ("authorized", "source_read_only", "offline_only", "no_paid_use", "meter_checked",
            "independent_cutoff_armed", "stop_access_tested", "isolated_window",
            "read_only_open_supported", "fresh_profile", "engine_original", "target_pinned",
            "meter_current", "paid_usage_blocked", "watchdog_separate",
            "controller_survives_stop", "evidence_survives_stop", "shared_monotonic_clock")
COMMON = ("session", "source_sha256", "client_sha256", "plan_sha256", "adapter_sha256",
          "provider_target_sha256", "kind")


def check_lease(lease, plan, client_sha, plan_sha, *, synthetic):
    """The independent owner/controller supplies pins, not a self-issued CLI grant."""
    need(lease.get("schema") == "vg.local-replay-lease.v1", "missing_lease")
    need(lease.get("kind") == ("synthetic" if synthetic else "native"), "engine_kind")
    need(all(isinstance(lease.get(k), str) and HASH.fullmatch(lease[k]) for k in COMMON[:-1]),
         "bad_lease_identity")
    need(sha(encode(plan)) == plan_sha, "canonical_plan")
    need(lease["source_sha256"] == plan["order_sha256"] and
         lease["client_sha256"] == client_sha and lease["plan_sha256"] == plan_sha,
         "lease_not_for_this_run")
    need(all(lease.get(k) is True for k in REQUIRED), "missing_approval_or_guard")
    need(lease.get("provider") in (("fixture",) if synthetic else ("dot-linux", "codespace")),
         "provider")
    free = lease.get("remaining_free_seconds")
    need(uint(free, 60*3600) and free >= MAXIMUM, "free_budget")
    need(all(uint(lease.get(k)) and lease[k] > 0 for k in
             ("start_utc_ns", "start_mono_ns", "cutoff_utc_ns", "stop_by_utc_ns")),
         "clock_receipt")
    need(lease["cutoff_utc_ns"] == lease["start_utc_ns"] + MAXIMUM*NS and
         lease["stop_by_utc_ns"] == lease["start_utc_ns"] + STOP*NS, "budget_pin")
    pin_window(lease["window"])
    need(isinstance(lease.get("display"), str) and
         re.fullmatch(r":[0-9]{1,5}(?:\.0)?", lease["display"]), "local_display_only")
    need(lease.get("capture_scope") == "one_game_child" and
         lease.get("source_route") == "normal_read_only_open", "unsupported_route")
    if not synthetic:
        from vg.tools.native_contract import authorize_profile
        from vg.tools.native_normal_binding import require_lease
        authorize_profile(lease, plan)
        # Apply the same release and recording checks before any provider callback.
        require_lease(lease, sha(encode(lease)))


class Budget:
    """T0 is before the first start/resume request, including any earlier billable time."""
    def __init__(self, lease, *, wall=time.time_ns, mono=time.monotonic_ns):
        self.utc, self.t0 = lease["start_utc_ns"], lease["start_mono_ns"]
        self.wall, self.mono = wall, mono
        self.previous = self.utc, self.t0
        self.elapsed = 0
        self.ready = False
        self.latched = False

    def sample(self):
        w, m = self.wall(), self.mono()
        if not (uint(w) and uint(m) and w >= self.previous[0] and m >= self.previous[1]):
            self.latched = True
            raise Blocked("clock_rollback")
        self.previous = w, m
        self.elapsed = max(self.elapsed, w-self.utc, m-self.t0)
        return self.elapsed

    def remaining(self):
        elapsed = self.sample()
        if elapsed >= STOP*NS:
            self.latched = True
            raise Blocked("stop_at_30_minutes")
        if not self.ready and elapsed >= READY*NS:
            self.latched = True
            raise Blocked("not_ready_by_9_minutes")
        need(not self.latched, "already_stopping")
        return ((STOP if self.ready else READY)*NS - elapsed) / NS

    def stop_phase(self):
        self.latched = True
        elapsed = self.sample()
        if elapsed >= MAXIMUM*NS:
            return "limit_unconfirmed"
        return "escalate" if elapsed >= ESCALATE*NS else "wait_stopped"


def exchange_paths(channel, output):
    channel = private_dir(channel)
    parent = private_dir(output.parent)
    need(not output.is_symlink() and not output.exists() and output.name not in ("", ".", ".."),
         "new_evidence_directory_required")
    output = parent/output.name
    need(not output.is_relative_to(channel) and not channel.is_relative_to(output), "overlap")
    require_unclaimed(channel)
    return channel, output


def require_unclaimed(channel):
    need(not any((channel/name).exists() or (channel/name).is_symlink()
                 for name in ("claimed.json", "stop-now", "stopped.json", "escalate")),
         "exchange_not_fresh")
    need(not any(p.name.startswith(("request-", "reply-", "sample-", "accepted-")) or
                 p.name in ("samples.tsv", "ready.json", "watchdog-trip.json", "worker.json") for p in channel.iterdir()),
         "stale_exchange_files")


def stop_token(channel, binding):
    """Never re-open, resume, or replace a session as part of recovery."""
    stop = channel/"stop-now"
    try:
        fresh(stop, encode(binding))
    except FileExistsError:
        need(document(stop) == binding, "foreign_stop_token")


def request_stop(channel, identity, now):
    """The independent watcher and the controller may race to latch the SAME stop."""
    try:
        fresh(channel/"stop-now", encode(identity | dict(stop_mono_ns=now)))
    except FileExistsError:
        pass
    token = document(channel/"stop-now")
    need(set(token) == set(identity) | {"stop_mono_ns"} and
         all(token[k] == v for k, v in identity.items()) and uint(token["stop_mono_ns"]),
         "foreign_stop_token")
    return token


def wait_stopped(channel, binding, budget, *, wait=time.sleep):
    """An external, independently armed cutoff remains responsible after controller death."""
    stop_token(channel, binding)
    while True:
        phase = budget.stop_phase()
        ack = channel/"stopped.json"
        if ack.exists():
            result = document(ack)
            need(all(result.get(k) == v for k, v in binding.items()) and
                 result.get("state") == "stopped" and result.get("pinned_target") is True
                 and result.get("provider_confirmed") is True and result.get("engine_closed") is True,
                 "invalid_stop_confirmation")
            request = document(channel/"claimed.json")
            observed = result.get("observed_mono_ns")
            need(uint(observed) and request["created_mono_ns"] <= observed <= budget.previous[1]
                 and observed >= binding.get("stop_mono_ns", 0), "stale_stop_confirmation")
            when = result.get("observed_utc_ns")
            need(uint(when) and budget.utc <= when <= budget.previous[0], "stop_clock")
            elapsed = max(when-budget.utc, observed-budget.t0)
            return "stopped_confirmed" if elapsed <= MAXIMUM*NS else "stopped_late"
        if phase in ("escalate", "limit_unconfirmed"):
            marker = channel/"escalate"
            if not marker.exists():
                fresh(marker, encode(binding))
        if phase == "limit_unconfirmed":
            return phase
        limit = MAXIMUM if phase == "escalate" else ESCALATE
        wait(min(0.2, (limit*NS - budget.elapsed) / NS))


def heartbeat(channel, lease, budget, *, supervisor=None, lease_sha=None):
    """Require fresh host and external watchdog state throughout even a long wait."""
    # An atomic heartbeat swap may legitimately race the inode check. Never retry
    # other mutable data or reuse a previous pulse.
    try:
        doc = document(channel/"watchdog.json")
    except Blocked as error:
        if error.code != "file_changed":
            raise
        doc = document(channel/"watchdog.json")
    need(doc.get("session") == lease["session"] and doc.get("state") == "armed"
         and doc.get("provider_running") is True and doc.get("engine_alive") is True
         and doc.get("cutoff_utc_ns") == lease["cutoff_utc_ns"], "watchdog_not_armed")
    if supervisor is not None:
        from vg.tools.native_contract import watchdog_process
        need(watchdog_process(doc, lease, lease_sha) == supervisor, "supervisor_changed")
    stamp = doc.get("mono_ns")
    need(uint(stamp) and lease["start_mono_ns"] <= stamp
         and 0 <= budget.mono() - stamp <= 5*NS, "watchdog_stale")
    return stamp


class Exchange:
    """Append-only command files and one response per id. No arbitrary arguments or shell."""
    def __init__(self, channel, output, lease, lease_sha, budget):
        self.channel, self.output = channel, output
        self.lease, self.lease_sha, self.budget = lease, lease_sha, budget
        self.identity = {k: lease[k] for k in COMMON}
        self.identity["lease_sha256"] = lease_sha
        self.identity["nonce"] = secrets.token_hex(32)
        self.count = 0
        self.claimed = False
        self.latest_heartbeat = self.last_pulse = self.latest_host = 0
        self.stop_binding = self.supervisor_pid = None

    def guard(self):
        left = self.budget.remaining()
        need(not any((self.channel/key).exists() for key in
                     ("stop-now", "stopped.json", "watchdog-trip.json", "escalate")),
             "stop_already_requested")
        need(sha(payload(self.channel/"lease.json")) == self.lease_sha, "changed_lease")
        stamp = heartbeat(self.channel, self.lease, self.budget,
                          supervisor=self.supervisor_pid, lease_sha=self.lease_sha)
        need(stamp >= self.latest_heartbeat, "stale_watchdog")
        self.latest_heartbeat = stamp
        if self.claimed and self.lease["kind"] == "native":
            from vg.tools.native_contract import host_alive
            row = document(self.channel/"host-ready.json", self.host_sha256)
            signal = host_alive(self.channel, self.host_sha256, row)
            need(signal >= self.latest_host, "host_clock")
            self.latest_host = signal
        now = self.budget.mono()
        if self.claimed and now - self.last_pulse >= NS:
            refresh(self.channel/"worker.json", encode(self.identity | dict(mono_ns=now)))
            self.last_pulse = now
        for path in (self.output.parent, self.channel):
            need(shutil.disk_usage(path).free >= MIN_FREE_KIB*1024, "disk_reserve")
        return left

    def claim(self):
        self.guard()
        if self.lease["kind"] == "native":
            from vg.tools.native_contract import check_live
            need(hasattr(self, "host_sha256"), "native_job_required")
            need(check_live(self.channel, self.lease, self.lease_sha, self.host_sha256)
                 == self.supervisor_pid, "supervisor_changed")
        doc = self.identity | dict(created_mono_ns=self.budget.mono())
        if self.lease["kind"] == "native":
            doc["host_sha256"] = self.host_sha256
        self.output.mkdir(mode=0o700)
        fresh(self.output/"binding.json", encode(doc))
        fresh(self.channel/"claimed.json", encode(doc))
        self.claimed = True

    def mark_ready(self):
        self.guard()
        fresh(self.channel/"ready.json", encode(self.identity | dict(
            ready_mono_ns=self.budget.mono(), observed_hud=True)))
        self.guard()
        self.budget.ready = True

    def call(self, op, timeout, **args):
        need(self.claimed and op in ALLOWED and uint(timeout, TIMEOUT[op]) and timeout, "operation")
        start = self.budget.mono()
        remaining = self.guard()
        self.count += 1
        deadline = start + int(min(remaining, timeout)*NS)
        command = self.identity | dict(id=self.count, op=op, args=args, issued_ns=start, deadline_ns=deadline)
        label = f"{self.count:03d}.json"
        raw = encode(command)
        fresh(self.output/("request-"+label), raw)
        fresh(self.channel/("request-"+label), raw)
        path = self.channel/("reply-"+label)
        while not path.exists():
            left = min(self.guard(), (deadline-self.budget.mono())/NS)
            need(left > 0, "timeout_" + op)
            time.sleep(min(0.05, left))
        response = payload(path)
        from vg.core.display_values import parse_display_evidence
        reply = parse_display_evidence(response)
        fresh(self.output/("reply-"+label), response)
        now = self.budget.mono()
        need(now < deadline, "timeout_" + op)
        need(all(reply.get(k) == v for k, v in self.identity.items()) and
             reply.get("request_sha256") == sha(raw) and uint(reply.get("id"))
             and reply["id"] == self.count and reply.get("op") == op,
             "stale_or_mismatched_response")
        if reply.get("status") != "ok":
            reason = reply.get("status")
            raise Blocked(reason if reason in ("crash", "clock_error", "unexpected_ui", "timeout",
                                               "unavailable", "login", "not_opened", "wrong_window",
                                               "seek_failed", "source_error", "stopped",
                                               "bad_receipt_time", "raw_source", "unfocused_or_wrong_window",
                                               "missed_scoreboard_open", "clock_reversal", "playback_stalled",
                                               "stale_display_before_input", "supervisor_changed")
                          else "host_rejected")
        self.guard()
        need(pin_window(reply["window"]) == self.lease["window"], "changed_window")
        need(uint(reply.get("observed_ns")) and start <= reply["observed_ns"] <= now, "stale_response")
        need(reply.get("ready") is True, "not_ready")
        return reply, start

    def close(self):
        self.budget.latched = True
        self.stop_binding = request_stop(self.channel, self.identity, self.budget.mono())
        return wait_stopped(self.channel, self.stop_binding, self.budget)


def recover(channel, output, pin):
    """Stop-only recovery. Never replay a pending click or re-use a time allowance."""
    channel, output = private_dir(channel), private_dir(output)
    lease = document(channel/"lease.json", pin)
    local = document(output/"binding.json")
    need(document(channel/"claimed.json") == local and local["lease_sha256"] == pin and
         all(local[k] == lease[k] for k in COMMON), "unknown_session")
    binding = {k: v for k, v in local.items() if k not in ("created_mono_ns", "host_sha256")}
    binding = request_stop(channel, binding, time.monotonic_ns())
    need(uint(local.get("created_mono_ns")) and
         lease["start_mono_ns"] <= local["created_mono_ns"] <= binding["stop_mono_ns"] <=
         time.monotonic_ns(), "binding_time")
    status = wait_stopped(channel, binding, Budget(lease))
    return dict(status=status, recovery="stop_only", new_commands=0, can_score_capture=False)
