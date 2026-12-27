import os
from pathlib import Path
import re
import struct
import tempfile
import time
import unittest

from vg.tools import wine_practice_control as c


def private(path):
    path.mkdir(mode=0o700)
    if os.name == "posix":
        path.chmod(0o700)
    return path


def capture(directory, seq, extent=(1280, 720)):
    if not (directory / "status").exists():
        (directory / "status").write_text("XTEST_MOUSE_KEY_PASS\nSTARTED\n")
    fields = [0]*25
    fields[0], fields[1], fields[4], fields[5] = 100, 7, *extent
    fields[12] = 1280
    p = directory / f"sample-{seq:03d}.xwd"
    p.write_bytes(struct.pack(">25I", *fields) + b"\0" * (1280*extent[1]))
    return p.name, c.digest(p)


def focus(directory, seq=1):
    sample, sha = capture(directory, seq)
    (directory / f"tree-{seq:03d}.txt").write_text(
        '    0xa00001 (has no name): ("vainglory.exe" "vainglory.exe")  1282x722+-1+-1\n')
    return c.authorize(directory, "home", "focus", sample, sha,
                       window_id="0xa00001", confirm_manual_review=True)


def ack(directory, action):
    with (directory / "actions.tsv").open("a") as stream:
        stream.write(f"{action} accepted\n")


def step(directory, stage, cue, seq, **kwargs):
    sample, sha = capture(directory, seq)
    return c.authorize(directory, stage, cue, sample, sha,
                       confirm_manual_review=True, **kwargs)


def snapshot(directory, numbers=(0, 1)):
    lines = []
    for n in numbers:
        p = directory / f"own-test.{n}.vgr"
        p.write_bytes(b"fixture" + bytes([n]))
        lines.append(f"{c.digest(p)}  {p.name}")
    (directory / "SHA256SUMS").write_text("\n".join(lines)+"\n")
    return directory


class PracticeControlTests(unittest.TestCase):
    """Use synthetic files only. Never start Wine, the runner or a game."""

    def setUp(self):
        # Resolve aliases in the system temp path, not the path under test.
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()

    def test_full_reviewed_flow(self):
        d = private(self.tmp / "run")
        snap = snapshot(private(self.tmp / "snapshot"))
        result = focus(d)
        self.assertEqual(result["next_stage"], "home")
        self.assertEqual((d / "action").read_text(), "1 focus 0xa00001\n")
        for i, stage in enumerate(c.STAGES, 2):
            ack(d, i - 1)
            cue, cmd, args, next_stage = c.STAGES[stage]
            kwargs = {"snapshot": snap} if stage == "live_terminal" else {}
            result = step(d, stage, cue, i, **kwargs)
            self.assertEqual(result["next_stage"], next_stage)
            if cmd == "click":
                self.assertEqual((d / "action").read_text(), f"{i} click {args[0]} {args[1]}\n")
        self.assertTrue((d / "stop-now").exists())
        self.assertEqual(result["next_stage"], "finished")

    def test_missing_manual_review(self):
        d = private(self.tmp / "run")
        sample, sha = capture(d, 1)
        with self.assertRaisesRegex(ValueError, "review"):
            c.authorize(d, "home", "focus", sample, sha, window_id="0x1")
        self.assertFalse((d / "action").exists())

    def test_skip_and_unsafe_mode_rejected(self):
        d = private(self.tmp / "run")
        with self.assertRaisesRegex(ValueError, "expected stage"):
            step(d, "play_menu", "practice_only", 1)
        with self.assertRaisesRegex(ValueError, "unsupported stage"):
            c.authorize(d, "matchmaking", "try", *capture(d, 2), confirm_manual_review=True)
        self.assertFalse((d / "action").exists())

    def test_focus_requires_actual_tree(self):
        d = private(self.tmp / "run")
        sample, sha = capture(d, 1)
        (d / "tree-001.txt").write_text('0xa00001 "Other window": () 1282x722')
        with self.assertRaisesRegex(ValueError, "observed full-size"):
            c.authorize(d, "home", "focus", sample, sha, window_id="0xa00001",
                        confirm_manual_review=True)

    def test_stale_unacked_changed_sample(self):
        d = private(self.tmp / "run")
        focus(d)
        with self.assertRaisesRegex(ValueError, "acknowledged"):
            step(d, "home", "play_visible", 2)
        ack(d, 1)
        with self.assertRaisesRegex(ValueError, "stale"):
            c.authorize(d, "home", "play_visible", "sample-001.xwd",
                        c.digest(d / "sample-001.xwd"), confirm_manual_review=True)
        with self.assertRaisesRegex(ValueError, "changed"):
            c.authorize(d, "home", "play_visible", "sample-002.xwd", "0" * 64,
                        confirm_manual_review=True)

    def test_wrong_cue_and_size(self):
        d = private(self.tmp / "run")
        focus(d)
        ack(d, 1)
        step(d, "home", "play_visible", 2)
        ack(d, 2)
        with self.assertRaisesRegex(ValueError, "cue"):
            step(d, "play_menu", "ranked", 3)
        sample, sha = capture(d, 4, (640, 480))
        with self.assertRaisesRegex(ValueError, "dimensions"):
            c.authorize(d, "play_menu", "practice_only", sample, sha, confirm_manual_review=True)

    def test_snapshot_missing_zero(self):
        with self.assertRaisesRegex(ValueError, "contiguous"):
            c.verify_snapshot(snapshot(private(self.tmp / "snap"), (1, 2)))

    def test_snapshot_gap(self):
        with self.assertRaisesRegex(ValueError, "contiguous"):
            c.verify_snapshot(snapshot(private(self.tmp / "snap"), (0, 2)))

    def test_snapshot_duplicate(self):
        with self.assertRaisesRegex(ValueError, "invalid snapshot manifest"):
            c.verify_snapshot(snapshot(private(self.tmp / "snap"), (0, 0)))

    def test_snapshot_hash_and_no_extra(self):
        d = snapshot(private(self.tmp / "snap"))
        self.assertEqual(c.verify_snapshot(d)["sections"], 2)
        (d / "extra.txt").write_text("extra")
        with self.assertRaisesRegex(ValueError, "unexpected"):
            c.verify_snapshot(d)
        (d / "extra.txt").unlink()
        (d / "own-test.1.vgr").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "mismatched"):
            c.verify_snapshot(d)

    def test_repository_and_symlink_refused(self):
        d = private(self.tmp / "checkout")
        (d / ".git").mkdir()
        with self.assertRaisesRegex(ValueError, "outside"):
            c.private_dir(private(d / "run"))
        target = private(self.tmp / "target")
        link = self.tmp / "link"
        try:
            link.symlink_to(target, target_is_directory=True)
        except OSError:
            self.skipTest("symlink creation unavailable")
        with self.assertRaisesRegex(ValueError, "symlink"):
            c.private_dir(link)

    def test_partial_xwd_and_wrong_hash(self):
        d = private(self.tmp / "run")
        sample, sha = capture(d, 1)
        p = d / sample
        p.write_bytes(p.read_bytes()[:109])
        with self.assertRaisesRegex(ValueError, "incomplete"):
            c.read_sample(d, sample, c.digest(p))

    def test_runner_fixed_click_allowlist_matches_controller(self):
        script = (Path(__file__).parents[1] / "vg/tools/wine_practice_runner.sh").read_text()
        shell = {(int(i), int(x), int(y))
                 for i, x, y in re.findall(r'"(\d+) click (\d+) (\d+)"', script)}
        expected = {(i, *args) for i, (_, cmd, args, _) in enumerate(c.STAGES.values(), 2)
                    if cmd == "click"}
        self.assertEqual(shell, expected)

    def test_terminal_requires_snapshot(self):
        d = private(self.tmp / "run")
        focus(d)
        for i, stage in enumerate(c.STAGES, 2):
            ack(d, i - 1)
            cue, *_ = c.STAGES[stage]
            if stage == "live_terminal":
                with self.assertRaisesRegex(ValueError, "save generated replay"):
                    step(d, stage, cue, i)
                self.assertIn("click 79 416", (d / "action").read_text())
                return
            step(d, stage, cue, i)
        self.fail("Missing terminal stage")

    def test_manifest_path_traversal_refused(self):
        d = private(self.tmp / "snap")
        (d / "SHA256SUMS").write_text("0" * 64 + "  ../external.0.vgr\n")
        with self.assertRaisesRegex(ValueError, "invalid"):
            c.verify_snapshot(d)

    def test_runner_stopped_or_expired_capture_refused(self):
        d = private(self.tmp / "run")
        sample, sha = capture(d, 1)
        (d / "status").write_text("XTEST_MOUSE_KEY_PASS\nSTARTED\nSTOPPED\n")
        with self.assertRaisesRegex(ValueError, "active state"):
            c.authorize(d, "home", "focus", sample, sha, window_id="0x1",
                        confirm_manual_review=True)
        (d / "status").write_text("XTEST_MOUSE_KEY_PASS\nSTARTED\n")
        os.utime(d / sample, (time.time() - 61, time.time() - 61))
        with self.assertRaisesRegex(ValueError, "too old"):
            c.authorize(d, "home", "focus", sample, sha, window_id="0x1",
                        confirm_manual_review=True)

    def test_snapshot_generated_family_copy_integrity(self):
        prefix = private(self.tmp / "prefix")
        temp = private(prefix / "temp")
        for i in range(2):
            (temp / f"own.{i}.vgr").write_bytes(bytes([i]) * 32)
        target = private(self.tmp / "evidence") / "snapshot"
        result = c.snapshot_own_replay(prefix, temp / "own.0.vgr", target)
        self.assertEqual(result["sections"], 2)
        self.assertEqual(result["bytes"], 64)
        self.assertEqual((target / "own.1.vgr").read_bytes(), (temp / "own.1.vgr").read_bytes())
        with self.assertRaisesRegex(ValueError, "new separate"):
            c.snapshot_own_replay(prefix, temp / "own.0.vgr", target)

    def test_snapshot_generated_rejects_existing_other_family(self):
        prefix = private(self.tmp / "prefix")
        (prefix / "own.0.vgr").write_bytes(b"one")
        (prefix / "other.0.vgr").write_bytes(b"two")
        target = private(self.tmp / "evidence") / "snapshot"
        with self.assertRaisesRegex(ValueError, "companion"):
            c.snapshot_own_replay(prefix, prefix / "own.0.vgr", target)
        self.assertFalse(target.exists())
