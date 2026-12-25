"""Read-only logical sections in a *single* multi-anchor recording.

Only a framed, repeated roster + descriptor + clock chain qualifies. Never
resynchronize in a payload, concatenate files or infer that a match finished.
The normal native query must still audit the resulting frames.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
import struct

from vg.core.recorded_mode import nominal_layout, recorded_game_mode
from vg.core.vgr_records import iter_records


class PackedError(ValueError):
    """Fixed diagnostics without recording metadata or paths."""


@dataclass(frozen=True)
class PackedSections:
    section_offsets: tuple[int, ...]
    mode: str
    end_requests: int

    def split(self, data: bytes) -> tuple[tuple[int, bytes], ...]:
        ends = (*self.section_offsets[1:], len(data))
        return tuple((n, data[start:ends[n]]) for n, start in enumerate(self.section_offsets))


def _member(payload):
    actor, definition, skin = struct.unpack_from('>III', payload, 160)
    side = payload[210] & 15
    if actor in (0, 0xffffffff) or side not in (1, 2):
        raise PackedError('unsupported member')
    return actor, (definition, skin, side, bytes(payload[:64]).split(b'\0', 1)[0])


def scan_packed(data: bytes, *, gap_limit: float) -> PackedSections:
    """Require a complete chain from initialization, including every hero baseline."""
    starts = []
    baseline = {}
    mode = None
    last = anchor_time = previous_anchor = game = end = None
    members, heroes = {}, set()
    phase = 'start'
    confirmed = set()

    def complete():
        if phase != 'body' or heroes != baseline.keys() or confirmed != baseline.keys():
            raise PackedError('incomplete header or snapshot')

    for r in iter_records(data):
        t, op, p = r.timestamp, r.opcode, r.payload
        size = len(p)
        if last is not None and not 0 <= t - last <= gap_limit:
            raise PackedError('clock discontinuity')
        if end is not None and t != end:
            raise PackedError('time changed after end request')
        last = t
        if op == 0x03ee and size == 216:
            if phase != 'roster':
                if starts:
                    complete()
                if end is not None or (starts and t <= anchor_time) or (not starts and t != 0):
                    raise PackedError('invalid section start')
                starts.append(r.offset)
                anchor_time = t
                members, heroes, phase = {}, set(), 'roster'
            actor, member = _member(p)
            if t != anchor_time or actor in members or len(members) == 10:
                raise PackedError('invalid roster row')
            members[actor] = member
            continue
        if phase == 'roster':
            if (op, size, t) != (0x03e9, 101, anchor_time):
                raise PackedError('missing header descriptor')
            phase = 'anchor'
            continue
        if phase == 'anchor':
            current = recorded_game_mode((r,))
            slots, _ = nominal_layout(current)
            if (t != anchor_time or not slots or len(members) != slots * 2
                    or sum(m[2] == 1 for m in members.values()) != slots):
                raise PackedError('unsupported mode or roster')
            clock = struct.unpack_from('>f', p, 64)[0]
            if (not math.isfinite(clock) or clock < 0
                    or game is not None and not 0 <= clock - game <= t - previous_anchor + gap_limit):
                raise PackedError('invalid game anchor')
            if len(starts) == 1:
                mode, baseline = current, members
                phase = 'init'
            else:
                if mode != current or baseline != members:
                    raise PackedError('changed roster or mode')
                phase = 'snapshot'
            game, previous_anchor = clock, t
            continue
        if phase == 'init':
            if (op, size, t) != (0x0470, 1, anchor_time):
                raise PackedError('missing initialization')
            phase = 'body'
            continue
        if phase == 'snapshot':
            if (op, size, t) != (0x03f3, 746, anchor_time):
                raise PackedError('missing opening snapshot')
            phase = 'body'
        # 0470 also occurs inside a section. It never starts one.
        if phase != 'body' or op in (0x03e9, 0x046f):
            raise PackedError('unexpected header')
        if op == 0x03ee:
            if len(starts) != 1 or size != 222:
                raise PackedError('unexpected roster')
            actor, member = _member(p)
            # The initial roster can omit the name. Only fill an empty
            # label at confirmation, after matching all three numeric fields.
            if baseline.get(actor) == (*member[:3], b''):
                baseline[actor] = member
            if actor in confirmed or baseline.get(actor) != member:
                raise PackedError('inconsistent initialization')
            confirmed.add(actor)
        elif op == 0x03f3:
            if size != (750 if len(starts) == 1 else 746) or (len(starts) > 1 and t != anchor_time):
                raise PackedError('unexpected hero layout')
            definition, skin, actor = struct.unpack_from('>III', p)
            if actor in heroes or baseline.get(actor, ())[:2] != (definition, skin):
                raise PackedError('conflicting hero snapshot')
            heroes.add(actor)
        elif op == 0x03f2:
            if size not in (122, 126) or struct.unpack_from('>I', p, 8)[0] in baseline:
                raise PackedError('unresolved entity layout or identity')
        elif op == 0x03f1:
            complete()
            if size != 6 or end is not None:
                raise PackedError('unsupported end sequence')
            end = t
    if len(starts) < 2:
        raise PackedError('multiple logical sections required')
    complete()
    return PackedSections(tuple(starts), mode, int(end is not None))
