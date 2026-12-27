"""Admission and timing tests only. Never start a host, display, provider or replay."""
from __future__ import annotations

import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest

from vg.tools import native_bridge as bridge
from vg.tools import native_contract as rules
from vg.tools import native_job as job
from vg.tools.native_frames import Blocked, encode, fresh, refresh, sha

try:
    import PIL
except ImportError:
    PIL = None
else:
    from tests.native_host_fixture import Fixture, command


class DisplayGates(unittest.TestCase):
    def test_the_exact_observed_approach_is_required_twice(self):
        self.assertFalse(rules.approach(42, 41, None))
        self.assertTrue(rules.approach(42, 42, 42))
        self.assertTrue(rules.approach(42, 42, 42, opening=True))
        for second in (41, 43):
            with self.assertRaisesRegex(Blocked, "missed_scoreboard_open"):
                rules.approach(42, second, second, opening=True)
        with self.assertRaisesRegex(Blocked, "missed_scoreboard_open"):
            rules.approach(42, 43, 43)
        for pos in (None, 41, 43, True):
            with self.assertRaisesRegex(Blocked, "clock_error"):
                rules.approach(42, 42, pos)

    def test_a_full_second_of_latency_is_already_too_late(self):
        rules.fresh_input(1, rules.NS)
        for stamp in (0, 1+rules.NS, True):
            with self.assertRaisesRegex(Blocked, "stale_display_before_input"):
                rules.fresh_input(1, stamp)

    def test_prior_host_cannot_arm_from_a_good_inventory(self):
        inventory = dict(schema_version="vgr.linux_host.preflight.v1",
                         client_check=dict(reference_match=True), native_allowed=True)
        self.assertEqual(rules.host_problems(inventory), ["observation_only_host"])
        self.assertIn("unsupported_host", rules.host_problems({}))
        self.assertIn("private_display_unverified", rules.measured_runtime({}))
        self.assertIn("wow64_unverified", rules.measured_runtime({}))
        self.assertIn("runtime_scope_unverified", rules.measured_runtime({}))
        malformed = dict(x11=None, wow64_console=[], native_allowed=False)
        self.assertIn("observation_only_runtime", rules.measured_runtime(malformed))
        self.assertIn("private_display_unverified", rules.measured_runtime(malformed))


@unittest.skipUnless(os.name == "posix" and PIL is not None, "private Linux host with Pillow")
class RequestGates(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.fixture = f = Fixture(self.root, finish="require")
        f.replay.chmod(0o400)
        policy = {k: f.plan[k] for k in ("sections", "team_size", "lead", "target", "nominal_seconds")}
        policy["order_token"] = rules.order_token(f.plan)

        def pin(name, doc):
            path = self.root/name
            fresh(path, encode(doc))
            return dict(path=str(path), sha256=sha(encode(doc)))

        self.body = dict(schema=rules.JOB_SCHEMA, policy=policy, first=str(f.replay), session=None,
                         host=pin("inventory.json", dict(schema_version="vgr.linux_host.preflight.v1")),
                         runtime=pin("measurement.json", dict(
                             x11=dict(ready=False, log="Cannot establish any listening sockets"),
                             wow64_console=dict(exit=1, log="socket: Operation not permitted"),
                             game_client_started=False, game_network=False, desktop_used=False,
                             linux_only=True)))
        self.path = self.root/"request.json"

    def inspect(self, *, pin=None, cli=False, armed=False):
        fresh(self.path, encode(self.body))
        args = ["job", self.path, "--sha256", pin or sha(encode(self.body))]
        if armed:
            args.append("--allow-controlled-replay")
        return command(args, cli=cli)

    def test_one_command_does_not_send_to_an_observation_host_even_with_flag(self):
        f = self.fixture
        before = {p.name:p.read_bytes() for p in f.channel.iterdir()}
        code, report = self.inspect(cli=True, armed=True)
        self.assertEqual((code, report["status"]), (2, "blocked"))
        self.assertTrue({"no_approved_session", "x11_socket_denied", "wine_socket_denied",
                         "observation_only_host"}.issubset(report["blockers"]))
        self.assertTrue(report["source_order_checked"])
        self.assertEqual((report["actions"], report["frames_retained"]), (0, 0))
        self.assertFalse(report["sent_open_request"] or f.out.exists())
        self.assertEqual(before, {p.name:p.read_bytes() for p in f.channel.iterdir()})
        self.assertNotIn(str(self.root), str(report))
        self.assertNotIn(self.body["policy"]["order_token"], str(report))

    def test_source_bundle_must_match_the_independent_order_pin(self):
        self.body["policy"]["order_token"] = "0"*64
        self.assertEqual(self.inspect()[1]["reason"], "unrecognized_family")

    def test_a_different_schedule_is_rejected(self):
        self.body["policy"]["lead"] += 1
        self.assertEqual(self.inspect()[1]["reason"], "unexpected_recording_or_schedule")

    def test_read_only_siblings_before_decoder_reads(self):
        f = self.fixture
        f.replay.chmod(0o600)
        with self.assertRaisesRegex(Blocked, "use_private_read_only_copy"):
            job.require_readonly(f.replay)
        f.replay.chmod(0o400)
        sibling = f.replay.with_name("fixture.1.vgr")
        sibling.symlink_to(f.client)
        with self.assertRaisesRegex(Blocked, "use_private_read_only_copy"):
            job.require_readonly(f.replay)

    def test_host_evidence_pin_and_request_pin_are_mandatory(self):
        self.body["host"]["sha256"] = "0"*64
        self.assertEqual(self.inspect()[1]["reason"], "receipt_digest")
        self.path = self.root/"changed.json"
        self.assertEqual(self.inspect(pin="1"*64)[1]["reason"], "receipt_digest")

    def test_synthetic_lease_cannot_publish_a_live_request(self):
        f = self.fixture
        with self.assertRaisesRegex(Blocked, "engine_kind"):
            job.publish_request(self.path, replay=f.replay, plan_path=f.plan_path, client=f.client,
                                channel=f.channel, out=f.out, lease_sha=f.lease_sha, host_sha="a"*64)
        self.assertFalse(self.path.exists() or (f.channel/"claimed.json").exists())

    def test_dead_capture_host_during_a_long_wait(self):
        f = self.fixture
        receipt = dict(host_pid=42, ready_ns=1)
        digest = sha(encode(receipt))
        key = f.channel/"host-alive.json"
        stale = dict(host_pid=42, mono_ns=1, ready_sha256=digest)
        for change in ({}, dict(host_pid=43, mono_ns=time.monotonic_ns()),
                       dict(ready_sha256="0"*64, mono_ns=time.monotonic_ns())):
            refresh(key, encode(stale | change))
            with self.assertRaisesRegex(Blocked, "host_not_live"):
                rules.host_alive(f.channel, digest, receipt)

    def test_supervisor_change_and_old_pulse_are_fatal(self):
        f = self.fixture
        budget = bridge.Budget(f.lease)
        other = os.getpid()+1
        base = dict(session=f.lease["session"], state="armed", provider_running=True,
                    engine_alive=True, cutoff_utc_ns=f.lease["cutoff_utc_ns"],
                    provider_target_sha256=f.lease["provider_target_sha256"],
                    lease_sha256=f.lease_sha, supervisor_pid=other, mono_ns=time.monotonic_ns())
        for change, reason in ((dict(supervisor_pid=other+1), "supervisor_changed"),
                               (dict(lease_sha256="b"*64), "independent_supervisor_missing"),
                               (dict(mono_ns=0), "watchdog_stale")):
            refresh(f.channel/"watchdog.json", encode(base | change))
            with self.assertRaisesRegex(Blocked, reason):
                bridge.heartbeat(f.channel, f.lease, budget, supervisor=other, lease_sha=f.lease_sha)


if __name__ == "__main__":
    unittest.main()
