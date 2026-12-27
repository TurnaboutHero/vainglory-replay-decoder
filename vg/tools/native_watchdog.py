"""Independent, stop-only watcher for an already authorized, pinned replay session.

The provider-specific controller and a hard cutoff outside the replay worker must
already exist. Nothing here starts an engine or a service. All provider calls
must honour the supplied timeout and stay bound to that single verified target.
"""
from __future__ import annotations

import os
import time

from vg.tools import native_bridge as bridge
from vg.tools.native_frames import HASH, document, encode, fresh, need, refresh, sha, uint
from vg.tools.wine_practice_control import private_dir

NS = bridge.NS


class Watchdog:
    """Run in a separate supervisor. A worker-supplied adapter is never trusted."""

    def __init__(self, channel, plan, lease_sha, control, *, synthetic=False,
                 wall=time.time_ns, mono=time.monotonic_ns):
        self.channel = private_dir(channel)
        self.lease_sha = lease_sha
        self.lease = lease = document(self.channel/"lease.json", lease_sha)
        bridge.check_lease(lease, plan, lease["client_sha256"], sha(encode(plan)), synthetic=synthetic)
        if not synthetic:
            from vg.tools.native_normal_binding import require_provider
            require_provider(control)
        need(control.authorized(lease, plan) is True, "watchdog_authority")
        self.control, self.budget = control, bridge.Budget(lease, wall=wall, mono=mono)
        self.terminal = self.token = None
        self.signals = set()
        self.stop_attempt, self.stop_phase = None, None
        self.stopping = any((self.channel/p).exists() for p in
                            ("stop-now", "watchdog-trip.json", "escalate", "stopped.json"))
        if not synthetic:
            # A restarted supervisor can only close the old session.
            self.stopping |= any((self.channel/p).exists() for p in
                                 ("watchdog.json", "claimed.json", "host-ready.json", "worker.json"))

    def identity(self):
        if not (self.channel/"claimed.json").exists():
            return None
        claim = document(self.channel/"claimed.json")
        need(uint(claim["created_mono_ns"]) and self.lease["start_mono_ns"] <=
             claim["created_mono_ns"] <= self.budget.mono() and HASH.fullmatch(claim["nonce"]) and
             claim["lease_sha256"] == self.lease_sha and
             all(claim[k] == self.lease[k] for k in bridge.COMMON), "foreign_claim")
        return {k: claim[k] for k in (*bridge.COMMON, "lease_sha256", "nonce")}

    def limits(self):
        elapsed = self.budget.sample()
        if not self.stopping and (self.channel/"claimed.json").exists():
            from vg.tools.native_contract import host_alive, pulse
            claim = document(self.channel/"claimed.json")
            if self.lease["kind"] == "native":
                ready = document(self.channel/"host-ready.json", claim["host_sha256"])
                need(ready["supervisor_pid"] == os.getpid() and
                     ready["lease_sha256"] == self.lease_sha, "supervisor_changed")
                host_alive(self.channel, claim["host_sha256"], ready)
            if self.budget.mono() - claim["created_mono_ns"] > 5*NS:
                identity = self.identity()
                worker = pulse(self.channel/"worker.json")
                need(all(identity[k] == worker[k] for k in identity) and uint(worker["mono_ns"])
                     and 0 <= self.budget.mono()-worker["mono_ns"] <= 5*NS, "worker_stale")
        if not self.stopping and not self.budget.ready and (self.channel/"ready.json").exists():
            row = document(self.channel/"ready.json")
            identity = self.identity()
            stamp = row.get("ready_mono_ns")
            need(identity and all(row[k] == v for k, v in identity.items()) and
                 row.get("observed_hud") is True and uint(stamp) and
                 self.budget.t0 <= stamp <= self.budget.mono() and
                 stamp-self.budget.t0 < bridge.READY*NS, "wrong_ready_receipt")
            self.budget.ready = True
        if elapsed >= bridge.STOP*NS or (not self.budget.ready and elapsed >= bridge.READY*NS):
            self.stopping = True
        if any((self.channel/p).exists() for p in ("stop-now", "watchdog-trip.json", "escalate")):
            self.stopping = True
        return elapsed

    def interval(self):
        edges = [edge*NS for edge in (bridge.READY, bridge.STOP, bridge.ESCALATE, bridge.MAXIMUM)
                 if edge*NS > self.budget.elapsed]
        return min(0.5, (min(edges)-self.budget.elapsed)/NS) if edges else 0.5

    def signal(self, reason):
        if reason in self.signals:
            return
        try:
            self.control.alert(reason, timeout=self.interval())
            self.signals.add(reason)
        except Exception:
            # Failure of an alert must never suppress a stop.
            pass

    def latch(self):
        self.stopping = True
        try:
            identity = self.identity()
            if identity and self.token is None:
                self.token = bridge.request_stop(self.channel, identity, self.budget.mono())
            trip = self.channel/"watchdog-trip.json"
            if not trip.exists():
                fresh(trip, encode(dict(session=self.lease["session"], stop_only=True)))
        except Exception:
            self.signal("stop_receipt_error")

    def stop(self):
        self.latch()
        # A fresh provider read is needed even after a stop was accepted. The
        # idempotent stop itself is throttled, except when crossing a deadline.
        phase = sum(self.budget.elapsed >= edge*NS for edge in (bridge.ESCALATE, bridge.MAXIMUM))
        now = self.budget.mono()
        if (self.stop_attempt is None or now < self.stop_attempt or phase != self.stop_phase
                or now-self.stop_attempt >= 10*NS):
            self.stop_attempt, self.stop_phase = now, phase
            try:
                self.control.request_stop(timeout=self.interval())
            except Exception:
                self.signal("stop_request_failed")
        if self.budget.elapsed >= bridge.ESCALATE*NS:
            self.signal("escalate")
        if self.budget.elapsed >= bridge.MAXIMUM*NS:
            self.signal("limit_unconfirmed")

    def step(self):
        """One bounded fresh provider read. Only a confirmed closure ends the loop."""
        if self.terminal is not None:
            return self.terminal
        try:
            self.limits()
            need(document(self.channel/"lease.json", self.lease_sha) == self.lease, "lease_changed")
            requested = self.stopping
            if requested:
                self.stop()
            state = self.control.observe(timeout=self.interval())
            elapsed = self.limits()
            need(state.get("session") == self.lease["session"] and state.get("pinned_target") is True,
                 "provider_target")
            if (state.get("state") == "stopped" and state.get("provider_confirmed") is True
                    and state.get("engine_closed") is True):
                # A request or deadline may have arrived *during* observe().
                # A claimed worker needs a bound token before the confirming
                # read. An unclaimed shutdown has no worker receipt to issue.
                if not requested or (self.token is None and (self.channel/"claimed.json").exists()):
                    self.latch()
                    return None
                closed = dict(state="stopped", provider_confirmed=True, pinned_target=True,
                              engine_closed=True, observed_utc_ns=self.budget.previous[0],
                              observed_mono_ns=self.budget.previous[1])
                if self.token is not None:
                    path = self.channel/"stopped.json"
                    if not path.exists():
                        fresh(path, encode(self.token | closed))
                self.terminal = "stopped_confirmed" if elapsed <= bridge.MAXIMUM*NS else "stopped_late"
                if self.terminal == "stopped_late":
                    self.signal(self.terminal)
                return self.terminal
            if (self.stopping or state.get("state") != "running" or state.get("engine_alive") is not True
                    or state.get("healthy") is not True or state.get("meter_ok") is not True):
                if not requested:
                    self.stop()
            else:
                refresh(self.channel/"watchdog.json", encode(dict(
                    session=self.lease["session"], state="armed", provider_running=True,
                    supervisor_pid=os.getpid(), lease_sha256=self.lease_sha,
                    provider_target_sha256=self.lease["provider_target_sha256"],
                    engine_alive=True, cutoff_utc_ns=self.lease["cutoff_utc_ns"],
                    mono_ns=self.budget.previous[1])))
        except Exception:
            self.stop()
            self.signal("watchdog_fault")
        return None

    def supervise(self, *, wait=time.sleep):
        """No retry grants extra capture time, even after the 35-minute edge."""
        try:
            while self.step() is None:
                wait(self.interval())
            return self.terminal
        finally:
            if self.terminal is None:
                self.stop()
