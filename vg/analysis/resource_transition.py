"""Numeric forecasts between two direct roster headers, independent of the HUD.

The forecast API has no target argument. The caller must finish scoring before
passing a later header to History.update. No history crosses a player or file.
"""
from dataclasses import dataclass
from itertools import groupby
import math
import struct

from vg.analysis.resource_two import read_seed
from vg.core.native_gold import _float32 as f32


@dataclass(frozen=True)
class Header:
    value: float
    base: float
    bonus: float
    level: int
    active: bool

    @classmethod
    def read(cls, payload):
        seed = read_seed(payload)
        if not seed:
            return None
        value, _, active = seed
        base, bonus = struct.unpack_from('>ff', payload, 126)
        level, = struct.unpack_from('>f', payload, 294)
        if base < 0 or not level.is_integer() or not 1 <= level <= 12:
            return None
        return cls(value, base, bonus, int(level), active)


@dataclass(frozen=True)
class Change:
    seq: int
    tick: int
    kind: str
    amount: float = 0.


def read_change(seq, tick, opcode, payload):
    """Only after the existing width, roster and lifetime checks."""
    if opcode == 0x041d and payload[8] == 2:
        if payload[9] == 0:
            return Change(seq, tick, 'write', struct.unpack_from('>f', payload, 4)[0])
    elif opcode == 0x041c and payload[12] in (2, 40):
        if payload[12:15] == b'\x02\x01\x00':
            return Change(seq, tick, 'bonus', struct.unpack_from('>f', payload, 8)[0])
    elif opcode == 0x0434:
        if payload[4:] == struct.pack('>I6x', 1):
            return Change(seq, tick, 'level', 1)
    elif opcode == 0x0430:
        return Change(seq, tick, 'close')
    elif opcode == 0x0432:
        return Change(seq, tick, 'reset')
    else:
        return None
    return Change(seq, tick, 'unsupported')


def _components(seed, rows):
    """Return only words supported even before the first local growth step."""
    level, bonus = seed.level, seed.bonus
    for row in rows:
        if not math.isfinite(row.amount):
            raise ValueError('invalid_operand')
        if row.kind == 'bonus':
            bonus = f32(bonus + row.amount)
        elif row.kind == 'level':
            if row.amount != 1 or level != seed.level or level >= 12:
                raise ValueError('unsupported_level')
            level += 1
        elif row.kind not in ('write', 'close', 'reset'):
            raise ValueError('unsupported_change')
    return level, bonus


class History:
    """Keep the first measured step. A contradiction vetoes future projections."""

    def __init__(self):
        self._clear()

    def _clear(self):
        self.origin = None
        self.first = self.last = None
        self.count = 0
        self.conflict = False

    def base_at(self, level):
        return f32(self.origin.base + f32(self.first * (level - self.origin.level)))

    def update(self, seed, rows, target):
        if seed is None or target is None:
            self._clear()
            return
        try:
            level, bonus = _components(seed, rows)
            if (level, bonus) != (target.level, target.bonus):
                self._clear()
                return
            if level == seed.level:
                if seed.base != target.base:
                    self._clear()
                return
            step = f32(target.base - seed.base)
            if step < 0:
                self._clear()
                return
            if self.origin is None:
                self.origin, self.first = seed, step
            elif self.base_at(level) != target.base:
                self.conflict = True
            self.last = step
            self.count += 1
        except ValueError:
            self._clear()


def _order(rows, path):
    """Only the controls change order. Group by this player's filtered lane."""
    if path not in ('tick_first', 'tick_last', 'net_bonus', 'reverse_bonus'):
        yield from rows
        return
    for _, group in groupby(rows, key=lambda r: r.tick):
        if path in ('tick_first', 'tick_last'):
            yield from sorted(group, key=lambda r: r.kind in ('level', 'bonus'),
                              reverse=path == 'tick_first')
            continue
        for bonus, run in groupby(group, key=lambda r: r.kind == 'bonus'):
            if not bonus:
                yield from run
            elif path == 'reverse_bonus':
                yield from reversed(list(run))
            else:
                first = next(run)
                net = first.amount
                for row in run:
                    net = f32(net + row.amount)
                yield Change(first.seq, first.tick, 'bonus', net)


def _resize(value, cap, new_cap, path, active):
    if new_cap <= 0:
        raise ValueError('invalid_limit')
    delta = f32(new_cap - cap)
    if path == 'hold' or (path == 'closed_hold' and not active):
        return value
    if path == 'absolute':
        return f32(value + delta)
    if path == 'refill':
        return new_cap
    if path == 'symmetric' or delta > 0:
        if path == 'multiply_first':
            gain = f32(f32(value * delta) / cap)
        else:
            gain = f32(f32(value / cap) * delta)
        return f32(value + gain)
    return value


def _replay(seed, rows, new_base, path, trace=None):
    value, base, bonus, active = seed.value, seed.base, seed.bonus, seed.active
    cap = f32(base + bonus)
    for row in _order(rows, path):
        before = (value, cap, active)
        if row.kind in ('level', 'bonus'):
            if row.kind == 'level':
                base = new_base
            else:
                bonus = f32(bonus + row.amount)
            next_cap = f32(base + bonus)
            value = _resize(value, cap, next_cap, path, active)
            cap = next_cap
        elif row.kind == 'close':
            active = False
        elif row.kind == 'reset':
            active, value = True, cap
        elif row.kind == 'write' and active:
            value = f32(value + row.amount)
        value = max(0., min(cap, value))
        if trace is not None:
            trace.append(dict(before=before, after=(value, cap, active)))
    return value


CONTROLS = ('hold', 'absolute', 'refill', 'symmetric', 'multiply_first', 'closed_hold',
            'tick_first', 'tick_last', 'net_bonus', 'reverse_bonus', 'last_step', 'two_steps')
FIELDS = ('level', 'base', 'bonus', 'limit', 'value')


def predict(seed, rows, history, *, trace=None):
    """Predict at the end of the old section. No target, time offset or best-of."""
    if any(a.seq >= b.seq or a.tick > b.tick for a, b in zip(rows, rows[1:])):
        raise ValueError('out of order')
    fields = dict.fromkeys(FIELDS)
    controls = dict.fromkeys(CONTROLS)
    result = dict(reason=None, steps=history.count, predicted=fields, controls=controls)
    if seed is None:
        return dict(result, reason='unsupported_header')
    try:
        level, bonus = _components(seed, rows)
        fields.update(level=level, bonus=bonus)
        advancing = level != seed.level
        if advancing and not history.count:
            return dict(result, reason='no_previous_step')
        if advancing and history.conflict:
            result['reason'] = 'step_conflict'
        else:
            base = history.base_at(level) if advancing else seed.base
            limit = f32(base + bonus)
            value = _replay(seed, rows, base, 'ordered', trace)
            fields.update(base=base, limit=limit, value=value)
    except ValueError as exc:
        reason = str(exc) if str(exc) in ('invalid_operand', 'invalid_limit',
                                           'unsupported_level', 'unsupported_change') else 'arithmetic'
        return dict(result, reason=reason)
    for name in CONTROLS:
        try:
            if name == 'last_step' and advancing:
                candidate = f32(seed.base + history.last)
            elif fields['base'] is None or (name == 'two_steps' and advancing and history.count < 2):
                continue
            else:
                candidate = fields['base']
            controls[name] = _replay(seed, rows, candidate, name)
        except ValueError:
            # A failing control stays in its denominator and cannot veto a forecast.
            continue
    return result
