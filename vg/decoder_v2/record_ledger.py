"""Lossless ordered access to one numbered, in-memory recording.

The wire is authoritative even when the state readers must abstain. A tick
groups adjacent equal float timestamps *within* a section, as in match_timeline.
It is neither a server tick nor a rendered frame. All indices are zero based.
"""

from array import array
from bisect import bisect_left, bisect_right
from collections import Counter
from dataclasses import dataclass
import math
import struct

from vg.core.native_query import AuditedFrames
from vg.core.stat_evidence import frame_scope
from vg.core.vgr_records import VGRRecord, VGRRecordError, iter_records
from .timeline_checks import MAX_GAP_SECONDS, projection_cutoff, valid_number


@dataclass(frozen=True, slots=True)
class Position:
    seq: int
    section: int
    index: int
    offset: int
    length: int
    opcode: int
    payload_length: int
    timestamp_bits: int
    record_time: float
    tick: int
    tie: int
    projected_time: float | None


@dataclass(frozen=True, slots=True)
class Section:
    number: int
    start: int
    stop: int
    size: int
    framed: int
    anchor: tuple[float, float] | None


def _failure(data, offset):
    if len(data) - offset < 8:
        return 'truncated_header'
    time, width = struct.unpack_from('>fI', data, offset)
    if not math.isfinite(time):
        return 'nonfinite_time'
    return 'invalid_width' if width < 2 else 'truncated_body'


class Ledger:
    """Compact random-access index. No sorting, byte resync or opcode gate."""

    def __init__(self, frames: AuditedFrames):
        query = frames.query
        self.clock = query.audit
        self.mapped = query.valid and self.clock.game_time_mapping_valid
        self.scope = frame_scope(frames)
        self.sections: dict[int, Section] = {}
        self.data: dict[int, bytes] = {}
        self.issues = []
        self.missing = []
        self.variants = Counter()
        self.forms = []
        self._offsets = array('Q')
        self._sections = array('Q')
        self._ticks = array('Q')
        self.codes = array('I')  # index into forms, never an opcode
        self.gaps = array('Q')
        self.reversals = 0
        form_ids = {}
        last_section = -1
        previous = previous_game = None
        for ordinal, (number, data) in enumerate(frames):
            if number <= last_section:
                raise ValueError('sections must be unique and ordered')
            if number > last_section + 1:
                self.missing.append((last_section + 1, number - 1))
            last_section = number
            self.data[number] = data
            frame = query.frames[ordinal] if query.valid else None
            anchor = (frame.anchor_record_time, frame.anchor_game_time) if self.mapped else None
            start = len(self)
            end = 0
            try:
                for record in frame.records if frame else iter_records(data):
                    time = record.timestamp
                    if previous is not None and time - previous > MAX_GAP_SECONDS:
                        self.gaps.append(len(self))
                    if record.offset == 0 or previous != time:
                        self._ticks.append(len(self))
                        if self.mapped:
                            game = frame.game_time(time)
                            if previous_game is not None and game < previous_game:
                                self.reversals += 1
                            previous_game = game
                    previous = time
                    form = record.opcode, len(record.payload)
                    if form not in form_ids:
                        form_ids[form] = len(self.forms)
                        self.forms.append(form)
                    self.variants[form] += 1
                    self.codes.append(form_ids[form])
                    self._offsets.append(record.offset)
                    self._sections.append(number)
                    end = record.offset + record.content_length + 8
            except VGRRecordError as exc:
                # Keep the whole undecodable suffix. A plausible nested header
                # is not evidence of synchronization after this offset.
                self.issues.append(dict(section=number, offset=exc.offset, length=len(data) - exc.offset,
                                        reason=_failure(data, exc.offset)))
            if not data:
                self.issues.append(dict(section=number, offset=0, length=0, reason='empty_section'))
            self.sections[number] = Section(number, start, len(self), len(data), end, anchor)
        self.size = sum(s.size for s in self.sections.values())
        self.framed_bytes = sum(s.framed for s in self.sections.values())
        self.unframed = self.size - self.framed_bytes

    def __len__(self):
        return len(self.codes)

    @property
    def tick_count(self):
        return len(self._ticks)

    def tick_bounds(self, tick: int) -> tuple[int, int]:
        """Half-open global record range for a local timeline tick."""
        if not 0 <= tick < self.tick_count:
            raise IndexError('tick out of range')
        stop = self._ticks[tick + 1] if tick + 1 < self.tick_count else len(self)
        return self._ticks[tick], stop

    def as_of(self, seconds, *, projected=False):
        """Last row in a supported inclusive prefix, never a nearest-time guess."""
        if not self.clock.valid or not valid_number(seconds):
            raise ValueError('unavailable clock')
        ticks = []
        for seq in self._ticks:
            row = self.position(seq)
            ticks.append((row.section, row.record_time, row.projected_time if projected else row.record_time))
        status = self.clock.status if projected else 'accepted'
        tick, error = projection_cutoff(dict(status=status, ticks=ticks), seconds)
        if error:
            raise ValueError(error)
        return self.tick_bounds(tick)[1] - 1

    def locate(self, section: int, offset: int) -> int:
        part = self.sections[section]
        n = bisect_left(self._offsets, offset, part.start, part.stop)
        if n == part.stop or self._offsets[n] != offset:
            raise KeyError('not a framed record boundary')
        return n

    def _location(self, seq):
        if not 0 <= seq < len(self):
            raise IndexError('record out of range')
        return self._sections[seq], self._offsets[seq]

    def position(self, seq: int) -> Position:
        number, offset = self._location(seq)
        part = self.sections[number]
        opcode, width = self.forms[self.codes[seq]]
        data = self.data[number]
        time = struct.unpack_from('>f', data, offset)[0]
        bits = struct.unpack_from('>I', data, offset)[0]
        tick = bisect_right(self._ticks, seq) - 1
        game = part.anchor[1] + time - part.anchor[0] if part.anchor else None
        return Position(seq, number, seq - part.start, offset, width + 10, opcode,
                        width, bits, time, tick, seq - self._ticks[tick], game)

    def wire(self, seq: int) -> memoryview:
        number, offset = self._location(seq)
        length = 10 + self.forms[self.codes[seq]][1]
        return memoryview(self.data[number])[offset:offset + length]

    def record(self, seq: int) -> VGRRecord:
        raw = self.wire(seq)
        time, width, opcode = struct.unpack_from('>fIH', raw)
        return VGRRecord(self._offsets[seq], time, width, opcode, raw[10:])

    def tail(self, section: int) -> memoryview:
        return memoryview(self.data[section])[self.sections[section].framed:]
