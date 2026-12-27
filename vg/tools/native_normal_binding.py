"""Single-recording contract for the normal UI host and the existing native_capture job.

This module is passive. File pins catch mixed releases, not malicious providers.
Trust and authorization come from outside the exchange. No operator, transport,
control widget or stop permission can be constructed from job JSON.
"""
from __future__ import annotations

import inspect
from pathlib import Path

from vg.tools.native_frames import Blocked, HASH, encode, need, payload, sha, uint

PROFILE = "vg.normal-ui-bound.v1"
STOCK = "659f9eed557a426db57554d2a768efe34ba9fe02ba1085d77db64390b0d92642"
# An independently reviewed private release pins ONE recording here. Neither
# a request nor a process setting may select a recording or enable the host.
# The release digest includes these bytes. Distribute the source unbound.
_RECORDING: tuple[str, int, int] | None = None


def recording_policy():
    """Return the fixed order token, section count and length with the only allowed schedule."""
    pin = _RECORDING
    need(type(pin) is tuple and len(pin) == 3 and valid_hash(pin[0]) and
         uint(pin[1], 1000) and pin[1] > 0 and uint(pin[2], 86400) and pin[2] > 45,
         "recording_not_bound")
    return dict(order_token=pin[0], sections=pin[1], nominal_seconds=pin[2],
                team_size=5, lead=42, target=45)

# Includes the CLI, the host, stop supervisor, input/receipt parsers and OCR.
PINS = {
    "native_bridge.py": "df7455d99c27410c246ad1fb7d45d6e2227e537f31f87bf7d9e20024ab124ae4",
    "native_capture.py": "4c233a3c0265aa63ed3d3f000a9cea0b22a3451a8ce9bcaf5588c330f65e9417",
    "native_capture_host.py": "e6a77acd4417e12aeedcf244f11a5304dec0fdc53bfe65e8c40c6bcbd6d6f1a3",
    "native_contract.py": "94c1d8d1c5a224dc1c77134a7f41cbd56fea42bf7623efbbae5e91e1a96c480e",
    "native_frames.py": "04e8072d41491414ca26411840d471c0a5ff27bd50c99f01314e016be3b78234",
    "native_job.py": "1ec91029b1fc54100c5a42690fa38085858980c500de8337bfdbe5c55ba4515b",
    "native_normal_ui.py": "e67f45d0579c48ef3827b04fa06b9ff4dc4d3c7ac5d931093719892e5695deec",
    "native_replay_pixels.py": "631932fa88cdbf4329d2119dc73e914c3dd841723d2bd50c0736f3255512e084",
    "native_watchdog.py": "943b1f00aaad0f3571a2658439fb9ecf85957590dbfe0254925efc4865d7918c",
    "screen_audit.py": "2335023f47b7d6c24fefd37f1f79b5c4e474f996aaab5b94167223b67e961eac",
    "screen_trace_check.py": "c9ed9095ecdc5ecc2e9bbcfca2bfb08c3d900a6dd9b2860a7a07d9cbfa83abb2",
    "wine_practice_control.py": "13b24054e4651e2cfc45d59017a4befe13e4a62b62730db49d50d6e41984c7a3",
}


def adapter_digest():
    """Both ends verify the release before agreeing on its external approval pin."""
    root = Path(__file__).parent
    try:
        for name, pin in PINS.items():
            need(sha(payload(root/name)) == pin, "normal_ui_release_conflict")
        this_file = sha(payload(Path(__file__)))
    except (OSError, Blocked) as error:
        raise Blocked("normal_ui_release_conflict") from error
    return sha(encode(PINS | {"native_normal_binding.py": this_file}))


def required_method(obj, name, nargs, reason, **kwargs):
    """Check the exact call form without invoking a control or contacting a service."""
    fn = getattr(obj, name, None)
    need(callable(fn) and not inspect.iscoroutinefunction(fn), reason)
    try:
        inspect.signature(fn).bind(*([None]*nargs), timeout=0.25, **kwargs)
    except (TypeError, ValueError) as error:
        raise Blocked(reason) from error


def require_provider(control):
    fn = getattr(control, "authorized", None)
    need(callable(fn) and not inspect.iscoroutinefunction(fn), "watchdog_authority")
    for name, size in (("observe", 0), ("request_stop", 0), ("alert", 1)):
        required_method(control, name, size, "independent_stop_unproven")


def require_operator(owner, cutoff):
    need(owner is not None and owner is not cutoff, "independent_ui_operator_missing")
    required_method(cutoff, "verified", 4, "independent_stop_unproven", supervisor_pid=None)
    for name, size, reason in (
        ("approve", 4, "owner_scope_unproven"),
        ("observe", 0, "selection_reader_missing"),
        ("visible_control", 2, "normal_control_missing"),
        ("roster_matches", 2, "roster_reader_missing"),
        ("close_bound_session", 1, "local_close_missing"),
    ):
        required_method(owner, name, size, reason)


def valid_hash(value):
    return isinstance(value, str) and HASH.fullmatch(value) is not None


def require_lease(lease, lease_sha):
    # The owner and the host must sign off on the same exact canonical bytes.
    need(sha(encode(lease)) == lease_sha, "noncanonical_ui_lease")
    expected = recording_policy()
    need(lease["client_sha256"] == STOCK and encode(lease.get("policy")) == encode(expected),
         "unsupported_plan_or_build")
    need(lease["adapter_sha256"] == adapter_digest(), "normal_ui_release_conflict")
    need(valid_hash(lease.get("normal_panel_sha256")), "wine_panel_unverified")


def require_ready(row, lease, lease_sha):
    """A preselection receipt is necessary. The later open receipt remains mandatory."""
    require_lease(lease, lease_sha)
    proof = row.get("normal_ui")
    need(type(proof) is dict and set(proof) == {
         "profile", "panel_sha256", "cutoff_checked_ns", "picker_observed_ns"
    } and proof["profile"] == PROFILE, "normal_ui_receipt_missing")
    need(proof["panel_sha256"] == lease["normal_panel_sha256"], "wine_panel_unverified")
    stop, chosen = proof["cutoff_checked_ns"], proof["picker_observed_ns"]
    need(uint(stop) and lease["start_mono_ns"] <= stop, "independent_stop_unproven")
    need(uint(chosen) and uint(row.get("ready_ns")) and stop <= chosen <= row["ready_ns"]
         and row["ready_ns"] - chosen < 1_000_000_000, "normal_selection_unproven")


def job_problems(plan, policy, host, has_session):
    """Negative diagnosis only. Passing this list never grants live permission."""
    from vg.tools import native_contract as contract
    issues = []
    try:
        code = adapter_digest()
        if has_session and host.get("adapter_sha256") != code:
            issues.append("normal_ui_release_conflict")
    except Blocked as error:
        issues.append(error.code)
    try:
        expected = recording_policy()
        if (encode(policy) != encode(expected)
                or contract.order_token(plan) != expected["order_token"]):
            issues.append("unsupported_plan_or_build")
    except Blocked as error:
        issues.append(error.code)
    if not has_session or type(host.get("normal_ui")) is not dict:
        issues.extend(("independent_stop_unproven", "normal_selection_unproven",
                       "wine_ui_unproven"))
    elif host["normal_ui"].get("profile") != PROFILE:
        issues.append("normal_ui_receipt_missing")
    return issues
