"""Hypotheses about later snapshot words, never applied combat totals.

All inputs come from exact, finite f32 fields in the calling observer.
No build, item, game clock or player ability tables are assumed.
"""

import math
import struct

from vg.core.native_gold import _float32 as f32


def equal(a, b):
    return struct.pack('>3f', *a) == struct.pack('>3f', *b)


def observed(payload):
    """One supported capacity convention only. Reject other baselines."""
    hp, base, extra, scale, alternate = struct.unpack_from('>5f', payload, 42)
    pool4, mirror, pool5 = struct.unpack_from('>3f', payload, 338)
    cap = f32(base + extra)
    if (not 0 <= hp <= cap or cap <= 0 or scale != 0 or alternate != 0
            or not 0 <= pool4 < math.inf or not 0 <= pool5 < math.inf or pool4 != mirror):
        raise ValueError('unsupported capacity or pools')
    return (hp, pool4, pool5), cap


def impact(state, cap, value, *, split=True):
    """Signed 041e. A no-split control receives exactly the same stream."""
    hp, pool4, pool5 = state
    if not math.isfinite(value):
        raise ValueError('invalid impact operand')
    if hp == 0:
        return state
    if value < 0 and split:
        absorbed = min(pool4, -value)
        value = f32(value + absorbed)
        pool4 = f32(pool4 - absorbed)
        absorbed = min(hp, pool5, f32(-value * .5))
        value = f32(value + absorbed)
        pool5 = f32(pool5 - absorbed)
    return min(cap, max(0., f32(hp + value))), pool4, pool5


def resource(state, cap, index, mode, value):
    """041d direct ADD / nonzero SET is a distinct write path."""
    if not math.isfinite(value) or index not in (0, 4, 5):
        raise ValueError('invalid resource operand')
    if index == 0 and not mode and not state[0]:
        return state
    column = 0 if index == 0 else index - 3
    result = list(state)
    result[column] = max(0., value if mode else f32(result[column] + value))
    if not column:
        result[0] = min(cap, result[0])
    return tuple(result)


def entity_step(initial, value):
    """Reduced nonhero test. No capacity or protection model."""
    if not -math.inf < value < 0:
        raise ValueError('expected finite negative impact')
    return max(0., f32(initial + value))
