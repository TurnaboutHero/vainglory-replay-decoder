"""One pre-authorized original replay pass. A legacy observation host is diagnostic only."""
from __future__ import annotations

import argparse
import os
from pathlib import Path

from vg.tools import native_contract as contract
from vg.tools.native_frames import HASH, document, encode, fresh, need, payload, sha
from vg.tools.wine_practice_control import private_dir


def private_path(value):
    need(isinstance(value, str), "path_type")
    path = Path(value)
    need(path.is_absolute() and path.resolve(strict=True) == path and path.is_file(),
         "private_job_file_required")
    private_dir(path.parent)
    info = path.stat()
    need(os.name == "posix" and info.st_uid == os.getuid() and info.st_nlink == 1 and
         info.st_mode & 0o077 == 0, "private_job_file_required")
    return path


def pinned_file(spec):
    need(type(spec) is dict and set(spec) == {"path", "sha256"} and
         isinstance(spec["sha256"], str) and HASH.fullmatch(spec["sha256"]), "invalid_pin")
    return document(private_path(spec["path"]), spec["sha256"])


def require_readonly(replay):
    from vg.core.replay_input import numbered_sections
    private_path(str(replay))
    # Discover first. Do not let the decoder read linked or writable siblings.
    parts = numbered_sections(replay)
    need(1 <= len(parts) <= 1000 and all(
        idx == i and p.name == f"{replay.name[:-6]}.{i}.vgr"
        and not p.is_symlink() and p.is_file() and p.stat().st_nlink == 1
        and p.stat().st_mode & 0o777 == 0o400 and 0 < p.stat().st_size <= 32*1024**2
        for i, (idx, p) in enumerate(parts)), "use_private_read_only_copy")
    need(sum(p.stat().st_size for _, p in parts) <= 256*1024**2, "recording_limits")


def inspect_job(source, pin):
    """Return the exact plan and blockers without writing to the exchange or starting a process."""
    from vg.tools import native_capture as capture
    need(isinstance(pin, str) and HASH.fullmatch(pin) and source.is_absolute() and not source.is_symlink()
         and source.resolve(strict=True) == source, "private_job_path")
    private_path(str(source))
    job = document(source, pin)
    need(set(job) == {"schema", "first", "policy", "runtime", "host", "session"} and
         job["schema"] == contract.JOB_SCHEMA, "job_schema")
    replay = private_path(job["first"])
    require_readonly(replay)
    policy = job["policy"]
    plan = capture.build_plan(replay, policy["target"], "sequential-1x", "require")
    contract.match_policy(plan, policy)
    runtime, host = pinned_file(job["runtime"]), pinned_file(job["host"])
    blockers = (contract.measured_runtime(runtime) + contract.host_problems(host)
                + contract.capture_tools())
    from vg.tools.native_normal_binding import job_problems
    blockers += job_problems(plan, policy, host, job["session"] is not None)
    if job["session"] is None:
        blockers.append("no_approved_session")
    return job, replay, plan, blockers


def publish_request(path, *, replay, client, plan_path, channel, out, lease_sha, host_sha):
    """Owner-side join of existing authorizations. Neither grant nor start anything.

    These two pins must come from the trusted supervisor and host, separately
    from the mutable exchange. Return the digest for direct private handoff.
    """
    from vg.tools import native_bridge as bridge
    from vg.tools.native_capture import source_inventory
    from vg.tools.wine_practice_control import digest

    need(all(isinstance(k, str) and HASH.fullmatch(k) for k in (lease_sha, host_sha)),
         "explicit_pins_required")
    channel, out = bridge.exchange_paths(channel, out)
    need(path.is_absolute() and private_dir(path.parent) == path.parent and
         not path.is_relative_to(channel) and not path.is_relative_to(replay.parent)
         and not path.exists() and not path.is_symlink(), "private_job_path")
    lease = document(channel/"lease.json", lease_sha)
    plan = document(private_path(str(plan_path)), lease["plan_sha256"])
    bridge.check_lease(lease, plan, lease["client_sha256"], lease["plan_sha256"], synthetic=False)
    supervisor = contract.check_live(channel, lease, lease_sha, host_sha)
    need(not contract.measured_runtime(document(channel/"runtime.json", lease["runtime_sha256"]))
         and not contract.capture_tools(), "host_runtime_failed")
    need(client.is_absolute() and client.resolve(strict=True) == client and client.is_file()
         and digest(client) == lease["client_sha256"], "wrong_client")
    require_readonly(replay)
    need(source_inventory(replay) == (plan["sections"], plan["order_sha256"]), "wrong_source")
    session = dict(plan=str(plan_path), client=str(client), client_sha256=lease["client_sha256"],
                   channel=str(channel), lease_sha256=lease_sha, out=str(out))
    data = encode(dict(schema=contract.JOB_SCHEMA, first=str(replay), policy=lease["policy"],
                       host=dict(path=str(channel/"host-ready.json"), sha256=host_sha),
                       runtime=dict(path=str(channel/"runtime.json"), sha256=lease["runtime_sha256"]),
                       session=session))
    port = bridge.Exchange(channel, out, lease, lease_sha, bridge.Budget(lease))
    port.supervisor_pid = supervisor
    port.guard()
    need(contract.check_live(channel, lease, lease_sha, host_sha) == supervisor, "supervisor_changed")
    fresh(path, data)
    return sha(data)


def run(args):
    """The execution branch has no fixture flag, implicit installer or fallback open route."""
    from vg.tools import native_capture as capture
    job, replay, plan, blockers = inspect_job(args.request, args.sha256)
    summary = capture.plan_summary(plan)
    if blockers:
        return capture.masked(status="blocked", reason="host_unavailable",
                              blockers=blockers, plan=summary, actions=0, frames_retained=0,
                              source_order_checked=True, sent_open_request=False)
    session = job["session"]
    need(type(session) is dict and set(session) == {"plan", "client", "client_sha256", "channel",
         "lease_sha256", "out"}, "session_schema")
    channel = private_dir(Path(session["channel"]))
    need(str(channel) == session["channel"] and Path(session["out"]).is_absolute(),
         "canonical_job_directories")
    need(private_path(job["host"]["path"]) == channel/"host-ready.json" and
         private_path(job["runtime"]["path"]) == channel/"runtime.json", "foreign_host_reports")
    need(all(isinstance(session[k], str) and HASH.fullmatch(session[k])
             for k in ("lease_sha256", "client_sha256")), "explicit_pins_required")
    need(not args.request.is_relative_to(channel)
         and not args.request.is_relative_to(replay.parent), "interleaved_sources")
    lease = document(channel/"lease.json", session["lease_sha256"])
    need(lease["kind"] == "native" and lease.get("runtime_sha256") == job["runtime"]["sha256"]
         and encode(lease.get("policy")) == encode(job["policy"]), "wrong_native_lease")
    request = argparse.Namespace(
        replay=replay, plan=private_path(session["plan"]), plan_sha256=sha(encode(plan)),
        client=Path(session["client"]), client_sha256=session["client_sha256"], channel=channel,
        out=Path(session["out"]), lease_sha256=session["lease_sha256"], synthetic=False,
        validate_only=not args.allow_controlled_replay, allow_controlled_replay=args.allow_controlled_replay,
        host_sha256=job["host"]["sha256"], job_path=args.request, job_sha256=args.sha256)
    need(sha(payload(args.request)) == args.sha256, "job_changed")
    return capture.run(request)
