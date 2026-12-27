"""Normal, operator-bound replay UI only. No launcher, shell, keyboard, paths to type or network.

An owner must supply a trusted accessibility view of the same original process,
proof of a supported offline file picker and a separately armed cutoff. If the
program is a single opaque renderer there is no supported action to send.
The CLI is exclusively for passive inspection of previously retained images.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
import io
import json
import math
from pathlib import Path
import time
from typing import Protocol

from PIL import Image
from vg.core.replay_input import replay_sections
from vg.core.stat_evidence import frame_scope
from vg.tools import native_bridge as bridge
from vg.tools import native_contract as contract
from vg.tools import native_frames as frames
from vg.tools import native_replay_pixels as vision
from vg.tools import native_normal_binding as binding
from vg.tools.native_normal_binding import STOCK, adapter_digest
from vg.tools.native_capture import source_inventory
from vg.tools.native_frames import Blocked, encode, need, sha, uint
from vg.tools.native_job import require_readonly

NS = 1_000_000_000


def bound_recording(first: Path):
    """Measure the files actually selected by the application. No planned metadata."""
    policy = binding.recording_policy()
    require_readonly(first)
    n, order = source_inventory(first)
    need(n == policy["sections"] and
         contract.order_token({"order_sha256": order}) == policy["order_token"], "wrong_source")
    # Same numbered-frame identity as the decoder, without computing game predictions.
    scope = frame_scope(tuple((i,frames.payload(p,32*1024**2))
                              for i,p in replay_sections(first,require_contiguous=True)))
    require_readonly(first)
    need(source_inventory(first) == (n, order), "source_error")
    return dict(opened_order_sha256=order, opened_sections=n, opened_scope=scope)


@dataclass(frozen=True)
class View:
    """An owner's fresh reading from the application's visible, verified UI.

    first is the absolute path OBSERVED in a supported selection/application
    receipt. It is private, never a CLI or command input. A file's existence
    cannot fill this field. The owner must bind visible controls to this exact
    generation, sampled window, process and current source.
    """
    window: dict
    session: str
    sampled_ns: int
    page: str
    first: str | None
    read_only: bool
    source_open: bool
    speed: int
    seek_id: int
    generation: str
    ready: bool


class Operator(Protocol):
    """Trusted local integration, supplied independently. Never built from job JSON."""
    def approve(self, lease_sha, plan_sha, code_sha, panel_sha, *, timeout): ...
    def observe(self, *, timeout) -> View: ...
    def visible_control(self, view, purpose, *, timeout): ...
    def roster_matches(self, generation, image, *, timeout): ...
    def close_bound_session(self, session, *, timeout): ...


class Cutoff(Protocol):
    """Independent verifier, linked to the real external supervisor. No start entitlement."""
    def verified(self, lease_sha, session, target_sha, cutoff_utc_ns, *, supervisor_pid, timeout): ...


# No shortcuts, arbitrary button names or coordinates. These are eligibility
# checks on existing buttons. They do not imply these controls actually exist.
_CONTROLS = {
    "confirm_readonly": ("file_picker", {"OPEN", "OPEN REPLAY"}),
    "resume": ("paused_at_start", {"RESUME REPLAY", "PLAY REPLAY"}),
    "show_board": ("replay_hud", {"SHOW SCOREBOARD", "SCOREBOARD"}),
    "hide_board": ("mid_scoreboard", {"CLOSE SCOREBOARD", "CLOSE"}),
    "exit": ("replay_hud", {"EXIT REPLAY"}),
    "dismiss_result": ("final_screen", {"CLOSE", "DONE"}),
}


def _remaining(permit, cap=0.35):
    value = permit()
    need(type(value) in (int,float) and math.isfinite(value) and 0 < value <= 1800,
         "action_deadline")
    return min(value,cap)


def _atspi():
    try:
        import gi
        gi.require_version("Atspi", "2.0")
        from gi.repository import Atspi
        return Atspi
    except (ImportError,ValueError) as exc:
        raise Blocked("accessible_controls_unavailable") from exc


def _press(node, purpose, view, permit):
    """One standard AT-SPI button action, never a synthetic desktop click."""
    expected, labels = _CONTROLS[purpose]
    need(view.page == expected and view.ready is True and node is not None,
         "unsupported_visible_control")
    api = _atspi()
    need(isinstance(node, api.Accessible), "not_accessible_button")
    def bounded(fn, *args):
        # The adapter runs in a dedicated, single-threaded host.
        left = _remaining(permit,0.12)
        need(left > 0.005, "action_deadline")
        api.set_timeout(max(1,int(left*900)),0)
        return fn(*args)
    need(bounded(node.get_process_id) == view.window["pid"] and
         bounded(node.get_role) == api.Role.PUSH_BUTTON, "wrong_button_owner")
    states = bounded(node.get_state_set)
    need(all(states.contains(flag) for flag in (api.StateType.VISIBLE, api.StateType.SHOWING,
         api.StateType.ENABLED, api.StateType.SENSITIVE)) and
         not states.contains(api.StateType.DEFUNCT), "button_not_available")
    label = " ".join(bounded(node.get_name).upper().split())
    need(label in labels, "ambiguous_button")
    action = bounded(node.get_action_iface)
    need(action is not None and bounded(action.get_n_actions) == 1 and
         bounded(action.get_action_name,0).casefold() in {"click","press","activate"},
         "ambiguous_button_action")
    need(bounded(node.get_process_id) == view.window["pid"] and
         " ".join(bounded(node.get_name).upper().split()) == label, "button_changed")
    left = _remaining(permit,0.12)
    need(left > 0.005, "action_deadline")
    api.set_timeout(max(1,int(left*900)),0)
    stamp = time.monotonic_ns()
    contract.fresh_input(view.sampled_ns, stamp)
    need(action.do_action(0) is True, "ui_action_unconfirmed")
    _remaining(permit)
    return stamp


class NormalUI:
    """Engine passed to native_capture_host.serve_native by the external owner.

    No job orchestration, retries, seek, speed selection, cloud transport, login,
    application start, cache mutation, or fallback to an unverified desktop.
    """
    def __init__(self, operator=None, cutoff=None, wine_panel=None):
        self.owner, self.cutoff, self.panel = operator, cutoff, wine_panel
        self.allowed = self.stopped = False
        self.last_speed = self.pixels = self.first = self.generation = None
        self.used = set()
        self.latest = 0
        self.last_stage = None
        self.selection = self.supervisor = None

    def authorized(self, lease, plan):
        need(not self.allowed and not self.stopped, "engine_authority")
        binding.require_operator(self.owner, self.cutoff)
        vision.check_panel(self.panel)
        lsha, psha = sha(encode(lease)),sha(encode(plan))
        bridge.check_lease(lease,plan,STOCK,psha,synthetic=False)
        code = adapter_digest()
        contract.match_policy(plan, binding.recording_policy())
        need(lease["adapter_sha256"] == code, "normal_ui_release_conflict")
        layout = sha(encode(asdict(self.panel)))
        need(layout == lease.get("normal_panel_sha256"), "wine_panel_unverified")
        self.layout, self.lease_sha = layout, lsha
        need(self.owner.approve(lsha,psha,code,layout,timeout=0.5) is True,
             "owner_scope_unproven")
        _atspi()
        self.pixels = vision.Pixels()
        self.lease = json.loads(encode(lease))
        self.allowed = True
        return True

    def _admitted(self):
        need(self.allowed and not self.stopped and self.supervisor is not None,
             "engine_authority")

    def _stop_guard(self, permit):
        self._admitted()
        wait = _remaining(permit, 0.35)
        before = time.monotonic_ns()
        confirmed = self.cutoff.verified(
            self.lease_sha, self.lease["session"], self.lease["provider_target_sha256"],
            self.lease["cutoff_utc_ns"], supervisor_pid=self.supervisor, timeout=wait)
        stamp = time.monotonic_ns()
        need(confirmed is True and 0 <= stamp-before < wait*NS, "independent_stop_unproven")
        _remaining(permit)
        return stamp

    def _picked(self, permit):
        v = self._view(permit)
        need(v.page == "file_picker" and not v.source_open and v.first == str(self.selection)
             and v.read_only is True, "normal_selection_unproven")
        return v

    def preselected(self, first, supervisor, permit):
        """Check stop control and the application's visible picker before advertising readiness."""
        need(self.allowed and not self.stopped and self.supervisor is None and
             uint(supervisor) and supervisor > 0 and not self.used, "independent_supervisor_missing")
        self.supervisor = supervisor
        checked = self._stop_guard(permit)
        self.selection = Path(first)
        chosen = self._picked(permit)
        return dict(profile=binding.PROFILE, panel_sha256=self.layout,
                    cutoff_checked_ns=checked, picker_observed_ns=chosen.sampled_ns)

    def _view(self, permit, *, pending=False):
        self._admitted()
        wait = _remaining(permit,0.25) if permit is not None else 0.25
        before = time.monotonic_ns()
        v = self.owner.observe(timeout=wait)
        need(time.monotonic_ns()-before < wait*NS, "observation_timeout")
        if permit is not None:
            _remaining(permit)
        need(isinstance(v,View) and v.session == self.lease["session"] and
             frames.pin_window(v.window) == self.lease["window"] and
             uint(v.sampled_ns) and self.latest < v.sampled_ns and
             before <= v.sampled_ns <= time.monotonic_ns(), "unverified_view")
        contract.fresh_input(v.sampled_ns,time.monotonic_ns())
        self.latest = v.sampled_ns
        need(uint(v.speed) and v.speed == 1 and uint(v.seek_id) and v.seek_id == 0
             and type(v.ready) is bool and type(v.source_open) is bool, "unexpected_playback")
        if v.source_open:
            need(self.first is not None and v.first == str(self.first) and v.read_only is True
                 and type(v.generation) is str and bool(v.generation) and
                 self.generation in (None,v.generation), "wrong_source")
        if not pending:
            need(v.ready, "ui_not_ready")
        return v

    def _single(self, name):
        need(name not in self.used, "input_already_consumed")
        self.used.add(name)

    def _button(self, view, purpose, permit):
        self._single(purpose)
        self._stop_guard(permit)
        node = self.owner.visible_control(view,purpose,timeout=_remaining(permit))
        frames.verify_window(self.lease["window"],display=self.lease["display"],permit=permit)
        now = self._view(permit)
        need(now.page == view.page and now.generation == view.generation and
             now.source_open == view.source_open and now.first == view.first and
             now.read_only is view.read_only, "ui_changed_before_input")
        contract.fresh_input(view.sampled_ns, time.monotonic_ns())
        return _press(node,purpose,now,permit)

    def _settle(self, pages, permit, *, require_open):
        while True:
            v = self._view(permit,pending=True)
            if v.ready:
                need(v.page in pages and v.source_open is require_open, "unexpected_ui")
                return v
            need(v.page == "loading", "unknown_transition")
            time.sleep(min(0.04,_remaining(permit)))

    @staticmethod
    def _reply(v, name=None):
        return dict(state=name or v.page,ready=v.ready,window=v.window,
                    speed=v.speed,seek_id=v.seek_id,source_open=v.source_open)

    def open_readonly(self, first, permit):
        self._admitted()
        need(self.used == {"bind"} and self.first is None, "unexpected_open")
        self._single("open_readonly")
        file = Path(first)
        require_readonly(file)
        n,order = source_inventory(file)
        need(n == binding.recording_policy()["sections"] and
             self.lease["source_sha256"] == order, "source_error")
        need(file == self.selection, "changed_selection")
        chosen = self._picked(permit)
        # Hash the selected bytes before the first replay frame.
        observed = bound_recording(Path(chosen.first))
        chosen = self._picked(permit)
        self.first = file
        if self._button(chosen, "confirm_readonly", permit) <= chosen.sampled_ns:
            raise Blocked("bad_receipt_time")
        loaded = self._settle({"paused_at_start","replay_hud"},permit,require_open=True)
        self.generation = loaded.generation
        require_readonly(Path(loaded.first))
        need(source_inventory(Path(loaded.first)) == (n,order), "source_error")
        _remaining(permit)
        return self._reply(loaded,"loaded") | observed | dict(
            observed_first=loaded.first, observed_open_ns=loaded.sampled_ns,
            source_read_only=True, open_basis="confirmed_file_selection")

    def perform(self, op, args, number, permit):
        self._admitted()
        need(uint(number) and number in {"bind":(1,), "play_1x":(3,),
             "open_scoreboard":(5,), "close_scoreboard":(7,),
             "close_replay":(8,9)}.get(op,()) and
             encode(args) == encode({"from_beginning":True} if op == "play_1x" else {}),
             "operation_not_allowed")
        self._single(op)
        if op == "bind":
            return self._reply(self._picked(permit), "isolated_window")
        v = self._view(permit)
        need(self.first and self.generation and v.source_open, "not_opened")
        if op == "play_1x":
            # A normal opener may start automatically. Never press a generic PLAY.
            if v.page == "paused_at_start":
                self._button(v,"resume",permit)
                v = self._settle({"replay_hud"},permit,require_open=True)
            need(v.page == "replay_hud", "unexpected_ui")
            return self._reply(v)
        if op == "open_scoreboard":
            need(v.page == self.last_stage == "replay_hud" and self.last_speed == 1,
                 "unconfirmed_hud")
            stamp = self._button(v,"show_board",permit)
            v = self._settle({"mid_scoreboard"},permit,require_open=True)
            return self._reply(v) | {"input_ns":stamp}
        if op == "close_scoreboard":
            need(v.page == self.last_stage == "mid_scoreboard", "unexpected_ui")
            self._button(v,"hide_board",permit)
            return self._reply(self._settle({"replay_hud"},permit,require_open=True))
        need(op == "close_replay" and v.page in ("replay_hud","final_screen"),
             "unexpected_exit")
        if v.page == "final_screen":
            need(self.last_stage == "final_screen", "result_not_retained")
        self._button(v,"exit" if v.page == "replay_hud" else "dismiss_result",permit)
        closed = self._settle({"closed","file_picker"},permit,require_open=False)
        self.first = self.generation = None
        return self._reply(closed,"closed")

    def read_ui(self, image):
        self._admitted()
        need(self.first and self.generation and "play_1x" in self.used,
             "not_opened")
        # This callback has only the pixels. Neither the planned time nor the
        # requested stage or the decoder's counters can populate a reading.
        visual = self.pixels.inspect(image,self.panel)
        stage = visual["stage"]
        # Confirm the same application still has this generation open, without
        # feeding its claims to OCR. Host checks its own permit around read_ui().
        fresh = self._view(None)
        need(fresh.source_open and fresh.page == stage and
             fresh.generation == self.generation, "source_or_stage_changed")
        verified = False
        if stage in ("mid_scoreboard","final_screen"):
            start = time.monotonic_ns()
            verified = self.owner.roster_matches(self.generation,image,timeout=0.25)
            need(verified is True and time.monotonic_ns()-start < NS//4,
                 "unverified_panel_roster")
        fields = vision.host_fields(visual,verified_source=fresh.source_open,
                                    last_visible_speed=self.last_speed,roster_verified=verified)
        self.last_stage, self.last_speed = stage, fields["speed"]
        return fields

    def stop(self):
        """Close this engine only. The supervisor owns stop, receipt and billing."""
        if self.stopped:
            return
        self.stopped = True
        try:
            if self.allowed:
                self.owner.close_bound_session(self.lease["session"],timeout=0.5)
        finally:
            self.allowed = False
            if self.pixels:
                self.pixels.close()


def serve_normal(channel, plan, lease_sha, *, replay, client, operator, cutoff, wine_panel):
    """Owner-side binding to the one existing host loop. Never called by the job parser."""
    from vg.tools.native_capture_host import serve_native
    engine = NormalUI(operator=operator, cutoff=cutoff, wine_panel=wine_panel)
    return serve_native(channel, engine, plan, lease_sha, replay=replay, client=client)


def inspect_retained(path):
    path = Path(path)
    need(path.is_file() and not path.is_symlink() and 0 < path.stat().st_size <= 8*1024**2,
         "local_image_required")
    raw = path.read_bytes()
    if path.name.endswith((".xwd.gz",".xwd")):
        image = frames.read_xwd(raw)[1]
    else:
        with Image.open(io.BytesIO(raw),formats=("PNG","JPEG")) as inp:
            need(inp.size in (*vision.PHOTOS,vision.WINE) and getattr(inp,"n_frames",1) == 1,
                 "unsupported_display")
            image = inp.convert("RGB")
    with vision.Pixels() as reader:
        observed = reader.inspect(image)
    return dict(schema="vg.retained-normal-ui.v1",measured=observed,active_lease=False,
                actions=0,new_replays=0,new_captures=0,independent_review=False)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Read one earlier private replay image only.")
    parser.add_argument("image",type=Path)
    args = parser.parse_args(argv)
    try:
        out = inspect_retained(args.image)
    except (Blocked, OSError, ValueError, RuntimeError, Image.DecompressionBombError) as exc:
        print(json.dumps(dict(error=exc.code if isinstance(exc,Blocked) else "image_error")))
        return 2
    print(json.dumps(out,sort_keys=True))
    return 0 if out["measured"]["stage"] != "unknown" else 1


if __name__ == "__main__":
    raise SystemExit(main())
