"""Native statistic decoding with distinct final and capture scopes."""

from __future__ import annotations

from typing import Optional

from vg.core.native_query import AuditedFrames, GameTime, finite_seconds
from vg.core.native_stats import read_native_stats
from vg.core.stat_evidence import final_field_reason, inspect_replay_metadata
from vg.core.vgr_parser import VGRParser

from .completeness import extract_replay_signals, load_frames
from .duration import estimate_duration_from_signals
from .export_roster import ExportPlayer, export_roster
from .models import KDAExtractionResult, KDAPlayerSummary


def decode_kda_from_replay(replay_file: str, *, at_game_time: Optional[float] = None) -> KDAExtractionResult:
    """Export observed native statistics for an explicit capture; finals require separate validation."""
    signals = extract_replay_signals(replay_file)
    duration_estimate = estimate_duration_from_signals(signals)
    assessment = duration_estimate.assessment
    scope = 'capture' if at_game_time is not None else 'final'

    def reject(reason):
        return KDAExtractionResult(False, reason, assessment, duration_estimate,
                                   scope=scope, at_game_time=at_game_time)

    if at_game_time is not None and (not finite_seconds(at_game_time) or at_game_time < 0):
        return reject('Invalid game time: use a finite non-negative number of seconds.')
    if signals.native_clock_valid is False:
        return reject(assessment.reason)
    if at_game_time is None:
        return reject(final_field_reason('K/D/A'))
    if signals.recording_valid is False:
        return reject(signals.recording_reason or 'Recording framing or section sequence is invalid.')

    parser = VGRParser(replay_file, auto_truth=False)
    parsed = parser.parse()
    cutoff = GameTime(at_game_time)
    frames = AuditedFrames(tuple(load_frames(replay_file)), cutoff)
    details = inspect_replay_metadata(frames)
    evidence = details.evidence
    if not evidence.recording_valid:
        return reject(evidence.recording_reason)
    if not evidence.native_clock.valid:
        return reject(evidence.native_clock.reason)
    replay_scope = evidence.replay_scope
    if signals.replay_scope is not None and signals.replay_scope != replay_scope:
        return reject('Recording changed between evidence and capture extraction.')
    ordered_players, reason = export_roster(parsed['teams'], frames, details.has_framed_roster)
    if reason:
        return reject(reason)
    ids = [player.entity_id_be for player in ordered_players]
    result = read_native_stats(frames, set(ids), cutoff=cutoff)
    if not result.valid:
        return reject(f'Native statistics withheld ({result.status}): {result.reason}')
    by_id = {player.entity_id: player for player in result.players}
    if (len(result.players) != len(ids) or set(by_id) != set(ids)
            or result.record_boundary != frames.query.record_boundary):
        return reject('Native statistics do not cover every player.')

    def summary(player: ExportPlayer) -> KDAPlayerSummary:
        stats = by_id[player.entity_id_be]
        return KDAPlayerSummary(
            player.name, player.team, player.hero_name,
            stats.kills, stats.deaths, stats.assists, stats.minion_kills,
            entity_id_be=stats.entity_id, replay_scope=replay_scope,
        )

    players = tuple(summary(player) for player in ordered_players)
    return KDAExtractionResult(
        True, 'Native statistics exported for the requested capture.',
        assessment, duration_estimate, players, scope, at_game_time, result.as_of_game_time,
        replay_scope=replay_scope,
    )
