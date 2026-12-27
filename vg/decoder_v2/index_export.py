"""Export metadata while withholding unvalidated final match statistics."""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
import json
from pathlib import Path
import sys
from typing import Dict, Final, List, Optional, assert_never, override

from vg.core.cli_encoding import configure_cli_encoding
from vg.core.replay_output import (
    ReplayOutputError, validate_output_sources, validate_report_outputs, write_report_output,
)
from vg.core.replay_input import ReplayInputError
from vg.core.stat_evidence import FINAL_VALIDATION_STATUS, final_field_reason
from vg.core.analysis_eligibility import evaluate_definitive_analysis, partition_definitive_analysis
from .batch_decode import BatchInputs, decode_replay_batch, prepare_batch_inputs
from .minion_policy import MINION_POLICY_CHOICES, MINION_POLICY_NONE, evaluate_minion_policy
from .models import FieldDecision

type JSONValue = None | bool | int | float | str | list[JSONValue] | dict[str, JSONValue]
FINAL_FIELDS: Final = ("kills", "deaths", "assists", "gold", "minion_kills", "winner", "duration_seconds")
CORRECTION_NAMES: Final = frozenset((
    "result_screen_kda_correction_merge.json", "target_replay_corrected_kda_rows.json",
))


@dataclass(frozen=True, slots=True)
class CorrectionInputError(ValueError):
    path: Path
    reason: str

    @override
    def __str__(self) -> str:
        return f"{self.path}: {self.reason}"


@dataclass(frozen=True, slots=True)
class CorrectionSummary:
    path: str | None
    status: str
    reason: str | None
    withheld_documents: int = 0
    withheld_rows: int = 0
    ignored_noncorrection_documents: int = 0
    corrected_matches: int = 0
    corrected_rows: int = 0


def _correction_rows(path: Path, payload: JSONValue, required: bool) -> int | None:
    """Parse correction document shape without trusting its declared provenance."""
    match payload:
        case dict() as document:
            if "players" not in document and not required:
                return None
            players = document.get("players")
        case None | bool() | int() | float() | str() | list():
            raise CorrectionInputError(path, "correction document must be a JSON object")
        case unreachable:
            assert_never(unreachable)
    match players:
        case list() as rows:
            for row in rows:
                match row:
                    case dict():
                        continue
                    case None | bool() | int() | float() | str() | list():
                        raise CorrectionInputError(path, "each correction player must be an object")
                    case unreachable:
                        assert_never(unreachable)
            return len(rows)
        case None | bool() | int() | float() | str() | dict():
            raise CorrectionInputError(path, "correction players must be a JSON array")
        case unreachable:
            assert_never(unreachable)


def _correction_paths(kda_correction_path: str | None) -> tuple[Path, ...]:
    """Enumerate exactly the correction files consumed by this export."""
    if not kda_correction_path:
        return ()
    path = Path(kda_correction_path)
    return tuple(sorted(path.rglob("*.json"))) if path.is_dir() else (path,)


def _load_corrections(kda_correction_path: str | None) -> CorrectionSummary:
    """Read supplied files, surface errors, and count corrections held at the boundary."""
    if not kda_correction_path:
        return CorrectionSummary(None, "not_requested", None)
    path = Path(kda_correction_path)
    directory = path.is_dir()
    candidates = _correction_paths(kda_correction_path)
    documents = rows = ignored = 0
    for candidate in candidates:
        payload: JSONValue = json.loads(candidate.read_text(encoding="utf-8"))
        count = _correction_rows(candidate, payload, not directory or candidate.name in CORRECTION_NAMES)
        if count is None:
            ignored += 1
        else:
            documents += 1
            rows += count
    return CorrectionSummary(
        str(path.resolve()), "withheld", final_field_reason("result-screen KDA correction"),
        documents, rows, ignored,
    )


def build_index_ready_export(
    base_path: str,
    minion_policy: str = MINION_POLICY_NONE,
    *,
    kda_correction_path: Optional[str] = None,
    inputs: BatchInputs | None = None,
) -> Dict[str, object]:
    """Preserve metadata; current code has no source-bound final-stat validator.

    Legacy flags, capture observations, name-bound corrections and experimental
    minion policies cannot authorize a final field, independently of each other.
    """
    corrections = _load_corrections(kda_correction_path)
    batch = decode_replay_batch(base_path, inputs=inputs)
    matches = []
    for match in batch["matches"]:
        decisions = {
            name: FieldDecision(None, "unknown", False, f"{name}.final_validation",
                                final_field_reason(name), FINAL_VALIDATION_STATUS, "final").to_dict()
            for name in FINAL_FIELDS
        }
        duration = match.get('withheld_fields', {}).get('duration_seconds')
        if duration is not None:
            decisions['duration_seconds'] = {
                **duration, 'accepted_for_index': False, 'scope': 'final',
            }
        candidate_allowed, candidate_reason = evaluate_minion_policy(
            minion_policy, match["replay_file"], match["completeness_status"],
        )
        players = []
        for player in match["players"]:
            row = {
                key: player.get(key)
                for key in ("name", "team", "entity_id", "hero_name", "entity_id_be",
                            "replay_scope", "identity_reason")
            }
            row["identity_status"] = player.get("identity_status", "unverified")
            row["withheld_fields"] = {key: decisions[key] for key in FINAL_FIELDS
                                      if key not in ("winner", "duration_seconds")}
            row["minion_policy"] = {
                "policy": minion_policy, "accepted": False,
                "reason": final_field_reason("minion_kills"),
            }
            players.append(row)
        matches.append({
            key: match[key] for key in ("replay_name", "replay_file", "game_mode", "map_name",
                                       "team_size", "completeness_status")
        } | {
            'input_id': match.get('input_id'),
            'definitive_analysis': evaluate_definitive_analysis(match),
            "replay_scope": match.get("replay_scope"),
            "source_scope": match.get("scope", "final"),
            "withheld_fields": decisions,
            "minion_policy": {
                "policy": minion_policy, "accepted_match": False, "accepted_player_count": 0,
                "reason": final_field_reason("minion_kills"),
                "candidate_match_eligible": candidate_allowed, "candidate_reason": candidate_reason,
                "player_candidate_status": "not_joined_without_scoped_identity_and_final_validation",
            },
            "players": players,
            "kda_source_summary": {
                "parser_rows": 0, "result_screen_rows": 0, "unresolved_rows": len(players),
            },
            "kda_correction": {
                "applied": False, "status": corrections.status, "reason": corrections.reason,
                "corrected_rows": 0,
            },
        })
    return {
        **{key: batch[key] for key in ('status', 'discovered', 'succeeded', 'failed', 'results') if key in batch},
        "schema_version": "decoder_v2.index_export.v3",
        "duplicate_recording_groups": batch.get("duplicate_recording_groups", []),
        "base_path": str(Path(base_path).resolve()),
        "minion_policy": minion_policy,
        "minion_policy_summary": {
            "policy": minion_policy, "accepted_matches": 0, "withheld_matches": len(matches),
        },
        "kda_correction_summary": asdict(corrections),
        "total_replays": batch["total_replays"],
        "completeness_summary": batch["completeness_summary"],
        "matches": matches,
        'definitive_analysis': partition_definitive_analysis(matches),
    }


def main(argv: Optional[List[str]] = None) -> int:
    configure_cli_encoding()
    parser = argparse.ArgumentParser(description="Export index-safe fields from decoder_v2.")
    parser.add_argument("base_path", help="Replay root directory")
    parser.add_argument(
        "--minion-policy",
        choices=MINION_POLICY_CHOICES,
        default=MINION_POLICY_NONE,
        help="Optional conservative minion export policy",
    )
    parser.add_argument(
        "--kda-correction-path",
        help="Inspect legacy correction JSON files; final KDA remains withheld",
    )
    parser.add_argument("-o", "--output", help="Optional output path")
    args = parser.parse_args(argv)

    try:
        output_path = Path(args.output) if args.output else None
        corrections = _correction_paths(args.kda_correction_path)
        inputs = prepare_batch_inputs(args.base_path, files=corrections)
        if output_path is not None:
            validate_report_outputs(inputs.report_inputs, (output_path,))
        report = build_index_ready_export(
            args.base_path,
            minion_policy=args.minion_policy,
            kda_correction_path=args.kda_correction_path,
            inputs=inputs,
        )
        payload = json.dumps(report, indent=2, ensure_ascii=False)
        if output_path is not None:
            validate_output_sources((*corrections, *_correction_paths(args.kda_correction_path)), output_path)
            write_report_output(inputs.report_inputs, output_path, payload)
            print(f"Index-safe export saved to {output_path}")
        else:
            inputs.report_inputs.recheck()
            print(payload)
    except (OSError, UnicodeError, json.JSONDecodeError, CorrectionInputError, ReplayInputError, ReplayOutputError) as error:
        print(f"index-export: {error}", file=sys.stderr)
        return 2
    return 1 if report.get('failed', 0) else 0


if __name__ == "__main__":
    raise SystemExit(main())
