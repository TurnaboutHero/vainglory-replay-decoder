"""Host-side SDK for an already authorized, isolated, read-only replay engine.

The owner-supplied engine handles its supported UI. There is deliberately
no login, game start, arbitrary command, replay-slot mutation or implicit
display access. One host thread calls serve_next(); a separate watchdog owns
the stop channel and refuses unapproved callers. See NATIVE_CAPTURE.md.
"""
from __future__ import annotations

import gzip
import os
from pathlib import Path
import shutil
import time

from vg.tools import native_bridge as bridge
from vg.tools import native_frames as frames
from vg.tools import native_contract as contract
from vg.tools.native_frames import Blocked, document, encode, fresh, need, payload, sha, uint
from vg.tools.wine_practice_control import private_dir

NS = bridge.NS


def workflow(plan):
    """Independent allowlist for the actions and timing controls the host may accept."""
    lead = max((plan["seek_to"] or 0)+1, plan["lead"])
    sequence = [
        ("bind", {}),
        ("open_file", dict(sections=plan["sections"], source="pinned_read_only_family")),
        ("play_1x", dict(from_beginning=True)),
    ]
    if plan["route"] == "sequential-5x":
        sequence += [("speed_5x", {})]
    elif plan["route"] == "post-seek":
        sequence += [("seek", dict(target=plan["seek_to"])), ("settle", dict(seek_id=4))]
    sequence += [("progress", dict(stop_at=lead, show_controls=True)),
                 ("open_scoreboard", {}),
                 ("burst", None), ("close_scoreboard", {})]
    if plan["request_result"]:
        sequence.append(("wait_result", dict(first_terminal_only=True)))
    sequence.append(("close_replay", {}))
    return sequence


def window_reader(lease, read_ui):
    """Create an X11 sampler for the sealed child. read_ui receives only a game screenshot."""
    pin, display = lease["window"], lease["display"]

    def capture(stage, permit):
        raw, receipt = frames.window_xwd(pin, display=display, permit=permit)
        image = frames.read_xwd(raw)[1]
        fields = read_ui(image, stage)
        # UI code cannot override the measured window, timestamp or pixel hash.
        return raw, fields, receipt
    return capture


class Host:
    """Drive only the pinned session. The engine must verify the lease independently.

    engine.authorized(lease, plan) must consult a separately trusted session
    and check the original client and opened source. engine.perform() handles
    high-level, bounded operations using that session. Native capture always
    reads the pinned X11 child and uses engine.read_ui. engine.stop() acts only
    on this session and does not replace the independent watchdog.
    """
    def __init__(self, channel, engine, plan, lease_sha, *, synthetic=False,
                 replay=None, client=None):
        self.channel = private_dir(channel)
        self.lease_sha = lease_sha
        self.lease = lease = document(self.channel/"lease.json", lease_sha)
        bridge.check_lease(lease, plan, lease["client_sha256"], sha(encode(plan)), synthetic=synthetic)
        if not synthetic:
            from vg.tools.native_normal_ui import NormalUI
            need(type(engine) is NormalUI, "normal_ui_adapter_required")
        else:
            need(engine.authorized(lease, plan) is True, "engine_authority")
        self.plan, self.engine, self.budget = plan, engine, bridge.Budget(lease)
        self.expected = workflow(plan)
        self.number = self.index = 0
        self.nonce = None
        self.deadline = self.latest = 0
        self.done = False
        self.ledger = []
        self.first_second = 0
        self.pending = self.total = None
        self.last_clock = 0
        self.last_progress_ns = time.monotonic_ns()
        self.native = not synthetic
        self.last_announcement = 0
        self.supervisor_pid = None
        if self.native:
            try:
                self._initialize_window(replay, client)
            except BaseException:
                self.stop()
                raise
        else:
            self.capture = self.engine.capture

    def _initialize_window(self, replay, client):
        from vg.tools.native_capture import source_inventory
        from vg.tools.native_job import require_readonly
        from vg.tools.wine_practice_control import digest

        bridge.require_unclaimed(self.channel)
        need(not any((self.channel/name).exists() for name in ("host-ready.json", "host-alive.json")),
             "exchange_not_fresh")
        from vg.tools.native_normal_binding import require_lease, require_ready
        require_lease(self.lease, self.lease_sha)
        need(self.engine.authorized(self.lease, self.plan) is True, "engine_authority")
        need(replay is not None and client is not None, "approved_input_required")
        self.replay = Path(replay)
        client = Path(client)
        need(client.is_absolute() and client.resolve(strict=True) == client and
             digest(client) == self.lease["client_sha256"], "wrong_client")
        need(self.replay.is_absolute() and self.replay.resolve(strict=True) == self.replay and
             not self.channel.is_relative_to(self.replay.parent), "approved_source_path")
        require_readonly(self.replay)
        need(source_inventory(self.replay) == (self.plan["sections"], self.plan["order_sha256"]),
             "wrong_source")
        runtime = document(self.channel/"runtime.json", self.lease["runtime_sha256"])
        need(not contract.measured_runtime(runtime), "host_runtime_failed")
        need(not contract.capture_tools(), "missing_capture_dependency")
        need(all(callable(getattr(self.engine, name, None)) for name in
                 ("open_readonly", "perform", "read_ui", "stop")), "incomplete_native_adapter")
        self.permit()
        self._check_window()
        watch = contract.pulse(self.channel/"watchdog.json")
        supervisor = contract.watchdog_process(watch, self.lease, self.lease_sha)
        need(len({supervisor, os.getpid(), self.lease["window"]["pid"]}) == 3,
             "independent_supervisor_missing")
        self.supervisor_pid = supervisor
        # A live UI reader gets pixels only. Do not feed it the desired stage or target time.
        self.capture = window_reader(self.lease, lambda image, _: self.engine.read_ui(image))
        ui = self.engine.preselected(self.replay, supervisor, self.permit)
        self._check_window()
        self.permit()
        ready = contract.scope_receipt(self.lease, self.lease_sha) | dict(
            host_pid=os.getpid(), supervisor_pid=supervisor, ready_ns=time.monotonic_ns(),
            normal_ui=ui)
        require_ready(ready, self.lease, self.lease_sha)
        self.ready_sha = sha(encode(ready))
        fresh(self.channel/"host-ready.json", encode(ready))
        self._announce()

    def _announce(self):
        if self.native and hasattr(self, "ready_sha"):
            now = time.monotonic_ns()
            if now - self.last_announcement >= NS:
                frames.refresh(self.channel/"host-alive.json", encode(dict(
                    ready_sha256=self.ready_sha, host_pid=os.getpid(), mono_ns=now)))
                self.last_announcement = now

    def _check_window(self):
        frames.verify_window(self.lease["window"], display=self.lease["display"], permit=self.permit)

    def _read_live(self):
        """Read the actual child. The UI recognizer receives no target or prediction."""
        raw, fields, witness = self.capture(None, self.permit)
        from vg.tools.native_capture import FRAME_KEYS, _clock_values
        fields = dict(fields)
        observed = FRAME_KEYS - {"index", "row", "received_sha256", "compressed", "start_ns",
                                 "end_ns", "before", "after"}
        need(fields.pop("source_open", False) is True and set(fields) == observed
             and fields["stage"] in ("replay_hud", "mid_scoreboard", "final_screen") and fields.get("ready") is True and
             uint(fields.get("speed")) and fields["speed"] == 1 and
             uint(fields.get("seek_id")) and fields["seek_id"] == 0, "unexpected_ui")
        _clock_values(fields)
        if fields["stage"] == "mid_scoreboard":
            need(fields["in_play_controls"] and fields["result_second"] is None
                 and fields["terminal_cue"] is None, "unexpected_ui")
        self.permit()
        return raw, fields, witness

    def _live_state(self, shot):
        self.pending = shot
        _, fields, witness = shot
        return dict(state=fields["stage"], ready=fields["ready"], source_open=True,
                    speed=fields["speed"], seek_id=fields["seek_id"], window=witness["after"])

    def _on_hud(self, fields, *, require_pair):
        second = fields.get("hud_second")
        need(fields.get("stage") == "replay_hud" and uint(second, 86400) and
             fields.get("terminal_cue") is None and fields.get("result_second") is None,
             "unexpected_ui")
        lower = fields.get("playhead_second")
        if require_pair or lower is not None:
            need(uint(lower, 86400) and second == lower and
                 fields.get("in_play_controls") is True, "clock_error")
        total = fields.get("scrubber_total")
        if require_pair or total is not None:
            need(uint(total, 86400) and total >= second and total == self.total, "clock_error")
        need(second >= self.last_clock, "clock_reversal")
        if second > self.last_clock:
            self.last_clock = second
            self.last_progress_ns = time.monotonic_ns()
        need(time.monotonic_ns()-self.last_progress_ns < 15*NS, "playback_stalled")
        return second

    def _wait_live(self, lead=None):
        """Wait on displayed progress. Store the triggering pixels, never a later re-grab."""
        while True:
            shot = self._read_live()
            row = shot[1]
            if lead is None and row.get("stage") == "final_screen":
                return self._live_state(shot)
            sec = self._on_hud(row, require_pair=False)
            if lead is not None and contract.approach(lead, sec, row.get("playhead_second")):
                self._on_hud(row, require_pair=True)
                return self._live_state(shot)
            # Poll slowly far from the target. Never sleep through a permit deadline.
            distance = (lead if lead is not None else self.plan["terminal_prediction_second"]) - sec
            pause = 0.08 if distance <= 3 else min(1.0, (distance-2)/4)
            time.sleep(min(pause, self.permit()))

    def _perform(self, op, args):
        if not self.native:
            return self.engine.perform(op, args, self.number, self.permit)
        self._check_window()
        if op == "progress":
            return self._wait_live(args["stop_at"])
        if op == "wait_result":
            return self._wait_live()
        if op == "burst":
            return self._live_state(self._read_live())
        if op == "close_scoreboard":
            need(self._read_live()[1]["stage"] == "mid_scoreboard", "unexpected_ui")
        if op == "open_scoreboard":
            # The controller may have spent time retaining the approach frame.
            # Re-check before input and retain this exact frame after the action.
            shot = self._read_live()
            second = self._on_hud(shot[1], require_pair=True)
            contract.approach(self.plan["lead"], second, shot[1]["playhead_second"], opening=True)
            self.pending = shot
            self.permit()
            contract.fresh_input(shot[2]["start_ns"], time.monotonic_ns())
        if op == "open_file":
            from vg.tools.native_capture import source_inventory
            from vg.tools.native_job import require_readonly

            require_readonly(self.replay)
            need(source_inventory(self.replay) == (self.plan["sections"], self.plan["order_sha256"]),
                 "source_error")
            self.permit()
            # Only the approved opener can confirm what the application actually selected.
            # Its observation stays private. Echoing the planned hashes is insufficient.
            state = dict(self.engine.open_readonly(self.replay, self.permit))
            selected = state.pop("observed_first", None)
            observed = state.get("observed_open_ns")
            need(state.get("open_basis") in ("application_receipt", "confirmed_file_selection")
                 and selected == str(self.replay) and uint(observed) and
                 self.issued <= observed <= time.monotonic_ns()
                 and state.get("source_read_only") is True and state.get("source_open") is True,
                 "not_opened")
            state["normal_open_observed"] = True
            require_readonly(self.replay)
            need(source_inventory(self.replay) == (self.plan["sections"], self.plan["order_sha256"]),
                 "source_error")
        else:
            check = self.permit
            if op == "open_scoreboard":
                def check():
                    left = self.permit()
                    now = time.monotonic_ns()
                    contract.fresh_input(shot[2]["start_ns"], now)
                    return min(left, (shot[2]["start_ns"] + NS - now)/NS)
            state = dict(self.engine.perform(op, args, self.number, check))
            if op == "open_scoreboard":
                stamp = state.get("input_ns")
                need(uint(stamp) and shot[2]["end_ns"] <= stamp <= time.monotonic_ns(),
                     "bad_receipt_time")
                contract.fresh_input(shot[2]["start_ns"], stamp)
        # Raw file paths, account details and extra callback data must never enter receipts.
        expected = {"state", "ready", "window", "speed", "seek_id", "source_open"}
        if op == "open_file":
            expected.update(("opened_order_sha256", "opened_scope", "opened_sections",
                             "source_read_only", "open_basis", "normal_open_observed",
                             "observed_open_ns"))
        if op == "open_scoreboard":
            expected.add("input_ns")
        need(set(state) == expected and state["source_open"] is (op not in ("bind", "close_replay"))
             and uint(state["speed"]) and state["speed"] == 1
             and uint(state["seek_id"]) and state["seek_id"] == 0, "unexpected_ui")
        if op == "open_file":
            need(state["opened_order_sha256"] == self.plan["order_sha256"]
                 and state["opened_scope"] == self.plan["scope"] and uint(state["opened_sections"])
                 and state["opened_sections"] == self.plan["sections"], "source_error")
        self.permit()
        if op != "close_replay":
            self._check_window()
        return state

    def permit(self):
        need(not self.done and not any((self.channel/key).exists() for key in
             ("stop-now", "stopped.json", "watchdog-trip.json", "escalate")), "stopped")
        need(sha(payload(self.channel/"lease.json")) == self.lease_sha, "changed_lease")
        left = self.budget.remaining()
        stamp = bridge.heartbeat(self.channel, self.lease, self.budget,
                                 supervisor=self.supervisor_pid, lease_sha=self.lease_sha)
        need(stamp >= self.latest, "watchdog_stale")
        self.latest = stamp
        need(shutil.disk_usage(self.channel).free >= bridge.MIN_FREE_KIB*1024, "disk_reserve")
        if self.deadline:
            left = min(left, (self.deadline - time.monotonic_ns())/NS)
        need(left > 0, "timeout")
        self._announce()
        return left

    def verify_request(self, request):
        claim = document(self.channel/"claimed.json")
        if self.native:
            need(claim.get("host_sha256") == self.ready_sha, "unbound_host")
        if self.nonce is None:
            self.nonce = claim["nonce"]
        need(self.nonce == request.get("nonce") == claim["nonce"] and
             frames.HASH.fullmatch(self.nonce) and
             all(self.lease[k] == claim[k] == request[k] for k in bridge.COMMON) and
             request.get("lease_sha256") == claim["lease_sha256"] == self.lease_sha,
             "wrong_session")
        need(uint(request["id"]) and request["id"] == self.number+1 and
             self.expected and request["op"] in bridge.ALLOWED and
             set(request) == set(bridge.COMMON) | {"lease_sha256", "nonce", "op", "args",
                                                     "id", "deadline_ns", "issued_ns"},
             "command_order")
        issued, deadline, now = request["issued_ns"], request["deadline_ns"], time.monotonic_ns()
        need(uint(issued) and uint(deadline) and
             self.lease["start_mono_ns"] <= claim["created_mono_ns"] <= issued <= now < deadline
             and deadline-issued <= bridge.TIMEOUT[request["op"]]*NS, "expired_request")
        op, args = request["op"], request["args"]
        if self.expected[0][0] == "wait_result" and op == "close_replay":
            self.expected.pop(0)
        kind, required = self.expected[0]
        need(kind == op, "command_order")
        if op == "progress":
            required = dict(stop_at=max(self.first_second + 1, self.plan["lead"]), show_controls=True)
        if op == "burst":
            need(uint(args["begin"]) and self.plan["lead"] <= args["begin"] < self.plan["target"],
                 "burst_begin")
            required = dict(begin=args["begin"], target=self.plan["target"],
                            through=self.plan["target"]+2, requested_ms=150, max_frames=48)
        need(encode(args) == encode(required), "unsupported_args")
        self.deadline = deadline
        self.permit()

    def _sample(self, stage):
        self.permit()
        if self.pending is not None:
            (raw, fields, witness), self.pending = self.pending, None
        elif self.native:
            raw, fields, witness = self._read_live()
        else:
            raw, fields, witness = self.capture(stage, self.permit)
        raw_bytes, _ = frames.read_xwd(raw)
        need(raw_bytes == raw and sha(raw) == witness["raw_sha256"], "raw_source")
        need(frames.pin_window(witness["before"]) == frames.pin_window(witness["after"]) ==
             self.lease["window"], "wrong_window")
        need(uint(witness["start_ns"]) and uint(witness["end_ns"]) and
             self.issued <= witness["start_ns"] <= witness["end_ns"] <= time.monotonic_ns(),
             "bad_receipt_time")
        need(fields["stage"] == stage, "unexpected_ui")
        if self.native and self.index == 0:
            self.total = fields.get("scrubber_total")
            self.last_progress_ns = time.monotonic_ns()
            self._on_hud(fields, require_pair=True)
        if self.native and stage == "mid_scoreboard" and uint(fields.get("hud_second")):
            self.last_clock = max(self.last_clock, fields["hud_second"])
            self.last_progress_ns = time.monotonic_ns()
        self.index += 1
        secondary = gzip.compress(raw, compresslevel=1, mtime=0)
        label = f"sample-{self.index:03d}.xwd.gz"
        stamp = witness["receipt_ms"]
        elapsed = (witness["end_ns"]-self.lease["start_mono_ns"]) // NS
        available = shutil.disk_usage(self.channel).free//1024
        line = f"{self.index}\t{elapsed}\t{available}\t{stamp}"
        self.permit()
        frames.row4(line)
        fresh(self.channel/label, secondary)
        self.ledger.append(line)
        timing = {k:witness[k] for k in ("before", "after", "start_ns", "end_ns")}
        record = fields | timing | dict(index=self.index, row=line, compressed=True,
                                       received_sha256=sha(secondary))
        # Preserve a complete observation even if the host dies in the middle of a burst.
        fresh(self.channel/f"sample-{self.index:03d}.json", encode(record))
        return record

    def acquire(self, command, state):
        op, args = command["op"], command["args"]
        if self.native and op == "open_scoreboard":
            return [self._sample("replay_hud")]
        if op in ("play_1x", "settle", "progress", "wait_result"):
            record = self._sample(state)
            if op in ("play_1x", "settle") and uint(record.get("hud_second")):
                self.first_second = record["hud_second"]
            return [record]
        if op != "burst":
            return None
        # Preserve the observed frame sequence, four-column ledger, gzip
        # source and 150 ms burst delay. The measured interval includes I/O.
        frames_out = []
        for n in range(args["max_frames"]):
            row = self._sample(state)
            frames_out.append(row)
            if row["hud_second"] is not None and row["hud_second"] >= args["through"] and n:
                break
            if n+1 == args["max_frames"] or self.permit() < 0.75:
                break
            time.sleep(args["requested_ms"]/1000)
        return frames_out

    def finish_ledger(self):
        if not self.ledger:
            return
        path = self.channel/"samples.tsv"
        data = ("\n".join(self.ledger)+"\n").encode("ascii")
        if not path.exists():
            fresh(path, data)
        need(payload(path) == data, "ledger_mismatch")

    def stop(self):
        if self.done:
            return
        self.done = True
        try:
            # Also stop before a claim if this independently authorized host fails.
            if self.native and not (self.channel/"stop-now").exists():
                try:
                    fresh(self.channel/"watchdog-trip.json",
                          encode(dict(session=self.lease["session"], stop_only=True)))
                except FileExistsError:
                    pass
        finally:
            try:
                self.finish_ledger()
            finally:
                self.engine.stop()

    def serve_next(self):
        """Serve at most one request. True means keep polling. Stop on a timeout or error."""
        if self.done:
            return False
        if (self.channel/"stop-now").exists():
            self.stop()
            return False
        request_path = self.channel/f"request-{self.number+1:03d}.json"
        try:
            self.permit()
            if not request_path.exists():
                return True
            command = document(request_path)
            self.verify_request(command)
            self.issued = command["issued_ns"]
            self.number += 1
            self.expected.pop(0)
            op = command["op"]
            identity = {k:command[k] for k in (*bridge.COMMON, "lease_sha256", "nonce", "op", "id")}
            identity["request_sha256"] = sha(encode(command))
            reply_path = self.channel/f"reply-{self.number:03d}.json"
            need(not reply_path.exists(), "action_already_completed")
            # A second runner must not repeat an interrupted input.
            fresh(self.channel/f"accepted-{self.number:03d}.json", encode(identity))
            state = self._perform(op, command["args"])
            need(state.get("ready") is True and frames.pin_window(state.get("window")) ==
                 self.lease["window"], "unexpected_ui")
            expected = {
                "bind": "isolated_window", "open_file": "loaded", "play_1x": "replay_hud",
                "speed_5x": "playing", "seek": "seeking", "settle": "replay_hud",
                "progress": "replay_hud", "open_scoreboard": "mid_scoreboard",
                "burst": "mid_scoreboard", "close_scoreboard": "replay_hud",
                "wait_result": "final_screen", "close_replay": "closed",
            }
            need(state.get("state") == expected[op], "unexpected_ui")
            if op == "play_1x":
                self.permit()
                self.budget.ready = True
            series = self.acquire(command, state["state"])
            if op == "close_replay":
                # The provider may stop the client as soon as closure is acknowledged.
                self.finish_ledger()
            self.permit()
            report = state | identity | dict(status="ok", observed_ns=time.monotonic_ns())
            if series is not None:
                report["frames"] = series
            fresh(reply_path, encode(report))
            self.deadline = 0
            return True
        except (Exception, KeyboardInterrupt) as err:
            try:
                if "reply_path" in locals() and "identity" in locals() and not reply_path.exists():
                    reason = err.code if isinstance(err, Blocked) else "crash"
                    fresh(reply_path, encode(identity | dict(status=reason)))
            finally:
                self.stop()
            raise


def serve_native(channel, engine, plan, lease_sha, *, replay, client):
    """Operator entry point in the independent, pre-provisioned engine process.

    Never import an adapter named in a job. The owner injects their authorized
    original UI implementation and keeps the stop controller in another process.
    """
    host = Host(channel, engine, plan, lease_sha, replay=replay, client=client)
    try:
        while host.serve_next():
            time.sleep(0.02)
    finally:
        host.stop()
