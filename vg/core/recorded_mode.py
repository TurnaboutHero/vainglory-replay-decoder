"""Mode metadata from framed anchors, independent of legacy layout defaults."""

import re
from typing import Iterable

from vg.core.vgr_records import VGRRecord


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


def nominal_layout(mode: str | None) -> tuple[int | None, str]:
    """Use recognized mode families only. The roster can have a different size."""
    if mode and mode.startswith('GameMode_5v5_'):
        return 5, 'Sovereign Rise'
    if mode in ('GameMode_Blitz', 'GameMode_ARAL') or (
            mode and mode.startswith(('GameMode_HF_', 'GameMode_Blitz_', 'GameMode_Aral_'))):
        return 3, 'Halcyon Fold'
    return None, 'Unknown'
