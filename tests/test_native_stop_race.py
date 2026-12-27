"""Stop requests may arrive during an observation. No target, clock or UI access."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock

from vg.tools import native_bridge as bridge
from vg.tools.native_frames import document, encode, fresh, sha
from vg.tools.native_watchdog import Watchdog


class StopReceiptRaceTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.channel = root = Path(folder.name).resolve()
        self.now = 1
        plan = {"order_sha256": sha(b"sections")}
        lease = dict.fromkeys(bridge.REQUIRED, True)
        lease.update(schema="vg.local-replay-lease.v1", kind="synthetic", provider="fixture",
                     plan_sha256=sha(encode(plan)), client_sha256=sha(b"inert"),
                     session=sha(b"fixture"), source_sha256=plan["order_sha256"],
                     adapter_sha256=sha(b"fake"), provider_target_sha256=sha(b"target"),
                     remaining_free_seconds=2100, start_utc_ns=1, start_mono_ns=1,
                     cutoff_utc_ns=2100*bridge.NS+1, stop_by_utc_ns=1800*bridge.NS+1,
                     capture_scope="one_game_child", source_route="normal_read_only_open",
                     display=":77", window={"pid": 17, "top": "0x10", "child": "0x20",
                     "focus": "0x10", "class": "vainglory.exe", "top_size": [1282, 722],
                     "child_size": [1280, 720], "visible": True})
        pin = sha(encode(lease))
        fresh(root/"lease.json", encode(lease))
        self.provider = Mock()
        self.provider.authorized.return_value = True
        self.watch = Watchdog(root, plan, pin, self.provider, synthetic=True,
                              wall=lambda: self.now, mono=lambda: self.now)
        self.identity = {k: lease[k] for k in bridge.COMMON}
        self.identity.update(lease_sha256=pin, nonce=sha(b"unique"))
        self.closed = dict(session=lease["session"], pinned_target=True, state="stopped",
                           provider_confirmed=True, engine_closed=True)

    def claim(self):
        fresh(self.channel/"claimed.json", encode(self.identity | {"created_mono_ns": self.now}))

    def verify_second_read(self):
        self.assertIsNone(self.watch.step())
        token = document(self.channel/"stop-now")
        self.assertEqual(self.watch.token, token)
        self.assertFalse((self.channel/"stopped.json").exists())
        self.now += 1
        self.provider.observe.side_effect = None
        self.provider.observe.return_value = self.closed
        self.assertEqual(self.watch.step(), "stopped_confirmed")
        self.assertEqual(self.provider.observe.call_count, 2)
        row = document(self.channel/"stopped.json")
        self.assertEqual(row["observed_mono_ns"], self.now)
        self.assertEqual(bridge.wait_stopped(self.channel, token, self.watch.budget,
                                             wait=lambda _: self.fail("missing receipt")),
                         "stopped_confirmed")

    def test_request_arrives_inside_provider_read(self):
        self.claim()

        def raced(*, timeout):
            bridge.request_stop(self.channel, self.identity, self.now)
            return self.closed

        self.provider.observe.side_effect = raced
        self.verify_second_read()

    def test_unclaimed_stop_can_complete_without_a_fabricated_binding(self):
        fresh(self.channel/"watchdog-trip.json", encode({"stop_only": True}))
        self.provider.observe.return_value = self.closed
        self.assertEqual(self.watch.step(), "stopped_confirmed")
        self.assertFalse((self.channel/"stopped.json").exists())

    def test_claim_arrives_during_an_already_stopping_read(self):
        fresh(self.channel/"watchdog-trip.json", encode({"stop_only": True}))

        def raced(*, timeout):
            self.claim()
            return self.closed

        self.provider.observe.side_effect = raced
        self.verify_second_read()

    def test_wrong_token_never_yields_a_confirmation(self):
        self.claim()
        other = self.identity | {"nonce": sha(b"different")}
        bridge.request_stop(self.channel, other, self.now)
        self.provider.observe.return_value = self.closed
        self.assertIsNone(self.watch.step())
        self.assertIn("stop_receipt_error", self.watch.signals)
        self.assertFalse((self.channel/"stopped.json").exists())

    def test_second_read_must_itself_confirm_shutdown(self):
        self.claim()

        def raced(*, timeout):
            bridge.request_stop(self.channel, self.identity, self.now)
            return self.closed

        self.provider.observe.side_effect = raced
        self.assertIsNone(self.watch.step())
        self.provider.observe.side_effect = None
        self.provider.observe.return_value = dict(self.closed, provider_confirmed=False)
        self.assertIsNone(self.watch.step())
        self.assertFalse((self.channel/"stopped.json").exists())
