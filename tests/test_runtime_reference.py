"""The wheel needs the lookup results, not the full research atlas."""
import json
from pathlib import Path
import unittest

from vg.analysis.record_fields import _reference


class RuntimeReferenceTests(unittest.TestCase):
    def test_reference_matches_every_recorded_variant(self):
        source = Path(__file__).resolve().parents[1] / "vg/docs/event_semantics_2026-10-04.json"
        events = json.loads(source.read_bytes())["events"]
        expected = {int(e["opcode"], 16): (e["name"]["value"], e["semantic_status"], e["family"],
                    {v["payload_bytes"] for v in e["variants"] if v["domain"] == "recorded"})
                    for e in events}
        self.assertEqual(len(expected), len(events))
        self.assertEqual(_reference(), expected)
