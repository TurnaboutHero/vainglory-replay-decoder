"""Private local controller for the demonstrated Wine/Xvfb solo-practice path.

This is an operator-reviewed state gate, NOT an unattended UI classifier.
No network/auth/launch/upload code. A separate isolated runner consumes the
bounded action queue. Screens and generated replays never belong in a repo.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import shutil
import sys
import time

# Each transition is authorized only after a fresh, independently reviewed
# screenshot. Coordinates apply solely to the verified 1280x720 UI layout.
STAGES = {
    "home": ("play_visible", "click", (1120, 650), "play_menu"),
    "play_menu": ("practice_only", "click", (1009, 306), "practice_hero"),
    "practice_hero": ("one_guest_exit_practice", "click", (641, 684), "skin"),
    "skin": ("default_skin", "click", (642, 69), "talent"),
    "talent": ("none", "click", (625, 369), "talent_confirm"),
    "talent_confirm": ("select", "click", (1193, 486), "build"),
    "build": ("select", "click", (1193, 486), "live_hud"),
    "live_hud": ("solo_arena", "click", (1198, 692), "live_scoreboard"),
    "live_scoreboard": ("single_guest_surrender", "click", (79, 416), "live_terminal"),
    "live_terminal": ("terminal_surrender_saved", "click", (80, 418), "replay_hud"),
    "replay_hud": ("native_replay", "click", (640, 699), "replay_controls"),
    "replay_controls": ("pause_visible", "click", (640, 690), "replay_paused"),
    "replay_paused": ("plus_visible", "click", (122, 690), "replay_faster"),
    "replay_faster": ("plus_visible", "click", (122, 690), "replay_terminal"),
    "replay_terminal": ("terminal_surrender", "stop", (), "finished"),
}
EXPECTED_EXTENT = (1280, 720)
SHA = re.compile(r"[0-9a-f]{64}")
SAMPLE = re.compile(r"sample-([0-9]{3,})\.xwd")
VGR = re.compile(r"(.+)\.([0-9]+)\.vgr")


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def private_dir(path: Path) -> Path:
    """Fail closed on repository paths, symlinks or non-private POSIX dirs."""
    path = Path(path).absolute()
    if any(p.is_symlink() for p in (path, *path.parents)):
        raise ValueError("symlinked path")
    path = path.resolve(strict=True)
    if not path.is_dir() or any((p / ".git").exists() for p in (path, *path.parents)):
        raise ValueError("evidence must remain outside any Git checkout")
    if os.name == "posix" and path.stat().st_mode & 0o077:
        raise ValueError("evidence directory must be mode 0700")
    return path


def _regular(path: Path) -> Path:
    if not path.is_file() or path.is_symlink():
        raise ValueError("expected regular private file")
    return path


def read_sample(directory: Path, sample: str, sha: str) -> int:
    match = SAMPLE.fullmatch(sample)
    if not match or not SHA.fullmatch(sha):
        raise ValueError("expected explicit sample basename and SHA256")
    candidates = [int(m.group(1)) for p in directory.iterdir()
                  if (m := SAMPLE.fullmatch(p.name)) and p.is_file() and not p.is_symlink()]
    seq = int(match.group(1))
    if not candidates or seq != max(candidates):
        raise ValueError("review the latest capture, not a stale screenshot")
    path = _regular(directory / sample)
    with path.open("rb") as stream:
        header = stream.read(100)
    if len(header) != 100:
        raise ValueError("truncated XWD")
    fields = struct.unpack(">25I", header)
    if fields[1] != 7 or (fields[4], fields[5]) != EXPECTED_EXTENT:
        raise ValueError("unexpected XWD format or dimensions")
    required = fields[0] + fields[19] * 12 + fields[12] * fields[5]
    if fields[0] < 100 or fields[12] < 1280 or path.stat().st_size != required:
        raise ValueError("incomplete XWD")
    if digest(path) != sha:
        raise ValueError("reviewed screenshot bytes changed")
    return seq


def verify_snapshot(directory: Path) -> dict:
    """Validate an explicitly retained own-practice VGR family before REPLAY.

    A separate private snapshot, not mounted into the running game, is required.
    This proves file integrity/continuity only, not gameplay identity or EOF.
    """
    directory = private_dir(directory)
    manifest = _regular(directory / "SHA256SUMS")
    lines = manifest.read_text(encoding="utf-8").splitlines()
    records = []
    seen = set()
    for line in lines:
        sha, sep, name = line.partition("  ")
        match = VGR.fullmatch(name)
        if (not sep or not SHA.fullmatch(sha) or not match or
                Path(name).name != name or "/" in name or "\\" in name or name in seen):
            raise ValueError("invalid snapshot manifest")
        seen.add(name)
        path = _regular(directory / name)
        if path.stat().st_size <= 0 or digest(path) != sha:
            raise ValueError("empty or mismatched VGR")
        records.append((match.group(1), int(match.group(2)), path.stat().st_size))
    if not records or len({r[0] for r in records}) != 1 or sorted(r[1] for r in records) != list(range(len(records))):
        raise ValueError("one contiguous VGR family starting at zero required")
    if any(p.name not in seen | {"SHA256SUMS"} for p in directory.iterdir()):
        raise ValueError("unexpected snapshot contents")
    return {"manifest_sha256": digest(manifest), "sections": len(records),
            "bytes": sum(r[2] for r in records)}


def snapshot_own_replay(prefix: Path, first: Path, output: Path) -> dict:
    """Copy exactly one explicitly selected own-practice family, no overwrite.

    This is not collection from a personal game directory. Caller must verify
    first is under the isolated disposable prefix that had zero VGR at launch.
    The destination stays outside the prefix and any checkout.
    """
    prefix = private_dir(prefix)
    first = Path(first).absolute()
    if any(p.is_symlink() for p in (first, *first.parents)):
        raise ValueError("symlinked source")
    first = _regular(first.resolve(strict=True))
    match = VGR.fullmatch(first.name)
    if prefix not in first.parents or not match or match.group(2) != "0":
        raise ValueError("select section zero within disposable prefix")
    all_vgr = sorted(p for p in prefix.rglob("*.vgr") if p.is_file())
    if any(p.is_symlink() or p.parent != first.parent or
           not (m := VGR.fullmatch(p.name)) or m.group(1) != match.group(1)
           for p in all_vgr):
        raise ValueError("unexpected companion files in disposable prefix")
    if not all_vgr or sorted(int(VGR.fullmatch(p.name).group(2)) for p in all_vgr) != list(range(len(all_vgr))):
        raise ValueError("one contiguous family required")
    output = Path(output).absolute()
    parent = private_dir(output.parent)
    if (output.exists() or output.is_symlink() or prefix == parent or prefix in parent.parents
            or output == prefix or output in prefix.parents):
        raise ValueError("new separate snapshot directory required")
    before = {p: (p.stat().st_size, digest(p)) for p in all_vgr}
    if any(size <= 0 for size, _ in before.values()):
        raise ValueError("empty VGR section")
    output.mkdir(mode=0o700)
    lines = []
    for p in all_vgr:
        dest = output / p.name
        with p.open("rb") as src, dest.open("xb") as dst:
            shutil.copyfileobj(src, dst)
        if (dest.stat().st_size, digest(dest)) != before[p]:
            raise ValueError("copy differs; incomplete snapshot must not be used")
        lines.append(f"{before[p][1]}  {p.name}\n")
    if sorted(p for p in prefix.rglob("*.vgr") if p.is_file()) != all_vgr or any(
        (p.stat().st_size, digest(p)) != before[p] for p in all_vgr
    ):
        raise ValueError("recording grew during copy; snapshot uncommitted")
    manifest = output / "SHA256SUMS"
    with manifest.open("x", encoding="utf-8", newline="\n") as stream:
        stream.writelines(lines)
    return verify_snapshot(output)

def _history(directory: Path) -> list[dict]:
    journal = directory / "controller.jsonl"
    return [json.loads(line) for line in _regular(journal).read_text().splitlines()] if journal.exists() else []


def _acked(directory: Path, action_id: int) -> bool:
    actions = directory / "actions.tsv"
    return actions.exists() and any(line.split()[0] == str(action_id)
                                    for line in _regular(actions).read_text().splitlines() if line.strip())


def authorize(directory: Path, stage: str, cue: str, sample: str, sha: str, *,
              window_id: str | None = None, snapshot: Path | None = None,
              confirm_manual_review: bool = False) -> dict:
    directory = private_dir(directory)
    status = _regular(directory / "status").read_text(encoding="utf-8").splitlines()
    if status != ["XTEST_MOUSE_KEY_PASS", "STARTED"] or (directory / "stop-now").exists():
        raise ValueError("runner not in verified active state")
    if not confirm_manual_review:
        raise ValueError("explicit independent screenshot review required")
    if stage not in STAGES:
        raise ValueError("unsupported stage; stop if unexpected UI")
    lock = directory / "controller.lock"
    fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        history = _history(directory)
        expected = history[-1]["next_stage"] if history else "home_focus"
        # Focus must be resolved from fresh tree evidence before clicking PLAY.
        if stage == "home" and window_id is not None:
            if expected != "home_focus" or cue != "focus":
                raise ValueError("focus may only initialize the reviewed home stage")
            if not re.fullmatch(r"0x[0-9a-fA-F]+", window_id):
                raise ValueError("explicit X11 window ID required")
            command, args, next_stage = "focus", (window_id,), "home"
        else:
            if expected != stage:
                raise ValueError(f"expected stage {expected}; no skipped actions")
            expected_cue, command, args, next_stage = STAGES[stage]
            if cue != expected_cue:
                raise ValueError("positive stage cue required")
        if history and not _acked(directory, history[-1]["action_id"]):
            raise ValueError("previous action is not acknowledged")
        seq = read_sample(directory, sample, sha)
        if not 0 <= time.time() - (directory / sample).stat().st_mtime <= 60:
            raise ValueError("capture is too old or future-dated")
        if history and seq <= history[-1]["sample_seq"]:
            raise ValueError("action requires a new capture")
        receipt = {"action_id": len(history)+1, "stage": stage, "cue": cue, "sample_seq": seq,
                   "source_sha256": sha, "command": command, "next_stage": next_stage,
                   "review": "manual_attestation_not_automatic_classification"}
        if stage == "live_terminal":
            if snapshot is None:
                raise ValueError("save generated replay before native replay action")
            snap = private_dir(snapshot)
            if snap == directory or directory in snap.parents or snap in directory.parents:
                raise ValueError("snapshot must be separate from game output mount")
            receipt["snapshot"] = verify_snapshot(snap)
        if command == "focus":
            tree = _regular(directory / f"tree-{seq:03d}.txt").read_text(encoding="utf-8")
            pattern = rf"^\s*{re.escape(window_id)} \(has no name\): \(\"vainglory\.exe\" \"vainglory\.exe\"\)\s+1282x722"
            if not re.search(pattern, tree, flags=re.MULTILINE | re.IGNORECASE):
                raise ValueError("window ID is not the observed full-size game top-level window")
        with (directory / "controller.jsonl").open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(receipt, sort_keys=True) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        if command == "stop":
            (directory / "stop-now").touch(exist_ok=False)
        else:
            temp = directory / "action.tmp"
            with temp.open("x", encoding="ascii", newline="\n") as stream:
                stream.write(" ".join(map(str, (receipt["action_id"], command, *args))) + "\n")
            os.replace(temp, directory / "action")
        return receipt
    finally:
        os.close(fd)
        lock.unlink()


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "snapshot-own-practice":
        parser = argparse.ArgumentParser(description="Copy only the newly generated own-practice VGR family")
        parser.add_argument("prefix", type=Path)
        parser.add_argument("section_zero", type=Path)
        parser.add_argument("new_output", type=Path)
        parser.add_argument("--confirm-own-generated-only", action="store_true", required=True)
        args = parser.parse_args(argv[1:])
        print(json.dumps(snapshot_own_replay(args.prefix,args.section_zero,args.new_output)))
        return
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("stage", choices=STAGES)
    parser.add_argument("cue")
    parser.add_argument("sample")
    parser.add_argument("sha256")
    parser.add_argument("--window-id")
    parser.add_argument("--snapshot", type=Path)
    parser.add_argument("--confirm-manual-review", action="store_true")
    args = parser.parse_args(argv)
    print(json.dumps(authorize(args.directory, args.stage, args.cue, args.sample,
                               args.sha256, window_id=args.window_id, snapshot=args.snapshot,
                               confirm_manual_review=args.confirm_manual_review)))


if __name__ == "__main__":
    main()