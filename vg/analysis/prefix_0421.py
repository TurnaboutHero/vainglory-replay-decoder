"""Opt-in numerical comparisons at one selected record. No ownership or active state."""

from dataclasses import dataclass
from itertools import islice
import struct

from vg.core.native_query import AuditedFrames


# Two observed codewords only. A match of byte +13 alone is insufficient.
_CODES = {bytes.fromhex('40b00000 bf800000'): 272,
          bytes.fromhex('40e00000 bf800000'): 377}
_WIDTHS = {0x03F2: (122, 126), 0x03F3: (746, 750), 0x040B: (6,),
           0x0421: (25, 30), 0x0422: (24, 30), 0x0423: (6,)}
_RESERVED = (0, 0xFFFFFFFF)


@dataclass(frozen=True, slots=True)
class PrefixCheck:
    status: str       # match, conflict, withheld
    reason: str
    definition: int | None = None
    registration: int | None = None
    opening: int | None = None
    same_group: bool | None = None  # registration vs long row
    next_word_equal: bool | None = None  # +20..23, never an identity test


def _same_snapshot(data, prior):
    # Compare the spawn_section identity (definition/skin, actor, tag, side)
    # and the peer word. The 122-byte form cannot supply a missing opening.
    return (data[:12] == prior[:12] and data[112:117] == prior[112:117]
            and data[121] == prior[121])


def _window(frames, index, first, count, short):
    """Earlier records in the opening section and, for a short row, its successor."""
    if short:
        previous = frames[index-1].records
        yield from enumerate(previous, first-len(previous))
    yield from enumerate(islice(frames[index].records, count), first)


def compare_0421(source: AuditedFrames, row: int) -> PrefixCheck:
    """Check one zero-based absolute ordinal within an audited, inclusive prefix.

    A long row needs a unique earlier 03F2/126 in this section. A short row
    compares only to a supported long row in the immediately preceding section.
    Neither a later row nor a second short copy can establish a missing link.
    """
    if type(row) is not int or row < 0:
        raise ValueError('row must be a nonnegative integer')
    query = source.query
    if not query.valid:
        return PrefixCheck('withheld', query.status)
    if query.frames[0].number != 0:
        return PrefixCheck('withheld', 'missing_start')
    first = 0
    for index, frame in enumerate(query.frames):
        if row < first + len(frame.records):
            break
        first += len(frame.records)
    else:
        return PrefixCheck('withheld', 'outside_prefix')
    target = frame.records[row-first]
    if not query.includes(frame, target):
        return PrefixCheck('withheld', 'outside_prefix')
    p = target.payload
    if target.opcode != 0x0421 or len(p) not in _WIDTHS[0x0421]:
        return PrefixCheck('withheld', 'unsupported_row')
    short = len(p) == 25
    if short and (not index or target.timestamp != frame.records[0].timestamp):
        return PrefixCheck('withheld', 'not_next_header')
    key, peer, actor = struct.unpack_from('>III', p)
    if any(v in _RESERVED for v in (key, peer, actor)) or peer == actor:
        return PrefixCheck('withheld', 'unsupported_reference')
    code = _CODES.get(bytes(p[12:20]))
    if code is None:
        return PrefixCheck('withheld', 'unknown_codeword')

    reg = opening = None
    refreshed = False
    last = None
    for pos, rec in _window(query.frames, index, first, row-first, short):
        op, data = rec.opcode, rec.payload
        if last is not None and rec.timestamp - last > 5:
            return PrefixCheck('withheld', 'gap')
        last = rec.timestamp
        if op == 0x03F1:
            return PrefixCheck('withheld', 'end_request')
        if op not in _WIDTHS:
            continue
        if len(data) not in _WIDTHS[op]:
            return PrefixCheck('withheld', 'unsupported_layout')
        if op in (0x03F2, 0x03F3):
            if data[8:12] != p[8:12]:
                continue
            if short and pos >= first:
                if (reg is None or opening is None or refreshed or op != 0x03F2
                        or len(data) != 122 or not _same_snapshot(data, reg[1].payload)):
                    return PrefixCheck('withheld', 'ambiguous_header')
                refreshed = True
                continue
            if reg is not None:
                return PrefixCheck('withheld', 'ambiguous_registration')
            if op != 0x03F2 or len(data) != 126:
                return PrefixCheck('withheld', 'unsupported_registration')
            reg = pos, rec
        elif op == 0x040B:
            if data[:4] == p[8:12]:
                return PrefixCheck('withheld', 'removal')
        elif data[:4] == p[:4]:
            if op == 0x0423:
                return PrefixCheck('withheld', 'closed_key')
            if not (short and pos < first and op == 0x0421 and len(data) == 30
                    and opening is None):
                return PrefixCheck('withheld', 'ambiguous_key')
            if reg is None:
                return PrefixCheck('withheld', 'missing_registration')
            opening = pos, rec

    if last is not None and target.timestamp - last > 5:
        return PrefixCheck('withheld', 'gap')
    if reg is None:
        return PrefixCheck('withheld', 'missing_registration')
    if not short:
        opening = row, target
    if opening is None:
        return PrefixCheck('withheld', 'missing_long_row')
    start, link = opening
    at, baseline = reg
    same = baseline.timestamp == link.timestamp
    if link.payload[:20] != p[:20]:
        return PrefixCheck('conflict', 'different_prefix', None, at, start, same)
    definition = struct.unpack_from('>I', baseline.payload)[0]
    if definition not in _CODES.values():
        return PrefixCheck('withheld', 'unknown_definition')
    if code != definition or p[4:8] != baseline.payload[112:116]:
        return PrefixCheck('conflict', 'registration_disagrees', None, at, start, same)
    return PrefixCheck('match', 'prefix' if short else 'registration', definition,
                       at, start, same,
                       link.payload[20:24] == p[20:24] if short else None)
