from dataclasses import dataclass
import math
import re
import struct
from typing import Iterable, Iterator


class VGRRecordError(ValueError):
    def __init__(self, message: str, offset: int):
        self.offset = offset
        super().__init__(f"record at offset {offset}: {message}")


@dataclass(frozen=True)
class VGRRecord:
    offset: int
    timestamp: float
    content_length: int
    opcode: int
    payload: memoryview


def recorded_game_mode(records: Iterable[VGRRecord]) -> str | None:
    """Read the dedicated name field of exactly one well-formed 046f anchor."""
    mode = None
    for record in records:
        if record.opcode != 0x046f:
            continue
        if mode is not None or len(record.payload) != 69:
            return None
        name = bytes(record.payload[:64]).split(b'\0', 1)[0]
        match = re.fullmatch(rb'\*(GameMode_[A-Za-z0-9_]+)\*', name)
        if not match:
            return None
        mode = match.group(1).decode('ascii')
    return mode


def iter_records(data: bytes) -> Iterator[VGRRecord]:
    view = memoryview(data)
    offset = 0
    while offset < len(view):
        remaining = len(view) - offset
        if remaining < 8:
            raise VGRRecordError(
                f"truncated header: need 8 bytes, have {remaining}", offset
            )

        timestamp, content_length = struct.unpack_from(">fI", view, offset)
        if not math.isfinite(timestamp):
            raise VGRRecordError("non-finite timestamp", offset)
        if content_length < 2:
            raise VGRRecordError(
                f"content length {content_length} is smaller than opcode", offset
            )
        if content_length > remaining - 8:
            raise VGRRecordError(
                f"truncated body: declared {content_length} bytes, have {remaining - 8}",
                offset,
            )

        opcode = struct.unpack_from(">H", view, offset + 8)[0]
        end = offset + 8 + content_length
        yield VGRRecord(
            offset=offset,
            timestamp=timestamp,
            content_length=content_length,
            opcode=opcode,
            payload=view[offset + 10 : end],
        )
        offset = end
