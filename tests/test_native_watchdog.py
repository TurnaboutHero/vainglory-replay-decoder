"""No sleeps, screens, executables, providers or credential access."""
from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from vg.tools import native_bridge as b
from vg.tools import native_watchdog as guard
from vg.tools.native_frames import Blocked, document, encode, fresh, refresh, sha

try:
    import PIL
except ImportError:
    PIL = None
else:
    from tests.native_host_fixture import Fixture, command

NS = b.NS


class Clock:
    def __init__(self, lease):
        self.utc, self.t0 = lease["start_utc_ns"], lease["start_mono_ns"]
        self.elapsed = self.wall_extra = 0

    def wall(self):
        return self.utc + self.elapsed + self.wall_extra

    def mono(self):
        return self.t0 + self.elapsed

    def wait(self, seconds):
        self.elapsed += round(seconds*NS)


class BudgetTests(unittest.TestCase):
    def setUp(self):
        lease = dict(start_utc_ns=10**18, start_mono_ns=10**12)
        self.clock = Clock(lease)
        self.budget = b.Budget(lease, wall=self.clock.wall, mono=self.clock.mono)

    def test_loading_has_a_distinct_deadline(self):
        self.clock.elapsed = 540*NS-1
        self.assertEqual(self.budget.remaining(), 1/NS)
        self.clock.elapsed += 1
        with self.assertRaisesRegex(Blocked, "not_ready_by_9_minutes"):
            self.budget.remaining()
        self.budget.ready = True
        with self.assertRaisesRegex(Blocked, "already_stopping"):
            self.budget.remaining()

    def test_no_action_at_thirty(self):
        self.budget.ready = True
        self.clock.elapsed = 1800*NS-1
        self.assertEqual(self.budget.remaining(), 1/NS)
        self.clock.elapsed += 1
        with self.assertRaisesRegex(Blocked, "stop_at_30_minutes"):
            self.budget.remaining()

    def test_faster_clock_wins_and_rollback_is_fatal(self):
        self.clock.elapsed = NS
        self.clock.wall_extra = 10*NS
        self.assertEqual(self.budget.sample(), 11*NS)
        self.clock.wall_extra -= 1
        with self.assertRaisesRegex(Blocked, "clock_rollback"):
            self.budget.remaining()

    def test_escalation_and_cutoff_are_exact(self):
        for t, outcome in ((1980*NS-1, "wait_stopped"), (1980*NS, "escalate"),
                           (2100*NS-1, "escalate"), (2100*NS, "limit_unconfirmed")):
            self.clock.elapsed = t
            self.assertEqual(self.budget.stop_phase(), outcome)


@unittest.skipIf(PIL is None, "optional Pillow not installed")
class WatchdogTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.job = j = Fixture(Path(folder.name))
        self.clock = c = Clock(j.lease)
        self.control = j.provider
        self.watch = guard.Watchdog(j.channel, j.plan, j.lease_sha, j.provider,
                                    synthetic=True, wall=c.wall, mono=c.mono)
        self.port = b.Exchange(j.channel, j.out, j.lease, j.lease_sha,
                               b.Budget(j.lease, wall=c.wall, mono=c.mono))
        self.watch.step()
        self.assertFalse(self.watch.stopping)
        self.port.claim()

    def pulse(self):
        refresh(self.job.channel/"worker.json", encode(self.port.identity | dict(
            mono_ns=self.clock.mono())))

    def test_stale_worker_trips_even_if_host_is_alive(self):
        self.clock.elapsed = 5*NS+1
        self.assertIsNone(self.watch.step())
        self.assertTrue(self.watch.stopping)
        self.assertGreater(self.control.requests, 0)
        self.assertIn("watchdog_fault", self.control.alerts)
        self.assertTrue((self.job.channel/"stop-now").exists())
        self.assertFalse((self.job.channel/"stopped.json").exists())
        self.assertEqual(self.job.engine.ops, [])

    def test_worker_cannot_claim_readiness_after_nine_minutes(self):
        self.clock.elapsed = 540*NS
        self.pulse()
        fresh(self.job.channel/"ready.json", encode(self.port.identity | dict(
            ready_mono_ns=self.clock.mono(), observed_hud=True)))
        self.watch.step()
        self.assertTrue(self.watch.stopping)
        self.assertFalse(self.watch.budget.ready)
        self.assertGreater(self.control.requests, 0)

    def test_full_boundaries_and_no_confirmation_after_request(self):
        self.port.mark_ready()
        for when in (540*NS, 1800*NS-1):
            self.clock.elapsed = when
            self.pulse()
            self.assertIsNone(self.watch.step())
            self.assertFalse(self.watch.stopping)
        self.clock.elapsed = 1800*NS
        self.pulse()
        self.watch.step()
        self.assertEqual(self.control.requests, 1)
        self.assertTrue(self.watch.stopping)
        self.assertFalse((self.job.channel/"stopped.json").exists())
        self.control.confirm = False
        self.job.engine.stop()
        self.clock.elapsed = 1980*NS
        self.watch.step()
        self.assertIn("escalate", self.control.alerts)
        self.assertEqual(self.control.requests, 2)
        self.assertFalse((self.job.channel/"stopped.json").exists())
        self.clock.elapsed = 2100*NS
        self.watch.step()
        self.assertIn("limit_unconfirmed", self.control.alerts)
        self.assertFalse((self.job.channel/"stopped.json").exists())
        self.assertEqual(self.port.close(), "limit_unconfirmed")
        self.assertTrue((self.job.channel/"escalate").exists())
        self.control.confirm = True
        self.clock.elapsed += 1
        self.assertEqual(self.watch.step(), "stopped_late")
        self.assertEqual(self.port.close(), "stopped_late")

    def test_confirmed_at_bound_is_valid_even_if_rechecked_later(self):
        token = b.request_stop(self.job.channel, self.port.identity, self.clock.mono())
        self.watch.step()
        self.job.engine.stop()
        self.clock.elapsed = 2100*NS
        self.assertEqual(self.watch.step(), "stopped_confirmed")
        self.clock.elapsed += 10*NS
        self.assertEqual(self.port.close(), "stopped_confirmed")
        self.assertEqual(self.port.stop_binding, token)
        self.assertEqual(self.job.engine.ops, [])

    def test_meter_lost_latches_stop(self):
        self.control.meter_ok = False
        self.watch.step()
        self.assertTrue(self.watch.stopping)
        self.control.meter_ok = True
        self.watch.step()
        self.assertEqual(self.control.requests, 1)
        self.clock.elapsed = 10*NS
        self.watch.step()
        self.assertEqual(self.control.requests, 2)
        with self.assertRaisesRegex(Blocked, "stop_already_requested"):
            self.port.guard()

    def test_lost_alert_and_first_stop_fail_still_retry(self):
        attempts = []
        def failed(*, timeout):
            attempts.append(timeout)
            raise TimeoutError
        self.control.request_stop = failed
        self.control.alert = lambda *a, **k: failed(**k)
        self.control.healthy = False
        self.watch.step()
        self.assertTrue(self.watch.stopping)
        self.assertEqual(len(attempts), 2)
        self.clock.elapsed = 10*NS
        self.watch.step()
        self.assertEqual(len(attempts), 4)
        self.assertFalse((self.job.channel/"stopped.json").exists())

    def test_adapter_timeout_is_fail_closed(self):
        def no_reply(*, timeout):
            raise TimeoutError
        self.control.observe = no_reply
        self.watch.step()
        self.assertTrue(self.watch.stopping)
        self.assertIn("watchdog_fault", self.control.alerts)
        self.assertFalse((self.job.channel/"stopped.json").exists())

    def test_altered_provider_identity_never_confirms(self):
        self.control.observe = lambda **kwargs: dict(
            state="stopped", provider_confirmed=True, session="foreign", engine_closed=True,
            pinned_target=True)
        self.watch.step()
        self.assertGreater(self.control.requests, 0)
        self.assertFalse((self.job.channel/"stopped.json").exists())

    def test_bad_confirmation_rejected(self):
        token = b.request_stop(self.job.channel, self.port.identity, self.clock.mono())
        fresh(self.job.channel/"stopped.json", encode(token | dict(state="stopped",
             provider_confirmed=False, engine_closed=True, pinned_target=True,
             observed_utc_ns=self.clock.wall(), observed_mono_ns=self.clock.mono())))
        with self.assertRaisesRegex(Blocked, "invalid_stop_confirmation"):
            self.port.close()

    def test_foreign_binding_cannot_trigger_recovery(self):
        wrong = b.request_stop(self.job.channel, self.port.identity | {"nonce":sha(b"x")},
                               self.clock.mono())
        code, doc = command(["recover", "--channel", self.job.channel, "--out", self.job.out,
                             "--lease-sha256", self.job.lease_sha])
        self.assertEqual((code, doc["reason"]), (2, "foreign_stop_token"))
        self.assertEqual(document(self.job.channel/"stop-now"), wrong)
        self.assertEqual(self.job.engine.ops, [])

    def test_unapproved_actions_rejected_before_send(self):
        with self.assertRaisesRegex(Blocked, "operation"):
            self.port.call("surrender", 10)
        self.assertFalse(list(self.job.channel.glob("request-*")))

    def test_expired_command_never_sent_again(self):
        # A stop or replay attempt cannot reset the original measured start.
        self.clock.elapsed = 2100*NS
        with self.assertRaisesRegex(Blocked, "stop_at_30_minutes"):
            self.port.call("bind", 10)
        self.assertEqual(self.job.engine.ops, [])
