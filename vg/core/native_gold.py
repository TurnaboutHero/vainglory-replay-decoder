"""Observed native gold resources at a recorded boundary, without final-screen claims."""

from dataclasses import dataclass
import math
import struct
from typing import Callable, Collection, Sequence

from vg.core.native_query import ActorIssue, GameTime, RecordTime, actor_issues, select_native_query


@dataclass(frozen=True, slots=True)
class NativeGoldPlayer:
    entity_id: int
    gold_balance: float
    net_worth: float


@dataclass(frozen=True, slots=True)
class NativeGoldResult:
    valid: bool
    status: str
    reason: str
    players: tuple[NativeGoldPlayer, ...] = ()
    first_game_time: float | None = None
    last_game_time: float | None = None
    as_of_game_time: float | None = None
    requested_game_time: float | None = None
    applied_game_time: float | None = None
    record_boundary: tuple[int, int] | None = None


@dataclass(frozen=True, slots=True)
class PartialNativeGoldResult(NativeGoldResult):
    """Extra diagnostics only for opt-in partial state queries."""
    actor_issues: tuple[ActorIssue, ...] = ()


def _float32(value: float) -> float:
    try:
        rounded = struct.unpack('>f', struct.pack('>f', value))[0]
    except OverflowError as exc:
        raise ValueError('native float32 resource overflow') from exc
    if not math.isfinite(rounded):
        raise ValueError('nonfinite native resource value')
    return rounded


def read_native_gold(
    frames: Sequence[tuple[int, bytes]],
    player_ids: Collection[int],
    cutoff: GameTime | RecordTime | None = None,
    *,
    allow_partial: bool = False,
    on_change: Callable[[int, int, NativeGoldPlayer], None] | None = None,
    on_net_worth: Callable[[int, float, float], None] | None = None,
    on_worth_checkpoint: Callable[[int, float, float, float | None], None] | None = None,
) -> NativeGoldResult:
    """Restore resource 6 balance and resource 7 net worth at a recorded boundary.

    Full-input framing and clocks must be supported. Only the first actor spawn
    supplies a baseline; repeated spawns cannot clear prior semantic failures.
    Updates cannot create a missing baseline. Native positive resource-6 ADD also credits resource 7, while
    resource-6 SET and debits leave resource 7 unchanged. Each store rounds to
    float32. These values do not reconstruct the cached final-screen display.
    With allow_partial, an audited boundary can retain independent actors
    alongside explicit issues. A partial result still has valid=False.

    on_change receives (section, record offset, state) for the baseline and
    changes to either resource, including debits that leave worth alone.
    Discard rows for actors absent from the result.

    on_net_worth receives the actor, record time and float32 value at the
    baseline and each change. Discard estimates for any actor that later
    fails validation. The returned resource values are unchanged.

    on_worth_checkpoint receives actor, record time, accumulated worth and
    repeated snapshot worth (None if unusable) in record order. Repeated
    snapshots are comparison points only. Discard these checks for any
    actor that does not survive validation.
    """
    query = select_native_query(frames, cutoff)
    audit = query.audit

    def invalid(status: str, reason: str) -> NativeGoldResult:
        return NativeGoldResult(False, status, reason,
                                first_game_time=audit.first_game_time,
                                last_game_time=audit.last_game_time,
                                requested_game_time=query.requested_game_time)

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
    wanted = set(ids)
    states: dict[int, tuple[float, float]] = {}
    problems: dict[int, str] = {}
    # Only a provable first spawn can seed state. An unsupported lifetime
    # boundary also closes that opportunity, even before any values exist.
    baseline_closed: set[int] = set()
    destroyed: set[int] = set()
    for section, record in query.records():
        if record.opcode not in (0x03f2, 0x03f3, 0x041d, 0x040b):
            continue
        payload = record.payload
        ref_offset = 8 if record.opcode in (0x03f2, 0x03f3) else 0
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
        previous = states.get(entity)
        checkpoint = None
        try:
            if record.opcode == 0x040b:
                destroyed.add(entity)
                problems[entity] = f'{location}: actor destruction requested; native cleanup boundary unobserved'
                continue
            if entity in destroyed:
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
                    if (on_worth_checkpoint is not None and previous is not None
                            and entity not in problems and struct.unpack_from('>I', payload, 326)[0] == 0):
                        seen = struct.unpack_from('>f', payload, 290)[0]
                        checkpoint = (previous[1], seen if math.isfinite(seen) and seen >= 0 else None)
                    continue
                baseline_closed.add(entity)
                if struct.unpack_from('>I', payload, 326)[0] != 0:
                    continue
                balance, worth = struct.unpack_from('>ff', payload, 286)
                if any(not math.isfinite(value) or value < 0 for value in (balance, worth)):
                    raise ValueError('snapshot resources must be finite and nonnegative')
                states[entity] = (balance, worth)
                problems.pop(entity, None)
                continue
            if len(payload) <= 8:
                raise ValueError('short resource payload lacks index')
            index = payload[8]
            if index not in (6, 7):
                continue
            if record.content_length != 16:
                raise ValueError(f'unsupported resource content length {record.content_length}')
            value = struct.unpack_from('>f', payload, 4)[0]
            if not math.isfinite(value):
                raise ValueError('nonfinite native resource value')
            if entity not in states:
                continue
            updated = list(states[entity])
            mode = payload[9]
            if mode == 0 and index == 6 and value > 0:
                updated[1] = _float32(updated[1] + value)
            slot = index - 6
            result = updated[slot] + value if mode == 0 else value
            updated[slot] = _float32(max(result, 0.0))
            states[entity] = (updated[0], updated[1])
        except ValueError as exc:
            problems[entity] = f'{location}: {exc}'
        finally:
            # Publish only committed changes. A consumer error must propagate
            # separately from malformed replay data.
            if checkpoint is not None and on_worth_checkpoint is not None:
                on_worth_checkpoint(entity, record.timestamp, *checkpoint)
            if on_change is not None and entity not in problems:
                current = states.get(entity)
                if current is not None and current != previous:
                    on_change(section, record.offset, NativeGoldPlayer(entity, *current))
            if on_net_worth is not None:
                current = states.get(entity)
                if current is not None and (previous is None or current[1] != previous[1]):
                    on_net_worth(entity, record.timestamp, current[1])
    if allow_partial and (problems or len(states) != len(ids)):
        issues = actor_issues(ids, states, problems)
        players = tuple(NativeGoldPlayer(actor, *states[actor]) for actor in ids
                        if actor in states and actor not in problems)
        return PartialNativeGoldResult(
            False, 'partial', 'one or more actors lack supported resources',
            players, audit.first_game_time, audit.last_game_time, query.as_of_game_time,
            query.requested_game_time, query.applied_game_time, query.record_boundary, issues,
        )
    if problems:
        return invalid('unsupported_state', '; '.join(problems[entity] for entity in sorted(problems)))
    missing = [entity for entity in ids if entity not in states]
    if missing:
        return invalid('missing_baseline', f'no applicable native baseline for actors {missing}')
    players = tuple(NativeGoldPlayer(entity, *states[entity]) for entity in ids)
    return NativeGoldResult(True, 'accepted', 'native state observed; match completion not asserted',
                            players, audit.first_game_time, audit.last_game_time, query.as_of_game_time,
                            query.requested_game_time, query.applied_game_time, query.record_boundary)
