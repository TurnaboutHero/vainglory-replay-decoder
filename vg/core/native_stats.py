"""Observed scoreboard state from native snapshots and stat updates.

An accepted result describes the requested recorded state, not match completion.
Clock interpolation uses the 046f anchor in each numbered frame. Resource 14
is exposed as minion_kills for existing callers and means the native scoreboard
CS value. Lane-minion versus jungle contribution is not inferred.
"""

from dataclasses import dataclass
import math
import struct
from typing import Callable, Collection, Sequence

from vg.core.native_query import (
    ActorIssue, ClockAudit, GameTime, RecordTime, _scan_clock, actor_issues, select_native_query,
)


@dataclass(frozen=True, slots=True)
class NativePlayerStats:
    entity_id: int
    kills: int
    deaths: int
    assists: int
    minion_kills: int


@dataclass(frozen=True, slots=True)
class NativeStatsResult:
    valid: bool
    status: str
    reason: str
    players: tuple[NativePlayerStats, ...] = ()
    requested_game_time: float | None = None
    first_game_time: float | None = None
    last_game_time: float | None = None
    as_of_game_time: float | None = None
    applied_game_time: float | None = None
    record_boundary: tuple[int, int] | None = None


@dataclass(frozen=True, slots=True)
class PartialNativeStatsResult(NativeStatsResult):
    """Extra diagnostics only for opt-in partial state queries."""
    actor_issues: tuple[ActorIssue, ...] = ()


def inspect_native_clock(frames: Sequence[tuple[int, bytes]]) -> ClockAudit:
    """Inspect all frames, including data beyond a requested scoreboard capture."""
    return _scan_clock(frames)[0]


def _integer(value: float, *, signed: bool = False) -> int:
    if not math.isfinite(value) or not value.is_integer() or (not signed and value < 0):
        raise ValueError(f'unsupported count {value}')
    return int(value)


def read_native_stats(
    frames: Sequence[tuple[int, bytes]],
    player_ids: Collection[int],
    cutoff: GameTime | RecordTime | None = None,
    *,
    allow_partial: bool = False,
    on_change: Callable[[int, int, NativePlayerStats], None] | None = None,
    on_counter_observation: Callable[[int, float, int, str, int], None] | None = None,
) -> NativeStatsResult:
    """Read native assignments and updates; withhold incomplete/unknown state.

    Full-input framing and clock integrity are required even for early captures.
    Relevant semantic failures only affect state at or before the query. A spawn
    for an existing actor is a no-op. Actor destruction requires an independently
    proved cleanup boundary before another lifetime can be interpreted.
    Missing baselines are never manufactured from zero.
    EOF includes every record; RecordTime filters only on record timestamps.
    First/last game times describe endpoints, not global interpolation extrema.
    With allow_partial, an audited boundary can retain independent actors
    alongside explicit issues. A partial result still has valid=False.

    on_change receives (section, record offset, state) for the baseline and
    each changed assignment. Discard rows for actors absent from the result.
    A counter change alone does not establish a kill/victim relationship.

    on_counter_observation receives (section, record time, actor, field, value)
    for K/D baselines, changed fields and unchanged absolute assignments.
    A repeated snapshot can corroborate individual fields, never reset state.
    As for on_change, discard observations for actors absent from the result.
    """
    query = select_native_query(frames, cutoff)
    audit = query.audit
    requested = query.requested_game_time

    def invalid(status: str, reason: str) -> NativeStatsResult:
        return NativeStatsResult(False, status, reason, requested_game_time=requested,
                                 first_game_time=audit.first_game_time, last_game_time=audit.last_game_time)

    if not query.valid:
        return invalid(query.status, query.reason)
    supplied = tuple(player_ids)
    if not supplied:
        return invalid('missing_baseline', 'no player identities supplied')
    if any(not isinstance(entity, int) or isinstance(entity, bool)
           or not 0 < entity <= 0xffffffff for entity in supplied):
        return invalid('invalid_query', 'player identities must be positive unsigned 32-bit integers')
    if len(set(supplied)) != len(supplied):
        return invalid('invalid_query', 'player identities must be unique')
    ids = sorted(supplied)
    states: dict[int, list[int]] = {}
    problems: dict[int, str] = {}
    persistent_layers: dict[int, str] = {}
    # Only a provable first spawn can seed state. An unsupported lifetime
    # boundary also closes that opportunity, even before any values exist.
    baseline_closed: set[int] = set()
    wanted = set(ids)
    for section, record in query.records():
        payload = record.payload
        if record.opcode in (0x03f2, 0x03f3):
            ref_offset = 8
        elif record.opcode in (0x041c, 0x041d, 0x040b):
            ref_offset = 0
        else:
            continue
        location = f'frame {section} offset {record.offset} opcode {record.opcode:04x}'
        if len(payload) < ref_offset + 4:
            if record.opcode in (0x03f2, 0x03f3, 0x040b):
                baseline_closed.update(ids)
            for entity in ids:
                problems[entity] = f'{location}: cannot identify actor in short payload'
            continue
        entity = struct.unpack_from('>I', payload, ref_offset)[0]
        if entity not in wanted:
            continue
        changed = False
        confirmed = ()
        try:
            if record.opcode == 0x040b:
                persistent_layers[entity] = f'{location}: actor destruction requested; native cleanup boundary unobserved'
                continue
            if record.opcode == 0x03f2:
                baseline_closed.add(entity)
                if len(payload) not in (122, 126):
                    raise ValueError(f'unsupported spawn length {len(payload)}')
                continue
            if record.opcode == 0x03f3:
                if len(payload) not in (746, 750):
                    baseline_closed.add(entity)
                    raise ValueError(f'unsupported snapshot length {len(payload)}')
                if entity in baseline_closed:
                    if (on_counter_observation is not None and entity in states
                            and struct.unpack_from('>I', payload, 326)[0] == 0):
                        seen = struct.unpack_from('>ff', payload, 298)
                        confirmed = tuple(i for i, v in enumerate(seen) if v == states[entity][i])
                    continue
                baseline_closed.add(entity)
                if struct.unpack_from('>I', payload, 326)[0] != 0:
                    continue
                # Native receiver sets valid-mask bits 41/42 and copies all
                # resources. These fields are assignments, not increments.
                states[entity] = [_integer(struct.unpack_from('>f', payload, offset)[0])
                                  for offset in (298, 302, 306, 310)]
                problems.pop(entity, None)
                confirmed = (0, 1)
                changed = True
                continue
            attribute = record.opcode == 0x041c
            index_offset = 12 if attribute else 8
            if len(payload) <= index_offset:
                raise ValueError('short stat payload lacks index')
            index = payload[index_offset]
            indices = (41, 42) if attribute else (11, 14)
            if index not in indices:
                continue
            if record.content_length != (24 if attribute else 16):
                raise ValueError(f'unsupported stat content length {record.content_length}')
            if attribute and payload[13] != 0:
                if payload[13] >= 3:
                    persistent_layers[entity] = f'{location}: unsupported attribute layer {payload[13]}'
                raise ValueError(f'unsupported attribute layer {payload[13]}')
            if entity not in states:
                continue
            value = _integer(struct.unpack_from('>f', payload, 8 if attribute else 4)[0], signed=True)
            mode = payload[14 if attribute else 9]
            slot = indices.index(index) + (0 if attribute else 2)
            updated = states[entity][slot] + value if mode == 0 else value
            if attribute and updated < 0:
                raise ValueError('negative attribute count requires unproved clamp bounds')
            updated = updated if attribute else max(updated, 0)
            changed = updated != states[entity][slot]
            if attribute and (mode != 0 or changed):
                # An absolute write observes this field. A zero delta does not.
                confirmed = (slot,)
            states[entity][slot] = updated
        except ValueError as exc:
            problems[entity] = f'{location}: {exc}'
        finally:
            # Observer exceptions must not be caught as malformed input.
            if entity not in problems and entity not in persistent_layers:
                if changed and on_change is not None:
                    on_change(section, record.offset, NativePlayerStats(entity, *states[entity]))
                if confirmed and on_counter_observation is not None:
                    for i in confirmed:
                        on_counter_observation(section, record.timestamp, entity,
                                              ('kills', 'deaths')[i], states[entity][i])
    if allow_partial and (problems or persistent_layers or len(states) != len(ids)):
        problems.update(persistent_layers)
        issues = actor_issues(ids, states, problems)
        players = tuple(NativePlayerStats(actor, *states[actor]) for actor in ids
                        if actor in states and actor not in problems)
        return PartialNativeStatsResult(
            False, 'partial', 'one or more actors lack supported counters',
            players, requested, audit.first_game_time, audit.last_game_time,
            query.as_of_game_time, query.applied_game_time, query.record_boundary, issues,
        )
    missing = [entity for entity in ids if entity not in states]
    if missing:
        if any(entity in problems for entity in missing):
            return invalid('unsupported_state', '; '.join(problems[entity] for entity in missing if entity in problems))
        return invalid('missing_baseline', f'no applicable native baseline for actors {missing}')
    problems.update(persistent_layers)
    if problems:
        return invalid('unsupported_state', '; '.join(problems[entity] for entity in sorted(problems)))
    players = tuple(NativePlayerStats(entity, *states[entity]) for entity in ids)
    return NativeStatsResult(True, 'accepted', 'native state observed; match completion not asserted',
                             players, requested, audit.first_game_time, audit.last_game_time,
                             query.as_of_game_time, query.applied_game_time, query.record_boundary)
