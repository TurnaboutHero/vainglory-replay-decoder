"""Bind safe and capture exports to the same recording-scoped actor IDs."""

from dataclasses import dataclass

from vg.core.native_query import AuditedFrames
from vg.core.native_roster import NativeRosterPlayer, read_native_roster


@dataclass(frozen=True, slots=True)
class ExportPlayer:
    name: str
    team: str
    hero_name: str
    entity_id: int | None     # Legacy little-endian uint16, only if representable.
    entity_id_be: int | None  # Full native actor used to join recorded stats.


def _swap16(value) -> int | None:
    if type(value) is int and 0 < value <= 0xffff:
        return int.from_bytes(value.to_bytes(2, 'big'), 'little')
    return None


def _framed_group(player: NativeRosterPlayer) -> str:
    """Only consistent raw team bytes within this query support a side."""
    teams = {row.raw_team_byte for row in player.observations}
    if teams == {1}:
        return 'left'
    if teams == {2}:
        return 'right'
    return 'unknown'


def _legacy_group(row: dict, side: str) -> str:
    # The compatibility parser may assign unknown teams by position to retain
    # the layout. When a raw byte is present, only it can support a grouping.
    if 'team_id' in row:
        value = row['team_id']
        return {1: 'left', 2: 'right'}.get(value, 'unknown') if type(value) is int else 'unknown'
    return row.get('team', side)


def export_roster(
    teams: dict, frames: AuditedFrames, has_framed_roster: bool,
) -> tuple[list[ExportPlayer], str | None]:
    """Keep the marker-only compatibility path separate from framed native data.

    Native actor identity is independent of the display name. A future roster or
    an incomplete one cannot justify falling back to an unsliced string scan.
    Legacy side labels describe raw team-byte groups 1 and 2 only.
    """
    if has_framed_roster:
        if not frames.query.valid:
            # Preserve the legacy diagnostic rows on a failed capture without
            # attaching a name, actor or team from outside the query boundary.
            placeholders = [ExportPlayer('Unknown', 'unknown', 'Unknown', None, None)
                            for side in ('left', 'right') for _ in teams[side]]
            return placeholders, f'Native statistics withheld ({frames.query.status}): {frames.query.reason}'
        roster = read_native_roster(frames, frames.query.cutoff)
        players = [
            ExportPlayer(row.name if row.name is not None else 'Unknown',
                         _framed_group(row),
                         row.hero_name or 'Unknown', _swap16(row.entity_id), row.entity_id)
            for row in roster.players
        ]
        if any(not 0 < row.entity_id < 0xffffffff for row in roster.players):
            return players, 'Player IDs are missing or invalid in this recording.'
        if any(row.actor_identity_status == 'missing_spawn' for row in roster.players):
            return players, 'Native statistics withheld (missing_baseline): no matching actor spawn.'
        if (not roster.valid or roster.record_boundary != frames.query.record_boundary
                or any(row.actor_identity_status != 'corroborated' for row in roster.players)):
            return players, 'Framed native roster is incomplete or unconfirmed at the requested boundary.'
    else:
        players = [
            ExportPlayer(row['name'], _legacy_group(row, side), row.get('hero_name', 'Unknown'),
                         row.get('entity_id'), _swap16(row.get('entity_id')))
            for side in ('left', 'right') for row in teams[side]
        ]
    ids = [row.entity_id_be for row in players]
    if not ids or any(type(actor) is not int or not 0 < actor < 0xffffffff for actor in ids):
        return players, 'Player IDs are missing or invalid in this recording.'
    if len(set(ids)) != len(ids):
        return players, 'Duplicate player entity IDs in this recording.'
    return players, None
