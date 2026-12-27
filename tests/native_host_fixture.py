"""Synthetic engine for the public capture CLI. Uses no display, game or provider."""
from __future__ import annotations

from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import struct
import subprocess
import sys
import threading
import time

from PIL import Image, ImageDraw

from tests.test_screen_audit import recording, fill
from tests.test_match_timeline import end
from tests.test_native_inventory import packet
from vg.tools import native_bridge as bridge
from vg.tools import native_capture as capture
from vg.tools import native_capture_host as host
from vg.tools.native_watchdog import Watchdog
from vg.tools.native_frames import Blocked, document, encode, fresh, sha, need


PIN = dict(pid=42, top="0x10", child="0x20", focus="0x10", visible=True,
           top_size=[1282,722], child_size=[1280,720], **{"class":"vainglory.exe"})


def sample(index, stage, second, total=7, n=5):
    image = Image.new("RGB", (1280,720), "#13282f")
    draw = ImageDraw.Draw(image)
    draw.text((40,40), f"SYNTHETIC / {stage} / {index}", "white")
    draw.text((615,27), capture.clock_label(second), "white")
    if stage != "final_screen":
        draw.text((329,682), capture.clock_label(second)+" / "+capture.clock_label(total), "white")
    if stage == "final_screen":
        draw.text((540,60), "VICTORY", "white")
    if stage == "mid_scoreboard":
        draw.text((420,632), "SURRENDER       CLOSE", "white")
    if stage != "replay_hud":
        for i in range(2*n):
            draw.text((65+640*(1-i//n),120+72*(i%n)),f"test_name_{i}    {i}/1/2    {3+i}", "white")
    header = [100,7,2,24,1280,720,0,0,32,0,32,32,5120,4,0xff0000,0xff00,0xff,
              8,256,0,1280,720,0,0,0]
    return struct.pack(">25I", *header)+image.tobytes("raw", "BGRX")


class FakeEngine:
    def __init__(self, job, fault):
        self.job, self.fault = job, fault
        self.plan = job.plan
        self.seek = self.count = self.bursts = self.stops = 0
        self.speed = 1
        self.ops = []

    def authorized(self, lease, plan):
        return lease == self.job.lease and lease["kind"] == "synthetic" and plan == self.plan

    def perform(self, op, args, number, permit):
        permit()
        self.ops.append(op)
        self.op = op
        if op == "open_file" and self.fault == "crash":
            raise RuntimeError("synthetic crash")
        if op == "speed_5x":
            self.speed = 5
        if op == "seek":
            self.seek = number
        stages = dict(bind="isolated_window",open_file="loaded",play_1x="replay_hud",
                      speed_5x="playing",seek="seeking",settle="replay_hud",progress="replay_hud",
                      open_scoreboard="mid_scoreboard",burst="mid_scoreboard",
                      close_scoreboard="replay_hud",wait_result="final_screen",close_replay="closed")
        data = dict(state=stages[op], ready=True, window=PIN, speed=self.speed,
                    seek_id=self.seek, source_open=op not in ("bind","close_replay"))
        if op == "open_file":
            data.update(opened_order_sha256=self.plan["order_sha256"], opened_scope=self.plan["scope"],
                        opened_sections=self.plan["sections"], source_read_only=True)
            if self.fault == "source":
                data["opened_order_sha256"] = "0"*64
        if op == "seek":
            data["target"] = args["target"] + int(self.fault == "wrong_ack")
        if op == "progress":
            self.lead=args["stop_at"]
            if self.fault == "unexpected_speed":
                data["speed"] = 5
        if op == "open_scoreboard" and self.fault == "login":
            raise Blocked("login")
        if op == "close_replay" and self.fault == "open":
            data["source_open"] = True
        if op == "close_replay" and self.fault == "changed_input":
            self.job.replay.write_bytes(self.job.replay.read_bytes()+b"changed")
        return data

    def capture(self, stage, permit):
        start = time.monotonic_ns()
        permit()
        self.count += 1
        if self.op == "play_1x":
            second = 2 if self.fault == "late_start" else int(self.fault == "start_at_one")
        elif self.op == "settle":
            second = self.plan["seek_to"] + int(self.fault == "seek")
        elif self.op == "progress":
            second = self.lead
        elif self.op == "burst":
            self.bursts += 1
            second = self.plan["target"] - 2 + self.bursts
            if self.fault == "skip" and self.bursts >= 2:
                second += 1
            if self.fault == "reverse" and self.bursts == 3:
                second -= 2
        else:
            second = 7
        terminal = stage == "final_screen"
        if terminal and self.fault == "result_clock":
            second -= 1
        raw = sample(self.count, stage, second, n=self.plan["team_size"])
        if self.op == "burst" and self.fault == "duplicate" and self.bursts == 2:
            raw = self.last
        self.last = raw
        data = dict(stage=stage, hud_second=None if terminal else second,
                    playhead_second=None if terminal else second,
                    scrubber_total=None if terminal else 7,
                    result_second=second if terminal else None,
                    terminal_cue="victory_banner" if terminal else None,
                    in_play_controls=not terminal, rosters_checked=stage!="replay_hud",
                    speed=self.speed, seek_id=self.seek, ready=True,
                    observed_record_us=None, record_basis="not_exposed")
        receipt = dict(before=PIN, after=PIN, raw_sha256=sha(raw),start_ns=start,
                       end_ns=time.monotonic_ns(),receipt_ms=time.time_ns()//1_000_000)
        if self.fault in ("cursor", "outside", "cursor_reverse"):
            # This is an artificial exposed cursor. Do not invent one for real recordings.
            data.update(observed_record_us=second*1_000_000, record_basis="host_record_cursor")
            if self.fault == "outside":
                data["observed_record_us"] += 10_000_000
            if self.fault == "cursor_reverse" and self.bursts == 2:
                data["observed_record_us"] = 1
        if self.fault == "wrong_terminal" and terminal:
            data["terminal_cue"] = None
        if self.op == "burst" and self.bursts == 2:
            if self.fault == "obscured":
                data["playhead_second"] = None
            if self.fault == "clock":
                data["playhead_second"] -= 1
            if self.fault == "wrong_ui":
                data["in_play_controls"] = False
            if self.fault == "focus":
                receipt["after"] = dict(PIN,focus="0x11")
            if self.fault == "stale":
                receipt["start_ns"] = start-100_000_000_000
            if self.fault == "wrong_record":
                data["observed_record_us"] = second*1_000_000
            if self.fault == "roster":
                data["rosters_checked"] = False
        return raw, data, receipt

    def stop(self):
        self.stops += 1


class SimulatedProvider:
    """Synthetic status and stop only. There is no provision or resume function."""

    def __init__(self, job):
        self.job = job
        self.alerts = []
        self.requests = 0
        self.confirm = True
        self.healthy = True
        self.meter_ok = True

    def authorized(self, lease, plan):
        return self.job.engine.authorized(lease, plan)

    def request_stop(self, *, timeout):
        assert 0 < timeout <= .5
        self.ledger_before_stop = (self.job.channel/"samples.tsv").is_file()
        self.requests += 1

    def observe(self, *, timeout):
        assert 0 < timeout <= .5
        closed = bool(self.requests and self.confirm and self.job.engine.stops)
        return dict(session=self.job.lease["session"], pinned_target=True,
                    state="stopped" if closed else "running", engine_alive=not closed,
                    healthy=self.healthy, meter_ok=self.meter_ok,
                    engine_closed=closed, provider_confirmed=closed)

    def alert(self, reason, *, timeout):
        assert 0 < timeout <= .5
        self.alerts.append(reason)


class Fixture:
    """Prepare one fresh private exchange in a caller-supplied temporary folder."""
    def __init__(self, path, *, route="sequential-1x", fault="", finish="auto", n=5):
        self.folder=Path(path).resolve()
        self.folder.mkdir(mode=0o700,exist_ok=True)
        self.channel=self.folder/"channel"; self.channel.mkdir(mode=0o700)
        folder=self.folder/"match";folder.mkdir(mode=0o700)
        self.replay=folder/"fixture.0.vgr"
        ending=packet(7,1)+end(7)
        raw=recording(n)
        assert raw.endswith(ending)
        self.replay.write_bytes(raw[:-len(ending)] + b"".join(packet(t,1) for t in (3.7,4.1,4.8,5.1))+ending)
        self.client=self.folder/"fixture.not-executable"
        self.client.write_bytes(b"inert / offline fixture")
        self.out=self.folder/"private"
        self.plan_path=self.folder/"plan.json"
        self.plan=capture.build_plan(self.replay,4,route,finish,1 if route=="post-seek" else None)
        fresh(self.plan_path,encode(self.plan))
        self.plan_sha=sha(encode(self.plan))
        self.client_sha=sha(self.client.read_bytes())
        utc = time.time_ns()
        self.lease=dict(schema="vg.local-replay-lease.v1", kind="synthetic", session=sha(b"fixture-session"),
                      plan_sha256=self.plan_sha, source_sha256=self.plan["order_sha256"],
                      client_sha256=self.client_sha, adapter_sha256=sha(b"fixture-host"),
                      provider_target_sha256=sha(b"fixture-target"), display=":77",
                      **dict.fromkeys(bridge.REQUIRED,True), provider="fixture", remaining_free_seconds=2100,
                      start_utc_ns=utc, start_mono_ns=time.monotonic_ns(), cutoff_utc_ns=utc+2100*bridge.NS,
                      stop_by_utc_ns=utc+1800*bridge.NS, window=PIN,capture_scope="one_game_child",
                      source_route="normal_read_only_open")
        self.fault = fault
        self.engine=FakeEngine(self,fault)
        self.provider = SimulatedProvider(self)
        self.thread=None
        self.finished=threading.Event()
        self.errors=[]
        self.arm()

    def arm(self):
        self.lease_sha=sha(encode(self.lease))
        (self.channel/"lease.json").write_bytes(encode(self.lease))
        self.beat()

    def beat(self):
        watch=dict(session=self.lease["session"],state="armed",provider_running=True,engine_alive=True,
                   cutoff_utc_ns=self.lease["cutoff_utc_ns"],mono_ns=time.monotonic_ns())
        marker=self.channel/"watchdog.next"
        fresh(marker, encode(watch))
        marker.replace(self.channel/"watchdog.json")

    def serve(self):
        peer=host.Host(self.channel,self.engine,self.plan,self.lease_sha,synthetic=True)
        watch=Watchdog(self.channel, self.plan, self.lease_sha, self.provider, synthetic=True)
        start=time.monotonic()
        last=0
        while time.monotonic()-start<45 and not self.finished.is_set():
            if (time.monotonic()-last>0.3 or (self.channel/"stop-now").exists()):
                if watch.step() is not None:
                    return
                last=time.monotonic()
            if not peer.done:
                try:
                    peer.serve_next()
                except (RuntimeError, ValueError, OSError) as error:
                    self.errors.append(type(error).__name__)
            time.sleep(0.005)
        raise RuntimeError("fixture was not closed")

    def args(self):
        return ["run",self.replay,"--client",self.client,"--plan",self.plan_path,"--channel",self.channel,
                "--out",self.out,"--lease-sha256",self.lease_sha,"--client-sha256",self.client_sha,
                "--plan-sha256",self.plan_sha,"--synthetic"]

    def invoke(self, *, cli=False):
        self.thread=threading.Thread(target=self.serve,daemon=True)
        self.thread.start()
        try:
            result=command(self.args()+["--allow-controlled-replay"],cli=cli)
            self.thread.join(timeout=3)
            assert not self.thread.is_alive()
            return result
        finally:
            self.finished.set()

    def review(self, stage, *, mismatch=False, cli=True):
        mid=stage=="mid_scoreboard"
        form=self.out/(stage+".review.json")
        d=document(form)
        assert all(x["name"] is None and x["kills"] is None for x in d["players"])
        d=fill(d,self.plan["team_size"],mid=mid)
        d["clock"]="0:04" if mid else "0:07"
        if mismatch:
            d["players"][0]["kills"]+=1
            d["players"][1]["cs"]=None
        form.write_bytes(encode(d))
        return command(self.review_args(stage), cli=cli)

    def review_args(self, stage):
        form = self.out/(stage+".review.json")
        return ["review", self.replay, "--out", self.out, "--stage", stage,
                        "--plan-sha256",self.plan_sha,"--review-sha256",sha(form.read_bytes()),
                        "--handoff-sha256",sha((self.out/"handoff.json").read_bytes())]


def command(args, *, cli=False):
    args=list(map(str,args))
    if cli:
        proc=subprocess.run([sys.executable,"-B","-m","vg.tools.native_capture",*args],
                            cwd=Path(__file__).resolve().parents[1],capture_output=True,timeout=55)
        if proc.stderr:
            raise AssertionError(proc.stderr.decode()[-600:])
        return proc.returncode,json.loads(proc.stdout)
    stream=io.StringIO()
    with redirect_stdout(stream):
        code=capture.main(args)
    return code,json.loads(stream.getvalue())
