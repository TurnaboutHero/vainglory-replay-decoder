import json
import math
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

from vg.analysis.event_timeline import TimelineInputError, decode_fields, iter_timeline, main
from vg.core.vgr_records import VGRRecord, VGRRecordError, iter_records


APPLE_DOUBLE_MAGIC = b"\x00\x05\x16\x07"


def packet(timestamp: float, opcode: int, payload: bytes = b"") -> bytes:
    body = struct.pack(">H", opcode) + payload
    return struct.pack(">fI", timestamp, len(body)) + body


def record(opcode: int, payload: bytes) -> VGRRecord:
    return next(iter_records(packet(1.0, opcode, payload)))


class EventTimelineTests(unittest.TestCase):
    def test_decodes_only_confirmed_structural_layouts(self):
        payload_1c = struct.pack(">IIfB", 0x12345678, 0xFEDCBA98, 1.5, 0xA7) + bytes(range(9))
        payload_1d = struct.pack(">IfB", 0x89ABCDEF, -2.25, 0x44) + b"abcde"
        payload_2b = struct.pack(">I", 0x80010002) + bytes(range(10, 20))
        payload_31 = struct.pack(">I", 0xFFFFFFFF) + b"\xaa\x55"

        decoded = [
            decode_fields(record(0x041C, payload_1c)),
            decode_fields(record(0x041D, payload_1d)),
            decode_fields(record(0x042B, payload_2b)),
            decode_fields(record(0x0431, payload_31)),
        ]

        self.assertEqual(
            decoded,
            [
                {
                    "decoding_status": "decoded",
                    "ref0": 0x12345678,
                    "ref1": 0xFEDCBA98,
                    "value": 1.5,
                    "value_bits": 0x3FC00000,
                    "code": 0xA7,
                    "remaining_hex": bytes(range(9)).hex(),
                    "native_evidence": "gamekindred-c23b2e9e",
                    "native_type": "attribute_update",
                    "native_index": 0xA7,
                    "native_layer": 0,
                    "native_operation": "set",
                    "native_stat": None,
                },
                {
                    "decoding_status": "decoded",
                    "ref0": 0x89ABCDEF,
                    "value": -2.25,
                    "value_bits": 0xC0100000,
                    "code": 0x44,
                    "remaining_hex": b"abcde".hex(),
                    "native_evidence": "gamekindred-c23b2e9e",
                    "native_type": "resource_update",
                    "native_index": 0x44,
                    "native_operation": "set",
                    "native_flags": [0x62, 0x63],
                    "native_stat": None,
                },
                {
                    "decoding_status": "decoded",
                    "ref0": 0x80010002,
                    "uninterpreted_bytes": list(range(10, 20)),
                    "native_evidence": "gamekindred-c23b2e9e",
                    "native_type": "indexed_state_bits",
                    "native_index": 10,
                    "native_state_bits": 11,
                    "native_mask_a": 12,
                    "native_mask_b": 13,
                },
                {
                    "decoding_status": "decoded",
                    "ref0": 0xFFFFFFFF,
                    "remaining_hex": "aa55",
                    "native_evidence": "gamekindred-c23b2e9e",
                    "native_type": "actor_state_transition",
                    "native_state_from": 3,
                    "native_state_to": 4,
                    "native_conditional": True,
                    "native_stat": None,
                },
            ],
        )

    def test_preserves_nonfinite_float_bits_as_strict_json_value(self):
        payload = struct.pack(">IIB", 1500, 0x7FC12345, 9) + b"\0" * 5

        fields = decode_fields(record(0x041D, payload))

        self.assertIsNone(fields["value"])
        self.assertEqual(fields["value_bits"], 0x7FC12345)
        json.dumps(fields, allow_nan=False)

    def test_declines_unexpected_length_and_unknown_opcode(self):
        wrong_length = decode_fields(record(0x041C, b"\xff" * 21))
        unknown = decode_fields(record(0x9999, b"\x01\x02"))

        self.assertEqual(
            wrong_length,
            {"decoding_status": "unexpected_content_length", "expected_content_length": 24},
        )
        self.assertEqual(unknown, {"decoding_status": "unknown_opcode"})

    def test_discovers_numeric_siblings_and_preserves_provenance(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            skipped = packet(9.0, 0x9999, b"skip")
            frame_2 = (
                skipped
                + packet(20.0, 0x0431, struct.pack(">I", 1500) + b"xy")
                + packet(21.0, 0x9998, b"next")
            )
            frame_10 = packet(100.0, 0x0431, struct.pack(">I", 2000) + b"zz")
            (root / "match.10.vgr").write_bytes(frame_10)
            (root / "match.2.vgr").write_bytes(frame_2)
            (root / "match.3.vgr").write_bytes(APPLE_DOUBLE_MAGIC + b"metadata")

            rows = list(iter_timeline(root / "match.10.vgr"))

        self.assertEqual([row["frame_idx"] for row in rows], [2, 10])
        self.assertEqual([row["record_index"] for row in rows], [1, 0])
        self.assertEqual([row["record_offset"] for row in rows], [len(skipped), 0])
        self.assertEqual([row["timestamp"] for row in rows], [20.0, 100.0])
        self.assertEqual(rows[0]["payload_hex"], (struct.pack(">I", 1500) + b"xy").hex())
        self.assertEqual(rows[0]["content_length"], 8)

    def test_numeric_aliases_fail_before_the_first_event(self):
        update = packet(2.0, 0x041D, struct.pack(">IfBB4x", 7, 1.0, 14, 0))
        other = packet(2.0, 0x041D, struct.pack(">IfBB4x", 8, 3.0, 14, 0))
        for alias in (update, other):
            with self.subTest(identical=alias == update), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                first = root / "match.0.vgr"
                first.write_bytes(packet(1.0, 0x0431, struct.pack(">I2x", 7)))
                (root / "match.1.vgr").write_bytes(update)
                (root / "match.01.vgr").write_bytes(alias)

                with self.assertRaisesRegex(TimelineInputError, "duplicate numeric section 1"):
                    next(iter_timeline(first, entity_ids={7}))

    def test_unique_padded_section_keeps_same_time_writes_and_sparse_order(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            update = packet(2.0, 0x041D, struct.pack(">IfBB4x", 7, 1.0, 14, 0))
            last = root / "match.10.vgr"
            last.write_bytes(update)
            (root / "match.02.vgr").write_bytes(update + update)
            (root / "match.2.vgr").write_bytes(APPLE_DOUBLE_MAGIC + b"metadata")
            (root / "other.2.vgr").write_bytes(update)

            rows = list(iter_timeline(last))

        self.assertEqual(
            [(r["frame_idx"], r["record_index"], r["record_offset"]) for r in rows],
            [(2, 0, 0), (2, 1, len(update)), (10, 0, 0)],
        )

    def test_fake_marker_inside_payload_never_creates_a_row(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "match.1.vgr"
            fake = packet(77.0, 0x0431, struct.pack(">I", 9999) + b"aa")
            real = packet(88.0, 0x0431, struct.pack(">I", 1234) + b"bb")
            path.write_bytes(packet(1.0, 0x9999, fake) + real)

            rows = list(iter_timeline(path))

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["ref0"], 1234)
        self.assertEqual(rows[0]["timestamp"], 88.0)

    def test_entity_filter_matches_ref0_or_ref1(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "match.4.vgr"
            first = struct.pack(">IIfB", 11, 22, 1.0, 1) + b"a" * 9
            second = struct.pack(">IfB", 33, 2.0, 2) + b"b" * 5
            path.write_bytes(packet(1.0, 0x041C, first) + packet(2.0, 0x041D, second))

            by_ref1 = list(iter_timeline(path, entity_ids={22}))
            by_ref0 = list(iter_timeline(path, entity_ids={33}))

        self.assertEqual([row["opcode"] for row in by_ref1], [0x041C])
        self.assertEqual([row["opcode"] for row in by_ref0], [0x041D])

    def test_explicit_unknown_opcode_retains_complete_payload(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "match.5.vgr"
            payload = bytes(range(32))
            path.write_bytes(packet(1.0, 0x9999, payload))

            rows = list(iter_timeline(path, opcodes={0x9999}))

        self.assertEqual(rows[0]["payload_hex"], payload.hex())
        self.assertEqual(rows[0]["decoding_status"], "unknown_opcode")

    def test_unexpected_length_row_preserves_complete_payload(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "match.6.vgr"
            payload = bytes(range(21))
            path.write_bytes(packet(1.0, 0x041C, payload))

            rows = list(iter_timeline(path))

        self.assertEqual(rows[0]["payload_hex"], payload.hex())
        self.assertEqual(rows[0]["decoding_status"], "unexpected_content_length")
        self.assertNotIn("ref0", rows[0])

    def test_bad_inputs_and_malformed_framing_fail_clearly(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            malformed = root / "match.1.vgr"
            malformed.write_bytes(packet(1.0, 0x0431, b"123456") + b"\0")
            metadata = root / "meta.0.vgr"
            metadata.write_bytes(APPLE_DOUBLE_MAGIC + b"metadata")
            invalid_name = root / "not-numbered.vgr"
            invalid_name.write_bytes(packet(1.0, 0x0431, b"123456"))

            with self.assertRaises(VGRRecordError):
                list(iter_timeline(malformed))
            self.assertNotEqual(main([str(malformed)]), 0)
            self.assertNotEqual(main([str(metadata)]), 0)
            self.assertNotEqual(main([str(root / "missing.0.vgr")]), 0)
            self.assertNotEqual(main([str(invalid_name)]), 0)

    def test_cli_help_bad_path_and_output_protection(self):
        help_result = subprocess.run(
            [sys.executable, "-m", "vg.analysis.event_timeline", "--help"],
            capture_output=True,
            text=True,
            check=False,
        )
        bad_result = subprocess.run(
            [sys.executable, "-m", "vg.analysis.event_timeline", "missing.0.vgr"],
            capture_output=True,
            text=True,
            check=False,
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "match.1.vgr"
            original = packet(1.0, 0x0431, struct.pack(">I", 10) + b"zz")
            path.write_bytes(original)
            same_output = main([str(path), "-o", str(path)])
            preserved = path.read_bytes()

        self.assertEqual(help_result.returncode, 0, help_result.stderr)
        self.assertIn("--opcode", help_result.stdout)
        self.assertNotEqual(bad_result.returncode, 0)
        self.assertIn("error:", bad_result.stderr.lower())
        self.assertNotEqual(same_output, 0)
        self.assertEqual(original, preserved)

    def test_cli_rejects_hardlink_output_and_preserves_input_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "match.1.vgr"
            output_alias = root / "timeline.jsonl"
            original = packet(1.0, 0x0431, struct.pack(">I", 10) + b"zz")
            path.write_bytes(original)
            output_alias.hardlink_to(path)

            result = main([str(path), "-o", str(output_alias)])

            self.assertNotEqual(result, 0)
            self.assertEqual(path.read_bytes(), original)
            self.assertEqual(output_alias.read_bytes(), original)

    def test_cli_rejects_discoverable_outputs_through_symlink_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            original = packet(1.0, 0x0431, struct.pack(">I", 10) + b"zz")

            replay = root / "match.1.vgr"
            direct_output = root / "match.2.vgr"
            replay.write_bytes(original)

            dangling_target = root / "match.3.vgr"
            dangling_output = root / "timeline.jsonl"
            dangling_output.symlink_to(dangling_target.name)

            file_target_dir = root / "file-target"
            file_target_dir.mkdir()
            file_source = file_target_dir / "source.1.vgr"
            file_source.write_bytes(original)
            file_input = root / "linked.1.vgr"
            file_input.symlink_to(file_source)
            file_output = root / "linked.2.vgr"

            directory_source = root / "directory-source"
            directory_source.mkdir()
            directory_replay = directory_source / "match.1.vgr"
            directory_replay.write_bytes(original)
            directory_input = root / "directory-link"
            directory_input.symlink_to(directory_source, target_is_directory=True)
            directory_output = directory_input / "match.2.vgr"

            cases = (
                (replay, direct_output, direct_output, replay),
                (replay, dangling_output, dangling_target, replay),
                (file_input, file_output, file_output, file_source),
                (
                    directory_input / "match.1.vgr",
                    directory_output,
                    directory_output,
                    directory_replay,
                ),
            )
            for input_path, output_path, forbidden_target, source in cases:
                with self.subTest(input=input_path, output=output_path):
                    result = main([str(input_path), "-o", str(output_path)])
                    self.assertNotEqual(result, 0)
                    self.assertFalse(forbidden_target.exists())
                    self.assertEqual(source.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
