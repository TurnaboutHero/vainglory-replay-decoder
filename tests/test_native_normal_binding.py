"""Normal-host admission and UI evidence using inert data and no live processes."""
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from vg.tools import native_contract as rules
from vg.tools import native_normal_binding as binding
from vg.tools.native_frames import Blocked, encode, sha

try:
    import PIL
except ImportError:
    PIL = None


def example():
    plan = dict(order_sha256=sha(b"synthetic section list"), sections=3, team_size=5,
                lead=42, target=45, nominal_seconds=80, route="sequential-1x", seek_to=None,
                finish="require", request_result=True, projected_stable=40)
    policy = dict(order_token=rules.order_token(plan), sections=3, team_size=5,
                  lead=42, target=45, nominal_seconds=80)
    return plan, policy


class RecordingBindingTests(unittest.TestCase):
    def test_job_fields_cannot_select_the_private_profile(self):
        plan, policy = example()
        host = dict(adapter_sha256=binding.adapter_digest(),
                    normal_ui={"profile": binding.PROFILE})
        self.assertIsNone(binding._RECORDING)
        self.assertEqual(binding.job_problems(plan, policy, host, True), ["recording_not_bound"])
        with self.assertRaisesRegex(Blocked, "recording_not_bound"):
            binding.require_lease(host, sha(encode(host)))

    def test_missing_or_malformed_pins_are_never_wildcards(self):
        token = sha(b"synthetic")
        for pin in (None, (), ("", 2, 80), ("*", 2, 80), [token, 2, 80],
                    (token, True, 80), (token, 0, 80), (token, 1001, 80),
                    (token, 2, True), (token, 2, 45), (token, 2, 80, 9)):
            with self.subTest(pin=pin), patch.object(binding, "_RECORDING", pin):
                with self.assertRaisesRegex(Blocked, "recording_not_bound"):
                    binding.recording_policy()

    def test_unapproved_order_or_schedule_is_separate_from_the_host(self):
        plan, policy = example()
        pin = (policy["order_token"], 3, 80)
        host = dict(adapter_sha256=binding.adapter_digest(),
                    normal_ui={"profile": binding.PROFILE})
        with patch.object(binding, "_RECORDING", pin):
            self.assertEqual(binding.recording_policy(), policy)
            self.assertEqual(binding.job_problems(plan, policy, host, True), [])
            for change in (dict(sections=4), dict(nominal_seconds=81), dict(team_size=3),
                           dict(target=46), dict(lead=41), dict(order_token=sha(b"other"))):
                self.assertIn("unsupported_plan_or_build",
                              binding.job_problems(plan, policy | change, host, True))
            altered = plan | {"order_sha256": sha(b"reordered")}
            self.assertIn("unsupported_plan_or_build",
                          binding.job_problems(altered, policy, host, True))
            self.assertEqual(set(binding.job_problems(plan, policy, {}, False)), {
                "independent_stop_unproven", "normal_selection_unproven", "wine_ui_unproven"})

    def test_mixed_host_or_parser_release_is_rejected(self):
        self.assertEqual(len(binding.PINS), 12)
        for name in binding.PINS:
            with self.subTest(name=name), patch.dict(binding.PINS, {name: sha(b"wrong bytes")}):
                with self.assertRaisesRegex(Blocked, "normal_ui_release_conflict"):
                    binding.adapter_digest()

    def test_picker_cutoff_and_panel_must_share_one_release(self):
        _, policy = example()
        lease = dict(policy=policy, client_sha256=binding.STOCK, start_mono_ns=10,
                     adapter_sha256=binding.adapter_digest(), normal_panel_sha256=sha(b"panel"))
        approval = sha(encode(lease))
        proof = dict(profile=binding.PROFILE, panel_sha256=lease["normal_panel_sha256"],
                     cutoff_checked_ns=10, picker_observed_ns=11)
        row = dict(normal_ui=proof, ready_ns=12)
        with patch.object(binding, "_RECORDING", (policy["order_token"], 3, 80)):
            binding.require_ready(row, lease, approval)
            for change, reason in (
                ({"profile": "old"}, "normal_ui_receipt_missing"),
                ({"first": "not allowed"}, "normal_ui_receipt_missing"),
                ({"panel_sha256": sha(b"other")}, "wine_panel_unverified"),
                ({"cutoff_checked_ns": 9}, "independent_stop_unproven"),
                ({"picker_observed_ns": 9}, "normal_selection_unproven"),
                ({"picker_observed_ns": 13}, "normal_selection_unproven"),
            ):
                with self.subTest(change=change), self.assertRaisesRegex(Blocked, reason):
                    binding.require_ready(dict(row, normal_ui=proof | change), lease, approval)
            with self.assertRaisesRegex(Blocked, "normal_selection_unproven"):
                binding.require_ready(dict(row, ready_ns=11 + rules.NS), lease, approval)
            with self.assertRaisesRegex(Blocked, "noncanonical_ui_lease"):
                binding.require_ready(row, lease, sha(b"not the approved lease"))
            for key, reason in (("adapter_sha256", "normal_ui_release_conflict"),
                                ("client_sha256", "unsupported_plan_or_build")):
                wrong = lease | {key: sha(b"other")}
                with self.assertRaisesRegex(Blocked, reason):
                    binding.require_ready(row, wrong, sha(encode(wrong)))

    def test_provider_without_stop_and_alert_is_refused_without_calls(self):
        accepted = Mock(return_value=True)
        owner = SimpleNamespace(authorized=accepted, observe=Mock())
        with self.assertRaisesRegex(Blocked, "independent_stop_unproven"):
            binding.require_provider(owner)
        accepted.assert_not_called()
        owner.observe.assert_not_called()
        with self.assertRaisesRegex(Blocked, "independent_ui_operator_missing"):
            binding.require_operator(owner, owner)


    def test_unbound_release_stops_before_watchdog_authorization(self):
        from tempfile import TemporaryDirectory
        from vg.tools.native_frames import fresh
        from vg.tools.native_watchdog import Watchdog
        from vg.tools.native_bridge import REQUIRED, NS
        plan, policy = example()
        capability = ("normal_offline_boot_verified", "normal_open_verified",
                      "host_control_verified", "dedicated_display_verified",
                      "local_tools_verified", "provider_stop_verified")
        lease = dict.fromkeys(REQUIRED + capability, True)
        lease.update(schema="vg.local-replay-lease.v1", kind="native", provider="dot-linux",
                     plan_sha256=sha(encode(plan)), client_sha256=binding.STOCK, policy=policy,
                     session=sha(b"inert"), source_sha256=plan["order_sha256"],
                     adapter_sha256=binding.adapter_digest(), provider_target_sha256=sha(b"fixture"),
                     runtime_sha256=sha(b"simulation"), normal_panel_sha256=sha(b"layout"),
                     remaining_free_seconds=2100, start_utc_ns=1, start_mono_ns=1,
                     cutoff_utc_ns=2100*NS+1, stop_by_utc_ns=1800*NS+1, display=":77",
                     capture_scope="one_game_child", source_route="normal_read_only_open",
                     window={"pid": 25, "top": "0x10", "child": "0x20", "focus": "0x10",
                             "class": "vainglory.exe", "visible": True, "top_size": [1282,722],
                             "child_size": [1280,720]})
        provider = Mock()
        with TemporaryDirectory() as tmp:
            channel = Path(tmp).resolve()
            fresh(channel/"lease.json", encode(lease))
            with self.assertRaisesRegex(Blocked, "recording_not_bound"):
                Watchdog(channel, plan, sha(encode(lease)), provider)
            self.assertEqual(provider.mock_calls, [])
            self.assertEqual([path.name for path in channel.iterdir()], ["lease.json"])


@unittest.skipIf(PIL is None, "optional Pillow not installed")
class NormalObservationTests(unittest.TestCase):
    def test_missing_binding_precedes_reading_a_selection(self):
        from vg.tools import native_normal_ui as ui
        with patch.object(ui, "source_inventory") as inventory:
            with self.assertRaisesRegex(Blocked, "recording_not_bound"):
                ui.bound_recording(Path("unused.0.vgr"))
            inventory.assert_not_called()

    def test_failed_cutoff_precedes_observation(self):
        from vg.tools import native_normal_ui as ui
        owner = Mock()
        cutoff = Mock()
        cutoff.verified.return_value = False
        engine = ui.NormalUI(owner, cutoff)
        engine.lease = dict(session="fixture", provider_target_sha256=sha(b"inert"), cutoff_utc_ns=20)
        engine.allowed = True
        engine.lease_sha = sha(encode(engine.lease))
        with self.assertRaisesRegex(Blocked, "independent_stop_unproven"):
            engine.preselected(Path("fixture.0.vgr"), 41, lambda: 1)
        owner.observe.assert_not_called()
        owner.visible_control.assert_not_called()

    def test_postgame_unverified_roster_and_unequal_clocks_are_withheld(self):
        from vg.tools.native_replay_pixels import host_fields
        args = dict(verified_source=True, last_visible_speed=1, roster_verified=False)
        for view, reason in (({"stage": "postgame_with_replay"}, "unconfirmed_ui"),
                             ({"stage": "mid_scoreboard"}, "unverified_panel_roster"),
                             ({"stage": "final_screen"}, "unverified_panel_roster")):
            with self.assertRaisesRegex(Blocked, reason):
                host_fields(view, **args)
        row = dict(stage="replay_hud", speed=1, in_play_controls=True, hud_second=42,
                   playhead_second=41, scrubber_total=80, result_second=None,
                   terminal_cue=None, observed_record_us=None, record_basis="not_exposed")
        with self.assertRaisesRegex(Blocked, "clock_unconfirmed"):
            host_fields(row, **args)
        result = host_fields(dict(row, playhead_second=42), **args)
        self.assertIsNone(result["observed_record_us"])
        self.assertEqual(result["record_basis"], "not_exposed")
