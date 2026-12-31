"""Synthetic input and abstention checks for the opt-in archive reader."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from vg.tools.archive_scoreboard import __main__ as entry

try:
    import numpy
    from PIL import Image
except ImportError:
    HAS_IMAGES = False
else:
    HAS_IMAGES = True
    from vg.tools.archive_scoreboard import read_archive as archive
    from vg.tools.archive_scoreboard import read_cs as cs
    from vg.tools.archive_scoreboard import read_totals as teams


MODULE = "vg.tools.archive_scoreboard"
ROOT = Path(__file__).resolve().parents[1]


def command(*args):
    return subprocess.run(
        [sys.executable, "-sB", "-X", "utf8", "-m", MODULE, *map(str, args)],
        cwd=ROOT, capture_output=True, text=True, timeout=40,
    )


class ArchiveContractTests(unittest.TestCase):
    def test_checkout_command_help(self):
        result = command("--help")
        self.assertEqual(result.returncode, 0)
        for word in ("kda", "cs", "team-kills", "--rows"):
            self.assertIn(word, result.stdout)

    def test_invalid_options_never_echo_private_path(self):
        marker = "withheld-example"
        for args in ((marker,), ("cs", marker, "--row"), ("kda", marker, "extra")):
            with self.subTest(args=args):
                err = io.StringIO()
                with redirect_stderr(err), self.assertRaises(SystemExit) as raised:
                    entry.main(list(args))
                self.assertEqual(raised.exception.code, 2)
                self.assertNotIn(marker, err.getvalue())
                self.assertEqual(json.loads(err.getvalue())["reason"], "arguments")

    def test_runtime_refused_before_input(self):
        for cause in (None, ImportError("optional"), OSError("test"), ValueError("test")):
            out = io.StringIO()
            with patch.object(entry, "runtime", return_value=None, side_effect=cause), redirect_stdout(out):
                self.assertEqual(entry.main(["cs", "should-not-be-opened"]), 5)
            self.assertEqual(json.loads(out.getvalue()), {"state": "unavailable", "reason": "runtime"})

    def test_changed_reader_is_blocked(self):
        with patch.object(entry, "supported", return_value=True), patch.object(entry, "matches", return_value=False):
            self.assertIsNone(entry.runtime())

    def test_non_linux_has_no_native_fallback(self):
        with patch.object(sys, "platform", "win32"), patch.object(entry, "matches") as probe:
            self.assertIsNone(entry.runtime())
            probe.assert_not_called()

    def test_summary_is_an_allowlist(self):
        fake = dict(state="partial", layout="test", source_size=(1280, 720),
                    raw_text="private", observations=[{"cs": 0}, {"cs": None}])
        module = SimpleNamespace(summary=lambda *args: fake)
        brief = entry.observe(module, None, None, "cs", False)
        self.assertEqual(brief, {
            "field": "cs", "state": "partial", "layout": "test", "source_size": (1280, 720),
            "observed": 1, "slots": 2, "account_identified": False,
            "team_identity_confirmed": False, "accepted_for_index": False,
        })
        detailed = entry.observe(module, None, None, "cs", True)
        self.assertEqual(detailed["observations"], [{"cs": 0}, {"cs": None}])
        self.assertNotIn("raw_text", detailed)

    def test_no_unrecognized_mode_fallback(self):
        with self.assertRaises(ValueError):
            entry.observe(None, None, None, "unsupported", True)

    def test_exit_codes_distinguish_holds(self):
        self.assertEqual(entry.EXIT, {"rows": 0, "both": 0, "complete": 0, "held": 3, "partial": 4})


@unittest.skipUnless(HAS_IMAGES and entry.supported(), "Linux with optional image dependencies")
class ArchiveReaderTests(unittest.TestCase):
    @staticmethod
    def blank(size=(1280, 720), mode="RGB", orientation=1):
        buf = io.BytesIO()
        exif = Image.Exif()
        exif[274] = orientation
        Image.new(mode, size).save(buf, format="PNG", exif=exif)
        return buf.getvalue()

    def test_input_dimensions(self):
        for size in ((1200, 720), (1280, 576), (1280, 960), (3094, 1870), (3840, 2160)):
            archive.validate_size(size)
        for size in ((1199, 720), (3841, 2160), (3840, 2300), (1600, 700), (1280, 720.0)):
            with self.assertRaises(archive.Rejected):
                archive.validate_size(size)

    def test_unsafe_rasters_rejected(self):
        raw = self.blank()
        for bad in (b"", b"invalid", raw[:len(raw) // 2], self.blank((256, 256)),
                    self.blank(mode="RGBA"), self.blank(orientation=6)):
            with self.assertRaises(archive.Rejected):
                archive.decode(bad)

    def test_regular_only_and_bounded(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            valid = root / "blank.png"
            raw = self.blank()
            valid.write_bytes(raw)
            with archive.load(valid) as image:
                self.assertEqual(image.size, (1280, 720))
            link = root / "link.png"
            link.symlink_to(valid)
            large = root / "large.png"
            with large.open("wb") as f:
                f.truncate(archive.MAX_BYTES + 1)
            fifo = root / "pipe"
            os.mkfifo(fifo)
            for path in (link, large, root, fifo, root / "missing"):
                with self.assertRaises(archive.Rejected):
                    archive.load(path)
            self.assertEqual(valid.read_bytes(), raw)

    def test_outward_coordinates_and_bounds(self):
        self.assertEqual(archive.remap((386, 231, 463, 250), (1280, 774), (3094, 1870)),
                         (933, 558, 1120, 605))
        for box in ((-1, 1, 2, 3), (0, 3, 2, 3), (0, 0, 1281, 3), (0, 1, 2.0, 3)):
            with self.assertRaises(archive.Rejected):
                archive.remap(box, (1280, 774), (3094, 1870))

    def test_weak_clock_needs_agreeing_neighbors(self):
        pair = ["02:34"] * 2

        def clock(centre, above, below):
            return archive._clock_supported({0: centre, -2: above, 2: below}.__getitem__, 2)

        self.assertTrue(clock([], pair, pair))
        self.assertFalse(clock([], pair, []))
        self.assertFalse(clock(["02:35"], pair, pair))
        self.assertFalse(clock([], pair, ["02:35"] * 2))
        self.assertFalse(clock(pair[:1], pair[:1], pair[:1]))

    def test_team_digits_preserve_zero_and_reject_conflicts(self):
        def votes(text):
            return [(16, True, text, 95), (20, False, text, 80), (20, True, text, 82)]

        self.assertEqual(teams._agree(votes("0"), 1), 0)
        self.assertEqual(teams._agree(votes("12"), 2), 12)
        self.assertIsNone(teams._agree(votes("12"), 1))
        self.assertIsNone(teams._agree(votes("0") + [(24, False, "1", 80)], 1))
        for text in ("01", "000", "-1", "1234", "1:2", "x", ""):
            self.assertIsNone(teams._agree(votes(text), len(text)))

    def test_repeating_one_rendering_cannot_pass(self):
        self.assertIsNone(teams._agree([(16, True, "0", 99)] * 10, 1))
        self.assertIsNone(teams._agree([(s, False, "5", 99) for s in (16, 20, 24)], 1))
        self.assertIsNone(teams._agree([(16, True, "5", 99), (20, False, "5", 99)], 1))

    def test_overlays_veto_a_plausible_prefix(self):
        strip = numpy.tile(numpy.arange(12, dtype="uint8")[:, None] + 20, (1, 20))
        self.assertFalse(cs._flat_cover(strip, 10))
        strip[:, 12:16] = 0
        self.assertTrue(cs._flat_cover(strip, 10))

    def test_no_icon_or_wrong_layout_yields_no_cs(self):
        self.assertFalse(cs._shape(numpy.ones((12, 12))))
        for state, layout in (("held", "no_layout"), ("rows", "desktop_1")):
            panel = SimpleNamespace(state=state, layout=layout)
            self.assertEqual(cs._read_board(None, None, panel), ())

    def test_no_score_synthesized_from_kda(self):
        panel = SimpleNamespace(state="rows", layout="desktop_5",
                                cells=[SimpleNamespace(slot="L1", kda="1/2/3")])
        with patch.object(archive, "analyze", return_value=panel), \
                patch.object(teams, "_find", return_value=(None, None)):
            result = teams.summary(None, Image.new("RGB", (1280, 720)))
        self.assertEqual(result["state"], "held")
        self.assertEqual([item["team_kills"] for item in result["observations"]], [None, None])

    def test_real_command_holds_blank_and_rejects_invalid(self):
        if entry.runtime() is None:
            self.skipTest("pinned OCR dependencies unavailable")
        with tempfile.TemporaryDirectory() as folder:
            src = Path(folder) / "withheld-image.png"
            raw = self.blank()
            src.write_bytes(raw)
            for mode in ("kda", "team-kills", "cs"):
                r = command(mode, src)
                self.assertEqual(r.returncode, 3)
                result = json.loads(r.stdout)
                self.assertEqual((result["state"], result["observed"]), ("held", 0))
                self.assertNotIn("observations", result)
                self.assertFalse(result["accepted_for_index"])
                self.assertNotIn(src.name, r.stdout + r.stderr)
                self.assertEqual(src.read_bytes(), raw)
            invalid = command("cs", src.parent / "private-example", "--rows")
            self.assertEqual(invalid.returncode, 2)
            self.assertNotIn("private-example", invalid.stdout + invalid.stderr)
            self.assertEqual([src], list(Path(folder).iterdir()))


if __name__ == "__main__":
    unittest.main()
