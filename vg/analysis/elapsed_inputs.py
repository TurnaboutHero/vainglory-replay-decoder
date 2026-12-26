"""Section-local timer inputs for an offline elapsed check.

A key identifies a numeric channel, never an account or a named ability.
Compare only the next leading tie. Future activity cannot repair that tie.
"""
from collections import Counter
from dataclasses import dataclass
from math import isfinite
from struct import Struct

from .native_event_fields import EXPECTED_CONTENT_LENGTH


_WIDTHS = {0x03f2: (122, 126), 0x03f3: (746, 750), 0x0432: (22,)}
for _op in (0x040b, 0x0430, 0x0428, 0x0429, 0x048a):
    _WIDTHS[_op] = (EXPECTED_CONTENT_LENGTH[_op] - 2,)
_WORD = Struct('>I')
_FLOAT = Struct('>f')
_CHANNEL = Struct('>IIf')


@dataclass(frozen=True, slots=True)
class _Value:
    seq: int
    value: float
    config: bytes


@dataclass(frozen=True, slots=True)
class Pair:
    owner: int
    source: int
    repeat: int
    direct: bool
    elapsed: float
    byte16_changed: bool


class _Inputs:
    def __init__(self):
        self.births = {}
        self.closed = set()
        self.start = {}
        self.edits = {}
        self.invalid = False

    def observe(self, seq, record, leading):
        op, raw = record.opcode, record.payload
        if len(raw) not in _WIDTHS[op]:
            self.invalid = True
            return
        if op in (0x03f2, 0x03f3):
            owner, = _WORD.unpack_from(raw, 8)
            if (owner in self.births or not leading or op != 0x03f3 or len(raw) != 746
                    or owner in (0, 0xffffffff) or raw[15] not in (1, 2)):
                self.closed.add(owner)
            else:
                self.births[owner] = (seq, _WORD.unpack_from(raw)[0], raw[15])
        elif op in (0x048a, 0x0428):
            owner, word, value = _CHANNEL.unpack_from(raw)
            key = owner, word
            if op == 0x048a:
                # A second occurrence, even if equal, invalidates this key.
                self.start[key] = (_Value(seq, value, bytes(raw[12:]))
                                   if leading and key not in self.start else None)
            else:
                self.edits[key] = ((seq, value, raw[12]) if key not in self.edits else None)
        else:
            # Removal/death/respawn or a slot write with unknown key binding.
            self.closed.add(_WORD.unpack_from(raw)[0])

    def identity(self, owner, sample):
        birth = self.births.get(owner)
        if birth and birth[0] < sample.seq and owner not in self.closed:
            return birth[1:]


def timer_forms(book):
    return {i for i, (op, _) in enumerate(book.forms) if op in _WIDTHS}


def read_inputs(book, section, forms, *, header_only=False):
    start = section.start
    _, end = book.tick_bounds(book.position(start).tick)
    inputs = _Inputs()
    for seq in range(start, end if header_only else section.stop):
        if book.codes[seq] in forms:
            inputs.observe(seq, book.record(seq), seq < end)
    return inputs


def _fine(value):
    # Below 2**14, an f32 bin is no wider than 0.977 ms.
    return isfinite(value) and abs(value) < 2**14


def _valid(sample):
    return _fine(sample.value) and _fine(_FLOAT.unpack_from(sample.config)[0])


def _source(book, old, key, first, last):
    initial = old.start.get(key)
    if key in old.edits and not old.edits[key]:
        return 'multiple'
    if key not in old.start:
        return 'no_start'
    if not initial:
        return 'not_unique_start'
    if not _valid(initial):
        return 'start_numeric'
    seq, value = initial.seq, initial.value
    if key in old.edits:
        seq, value, mode = old.edits[key]
        if mode != 1:
            return 'mode'
        if not first < book.position(seq).tick < last:
            return 'edge'
    # Fixed before looking at ANY later timer. Do not use the observed
    # remaining value or a fitted clock to decide if this was a long input.
    if not 11 < value <= 4096:
        return 'outside_source'
    identity = old.identity(key[0], initial)
    if not identity:
        return 'source_life'
    return seq, value, initial.config, identity


def _target(new, key, direct, source):
    seq, value, config, identity = source
    if key not in new.start:
        return 'missing'
    observed = new.start[key]
    if not observed:
        return 'duplicate'
    if key in new.edits:
        return 'header_write'
    if new.identity(key[0], observed) != identity:
        return 'target_life'
    if not _valid(observed):
        return 'target_numeric'
    other = observed.config
    changed = config[4] != other[4]
    if config[:4] != other[:4] or config[5:] != other[5:] or (changed and not direct):
        return 'config'
    return Pair(key[0], seq, observed.seq, direct, value - observed.value, changed)


def pairs(book, old, new, first, last):
    """Account once per old channel, including every skipped comparison."""
    held = Counter()
    found = []
    for key in old.start.keys() | old.edits.keys():
        direct = key in old.edits
        kind = 'direct' if direct else 'header'
        source = _source(book, old, key, first, last)
        if isinstance(source, str):
            held[f'{kind}.old.{source}'] += 1
            continue
        result = _target(new, key, direct, source)
        if isinstance(result, str):
            held[f'{kind}.next.{result}'] += 1
        else:
            found.append(result)
    return sorted(found, key=lambda row: row.source), held
