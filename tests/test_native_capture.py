"""Public replay CLI and the restricted host contract using temporary synthetic sources only."""
from __future__ import annotations

import gzip
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

from vg.tools import native_bridge as b
from vg.tools import native_capture as c
from vg.tools import native_capture_host as host
from vg.tools import native_frames as f
from vg.tools.native_frames import Blocked, document, encode, fresh, sha

try:
    import PIL
except ImportError:
    PIL = None
else:
    from tests.native_host_fixture import Fixture, PIN, command, sample

MID, END = "mid_scoreboard", "final_screen"


class TimingTests(unittest.TestCase):
    def test_estimate_honours_throughput_and_reserve(self):
        self.assertTrue(c.result_fits(200*b.NS, 45, 1100, 1))
        self.assertFalse(c.result_fits(200*b.NS, 45, 1100, 1.5))
        self.assertFalse(c.result_fits(1679*b.NS, 45, 46, .25))
        self.assertFalse(c.result_fits(1, None, 1100, 1))
        self.assertFalse(c.result_fits(1, 42, 1100, float("nan")))

    def test_legacy_ledger_never_sorted_or_repaired(self):
        self.assertEqual(f.ledger(b"001 1 27 101\n002 1 26 102\n")[1], (2, 1, 26, 102))
        for tail in ("1 1 26 102", "3 1 26 102", "2 0 26 102", "2 1 26 101", "2 1 26"):
            with self.subTest(tail=tail), self.assertRaises(Blocked):
                f.ledger(("1 1 27 101\n"+tail).encode())

    def test_continuity_requires_both_clocks_and_measured_intervals(self):
        row = dict(hud_second=4, playhead_second=5, observed_record_us=50,
                   receipt_ms=1000, pixel_sha256="a")
        after = dict(row, hud_second=3, playhead_second=7, observed_record_us=10, receipt_ms=2001)
        self.assertEqual(c._continuity(row, after), {"clock_reversal", "skipped_seconds",
                         "sample_gap", "record_reversal", "duplicate_pixels"})


@unittest.skipIf(PIL is None, "optional Pillow not installed")
class PrivateCase(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def job(self, **opts):
        if opts.get("route") in ("post-seek", "sequential-5x"):
            opts.setdefault("finish", "skip")
        return Fixture(self.root/("case-"+str(len(list(self.root.iterdir())))), **opts)

    def reject(self, args, reason=None):
        status, doc = command(args)
        self.assertEqual((status, doc["status"]), (2, "blocked"))
        self.assertFalse(doc["accepted_for_index"])
        if reason:
            self.assertEqual(doc["reason"], reason)


class PreflightTests(PrivateCase):
    def test_plan_and_preflight_no_side_effects(self):
        j = self.job()
        path = self.root/"new.json"
        code, plan = command(["plan", j.replay, "--target", "0:04", "--save", path], cli=True)
        self.assertEqual((code, plan["status"], plan["actions"]), (0, "planned", 0))
        self.assertEqual(path.read_bytes(), j.plan_path.read_bytes())
        self.assertNotIn(j.plan["scope"], str(plan))
        self.assertNotIn(j.plan["order_sha256"], str(plan))
        self.assertNotIn(str(self.root), str(plan))
        code, ready = command(j.args()+["--validate-only"], cli=True)
        self.assertEqual((code, ready["status"], ready["actions"]), (0, "preflight_ready", 0))
        self.assertFalse(j.out.exists())
        self.assertFalse((j.channel/"claimed.json").exists())
        self.assertFalse(j.engine.ops)

    def test_no_replace_or_out_of_range(self):
        j = self.job()
        prior = j.plan_path.read_bytes()
        self.reject(["plan", j.replay, "--target", "0:04", "--save", j.plan_path])
        self.assertEqual(j.plan_path.read_bytes(), prior)
        self.reject(["plan", j.replay, "--target", "0:07", "--save", self.root/"late.json"],
                    "target_outside_recording")
        self.reject(["plan", j.replay, "--target", "0:04", "--route", "sequential-5x",
                     "--save", self.root/"bad.json"], "scout_must_skip_result")
        self.reject(["plan", j.replay, "--target", "0:04", "--seek-to", "0:01",
                     "--save", self.root/"bad.json"], "unexpected_seek")

    def test_no_implicit_authorization(self):
        j = self.job()
        self.reject(j.args(), "approval_required")
        self.reject(j.args()+["--validate-only", "--allow-controlled-replay"], "ambiguous_operation")
        self.reject(j.args()[:-1]+["--validate-only"], "engine_kind")
        for key in b.REQUIRED:
            j.lease[key] = 1
            j.arm()
            self.reject(j.args()+["--validate-only"], "missing_approval_or_guard")
            j.lease[key] = True
        self.assertFalse(j.engine.ops)
        j.lease["display"] = "remote:7"
        j.arm()
        self.reject(j.args()+["--validate-only"], "local_display_only")

    def test_monthly_limit_and_exact_pins(self):
        j = self.job()
        for seconds in (2099, 2100.0, True, 216001):
            j.lease["remaining_free_seconds"] = seconds
            j.arm()
            self.reject(j.args()+["--validate-only"], "free_budget")
        j.lease.update(remaining_free_seconds=2100)
        j.lease["cutoff_utc_ns"] += 1
        j.arm()
        self.reject(j.args()+["--validate-only"], "budget_pin")
        j = self.job()
        j.client.write_bytes(b"changed")
        self.reject(j.args()+["--validate-only"], "wrong_client")
        j = self.job()
        j.plan_path.write_bytes(j.plan_path.read_bytes()+b" ")
        self.reject(j.args()+["--validate-only"], "receipt_digest")
        j = self.job()
        j.lease["source_sha256"] = "0"*64
        j.arm()
        self.reject(j.args()+["--validate-only"], "lease_not_for_this_run")

    def test_missing_and_duplicate_sections(self):
        for name in ("fixture.2.vgr", "fixture.00.vgr"):
            j = self.job()
            (j.replay.parent/name).write_bytes(j.replay.read_bytes())
            self.reject(j.args()+["--validate-only"])

    def test_no_link_or_existing_exchange(self):
        j = self.job()
        marker = j.channel/"accepted-001.json"
        fresh(marker, b"{}")
        self.reject(j.args()+["--validate-only"], "stale_exchange_files")
        j = self.job()
        j.out.mkdir(mode=0o700)
        self.reject(j.args()+["--validate-only"], "new_evidence_directory_required")
        j = self.job()
        link = self.root/"app"
        link.symlink_to(j.client)
        args = j.args()
        args[args.index(j.client)] = link
        self.reject(args+["--validate-only"], "unsafe_job_path")

    def test_stale_heartbeat_and_wrong_window(self):
        j = self.job()
        path = j.channel/"watchdog.json"
        path.write_bytes(encode(document(path) | {"mono_ns":time.monotonic_ns()-6*b.NS}))
        self.reject(j.args()+["--validate-only"], "watchdog_stale")
        j.lease["window"] = dict(PIN, child_size=[1282, 722])
        j.arm()
        self.reject(j.args()+["--validate-only"], "unfocused_or_wrong_window")

    def test_output_remains_private(self):
        j = self.job()
        j.channel.chmod(0o755)
        self.reject(j.args()+["--validate-only"])
        self.assertFalse(j.out.exists())


class AcquisitionTests(PrivateCase):
    def test_window_only_and_both_focus_checks(self):
        raw = sample(1, MID, 4)
        calls, permits = [], []
        def permit():
            permits.append(True)
            return 1.2

        def query(program, *args, **options):
            calls.append((program, args))
            self.assertEqual(options["timeout"], 1.2)
            self.assertEqual(options["display"], ":7")
            self.assertNotIn("-root", args)
            if program == "xprop":
                return (b'WM_CLASS(STRING) = "Vainglory.exe", "Vainglory.exe"\n'
                        b'_NET_WM_PID(CARDINAL) = 42\n')
            if program == "xwininfo":
                w, h = PIN["top_size"] if args[1] == PIN["top"] else PIN["child_size"]
                return (f"Width: {w}\nHeight: {h}\nMap State: IsViewable\n"
                        "Parent window id: 0x10\n").encode()
            if program == "xdotool":
                self.assertEqual(args, ("getwindowfocus", "-f"))
                return b"16\n"
            self.assertEqual((program, args), ("xwd", ("-silent", "-id", PIN["child"])))
            return raw

        data, witness = f.window_xwd(PIN, display=":7", permit=permit, query=query)
        self.assertEqual((data, witness["raw_sha256"]), (raw, sha(raw)))
        self.assertEqual(len(calls), 9)
        self.assertEqual(len(permits), 10)

        def lost_focus(program, *args, **options):
            answer = query(program, *args, **options)
            return b"17" if program == "xdotool" and len(calls) == 9 else answer
        calls.clear()
        with self.assertRaisesRegex(Blocked, "focus_changed"):
            f.window_xwd(PIN, display=":7", permit=permit, query=lost_focus)
        with self.assertRaisesRegex(Blocked, "local_display_only"):
            f.window_xwd(PIN, display="other:7", permit=permit, query=query)
        with self.assertRaisesRegex(Blocked, "capture_deadline"):
            f.window_xwd(PIN, display=":7", permit=lambda: 0, query=query)

    def test_malformed_xwd_and_wrong_hash(self):
        data = sample(1, MID, 4)
        for malformed in (data[:-1], data+b"x", data[:100]+bytes(f.FRAME_BYTES),
                          data[:16]+struct.pack(">I", 1282)+data[20:],
                          gzip.compress(data, compresslevel=1)[:-10]):
            with self.assertRaises(Blocked):
                f.read_xwd(malformed)
        with self.assertRaisesRegex(Blocked, "xwd_hash_or_index"):
            f.keep_sample(self.root, 1, data, "f"*64, (1, 10, 888, 999))

    def test_untrusted_command_is_never_dispatched(self):
        j = self.job()
        plan, port, inputs = prepared(j)
        port.claim()
        peer = host.Host(j.channel, j.engine, plan, j.lease_sha, synthetic=True)
        when = time.monotonic_ns()
        first = port.identity | dict(op="bind", args={"click":[50, 50]}, id=1,
                                     issued_ns=when, deadline_ns=when+b.NS)
        fresh(j.channel/"request-001.json", encode(first))
        with self.assertRaisesRegex(Blocked, "unsupported_args"):
            peer.serve_next()
        self.assertEqual(j.engine.ops, [])
        self.assertEqual(j.engine.stops, 1)

    def test_timeout_cap_must_match_operation(self):
        j = self.job()
        plan, port, inputs = prepared(j)
        port.claim()
        with self.assertRaisesRegex(Blocked, "operation"):
            port.call("bind", 11)
        self.assertEqual(j.engine.ops, [])
        self.assertFalse(list(j.channel.glob("request-*")))

    def test_stale_response_is_rejected(self):
        j = self.job()
        plan, port, inputs = prepared(j)
        port.claim()
        fresh(j.channel/"reply-001.json", encode(dict(status="ok", nonce=sha(b"foreign"))))
        with self.assertRaisesRegex(Blocked, "stale_or_mismatched_response"):
            port.call("bind", 2)
        self.assertFalse(j.engine.ops)

    def test_timeouts_are_bounded_and_do_not_retry(self):
        j = self.job()
        plan, port, inputs = prepared(j)
        port.claim()
        current = [time.monotonic_ns()]
        port.budget.mono = lambda: current[0]
        def jump(_):
            current[0] += b.NS
        with patch.object(b.time, "sleep", jump), self.assertRaisesRegex(Blocked, "timeout_bind"):
            port.call("bind", 1)
        self.assertEqual(len(list(j.channel.glob("request-*.json"))), 1)
        self.assertEqual(j.engine.ops, [])


def prepared(j):
    """Invoke the real preparation function with the CLI parser's exact values."""
    with patch.object(c, "run", return_value={"status":"preflight_ready"}) as fake:
        command(j.args()+["--validate-only"])
        args = fake.call_args.args[0]
    return c.prepare_job(args)


class CLITests(PrivateCase):
    def invoke(self, job, exit_code, status, *, cli=False):
        code, result = job.invoke(cli=cli)
        self.assertEqual((code, result["status"]), (exit_code, status), result)
        self.assertEqual(result["stop"], "stopped_confirmed")
        self.assertEqual(job.engine.stops, 1)
        self.assertGreater(job.provider.requests, 0)
        self.assertEqual(result["native_frames_reported_by_host"], 0)
        self.assertTrue(result["record_bracket_is_projection"])
        self.assertEqual(result["new_independent_games"], 0)
        self.assertFalse(result["accepted_for_index"])
        self.assertNotIn("test_name_", str(result))
        self.assertNotIn(str(job.folder), str(result))
        return result

    def test_one_command_both_stages_private_review_and_recovery(self):
        j = self.job()
        result = self.invoke(j, 0, "pending_independent_review", cli=True)
        self.assertEqual(result["handoff"], [END, MID])
        self.assertEqual(result["record_cursor_frames"], 0)
        self.assertEqual(j.engine.ops, ["bind", "open_file", "play_1x", "progress", "open_scoreboard",
                                        "burst", "close_scoreboard", "wait_result", "close_replay"])
        self.assertEqual((result["actions"], result["frames_retained"]), (9, 7))
        self.assertTrue(j.provider.ledger_before_stop)
        self.assertEqual(len(f.ledger((j.out/"samples.tsv").read_bytes())), 7)
        code, mid = j.review(MID, cli=True)
        self.assertEqual((code, mid["totals"]["equal"], mid["totals"]["expected"]), (0, 40, 40))
        code, final = j.review(END, mismatch=True, cli=True)
        t = final["totals"]
        self.assertEqual((code, t["expected"], t["compared"], t["equal"], t["unequal"],
                          t["not_observed"]), (1, 40, 39, 38, 1, 1))
        for _ in range(2):
            code, recovered = command(["recover", "--channel", j.channel, "--out", j.out,
                                       "--lease-sha256", j.lease_sha], cli=True)
            self.assertEqual((code, recovered["status"], recovered["new_commands"]),
                             (0, "stopped_confirmed", 0))
        self.assertEqual(len(list(j.channel.glob("request-*.json"))), 9)
        self.assertEqual(j.engine.stops, 1)

    def test_threes_and_short_job(self):
        j = self.job(n=3, finish="skip", fault="start_at_one")
        result = self.invoke(j, 0, "pending_independent_review")
        self.assertEqual(result["handoff"], [MID])
        self.assertNotIn("wait_result", j.engine.ops)
        code, audit = j.review(MID, cli=False)
        self.assertEqual((code, audit["totals"]["equal"], audit["totals"]["expected"]), (0, 24, 24))

    def test_scouting_never_scores_or_requests_a_result(self):
        for route, op in (("sequential-5x", "speed_5x"), ("post-seek", "seek")):
            with self.subTest(route=route):
                j = self.job(route=route)
                result = self.invoke(j, 1, "withheld")
                self.assertEqual(result["handoff"], [])
                self.assertIn("exploration_only", result["withheld"][MID])
                self.assertIn(op, j.engine.ops)
                self.assertNotIn("wait_result", j.engine.ops)
                self.assertFalse(list(j.out.glob("*.review.json")))

    def test_seek_requires_ack_and_landing(self):
        for fault, reason in (("seek", "wrong_seek_landing"), ("wrong_ack", "seek_not_acknowledged")):
            j = self.job(route="post-seek", fault=fault)
            result = self.invoke(j, 2, "failed")
            self.assertEqual(result["reason"], reason)
            self.assertNotIn("open_scoreboard", j.engine.ops)

    def test_replay_and_capture_errors_stop_without_handoff(self):
        for fault, reason in (("crash","crash"), ("source","file_open_not_proven"),
                              ("unexpected_speed", "unexpected_speed_seek_or_source"),
                              ("login","login"), ("wrong_ui","wrong_scoreboard"),
                              ("wrong_record","record_cursor_origin"), ("stale","bad_receipt_time"),
                              ("focus","unfocused_or_wrong_window"), ("changed_input","source_changed"),
                              ("wrong_terminal","wrong_terminal_screen"),
                              ("late_start","not_from_beginning"), ("cursor_reverse","record_reversal"),
                              ("open","replay_close_not_confirmed")):
            with self.subTest(fault=fault):
                j = self.job(fault=fault)
                result = self.invoke(j, 2, "failed")
                self.assertEqual(result["reason"], reason)
                self.assertFalse(result["handoff"])
                self.assertFalse((j.out/"handoff.json").exists())
                if fault == "focus":
                    self.assertTrue((j.channel/"sample-003.json").is_file())
                    self.assertFalse((j.channel/"sample-004.json").exists())

    def test_missing_wrong_and_duplicate_frames_never_imputed(self):
        for fault, reason in (("skip","target_not_observed"), ("reverse","clock_reversal"),
                              ("duplicate","duplicate_pixels"), ("clock","clock_disagreement"),
                              ("obscured","obscured_clock"), ("roster","roster_unchecked"),
                              ("outside","record_outside_bracket")):
            with self.subTest(fault=fault):
                j = self.job(fault=fault)
                result = self.invoke(j, 1, "partial")
                self.assertIn(reason, result["withheld"][MID])
                self.assertEqual(result["handoff"], [END])
                self.assertFalse((j.out/(MID+".review.json")).exists())
        j = self.job(fault="result_clock")
        result = self.invoke(j, 1, "partial")
        self.assertIn("terminal_clock_uncertain", result["withheld"][END])
        self.assertEqual(result["handoff"], [MID])

    def test_exposed_cursor_must_be_observed_and_bound_to_the_bracket(self):
        j = self.job(fault="cursor")
        result = self.invoke(j, 0, "pending_independent_review")
        self.assertEqual(result["handoff"], [END, MID])
        self.assertEqual(result["record_cursor_frames"], 7)
        row = document(j.out/"samples"/"000004"/"receipt.json")
        self.assertEqual((row["observed_record_us"], row["record_basis"]), (4000000, "host_record_cursor"))

    def test_pins_include_unselected_frames_and_stop_evidence(self):
        j = self.job()
        self.invoke(j, 0, "pending_independent_review")
        self.assertEqual(j.review(MID, cli=False)[0], 0)
        args = j.review_args(MID)
        for path, reason in ((j.out/"samples"/"000001"/"receipt.json", "receipt_digest"),
                             (j.out/"samples"/"000001"/"sample-001.xwd", "xwd_readback"),
                             (j.out/"samples"/"000001"/"sample-001.xwd.gz", "gzip_readback"),
                             (j.out/(MID+".png"), "png_digest"), (j.out/"stopped.json", "trace_changed"),
                             (j.out/"request-003.json", "trace_changed"), (j.out/"handoff.json", "receipt_digest"),
                             (j.replay, "review_recording_changed")):
            with self.subTest(reason=reason):
                data = path.read_bytes()
                path.write_bytes(data+b" ")
                self.reject(args, reason)
                path.write_bytes(data)
        self.assertEqual(command(args)[0], 0)
