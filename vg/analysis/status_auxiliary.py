"""Two unnamed binary32 candidates. No unit, position or effect inferred."""
import math
import struct


def _ordinary(x):
    return 1e-6 <= abs(x) <= 1e5


def observe(section, seq, record, counts):
    p = record.payload
    if record.opcode != 0x043f or len(p) not in (34, 38):
        return
    tag = str(len(p)) + '.'
    pair = struct.unpack_from('>ff', p, 18)
    section.auxiliary[seq] = pair
    counts[tag + 'rows'] += 1
    for slot, value in zip(('18.', '22.'), pair):
        prefix = tag + slot
        if not math.isfinite(value):
            counts[prefix + 'nonfinite'] += 1
        elif value:
            counts[prefix + 'nonzero'] += 1
            counts[prefix + 'ordinary'] += _ordinary(value)
            counts[prefix + 'negative'] += value < 0
    if all(pair) and all(map(math.isfinite, pair)):
        counts[tag + 'pair_nonzero'] += 1
        counts[tag + 'near_unit'] += abs(math.hypot(*pair) - 1) <= 1e-4
        counts[tag + 'both_ordinary'] += all(map(_ordinary, pair))
        counts[tag + 'shift_ordinary'] += all(map(_ordinary, struct.unpack_from('>ff', p, 20)))


def compare(old, now, span, repeat, counts):
    if span.width == 22:
        return
    prior = old.auxiliary[span.seq]
    observed = now.auxiliary[repeat.seq]
    tag = str(span.width) + '.'
    for j, value in enumerate(prior):
        if not value or not math.isfinite(value):
            continue
        prefix = tag + ('22.' if j else '18.')
        if not all(map(math.isfinite, observed)):
            counts[prefix + 'nz_unavailable'] += 1
            continue
        # A finite nonzero binary32 has a unique bit pattern.
        counts[prefix + 'nz_checks'] += 1
        counts[prefix + 'nz_equal'] += value == observed[j]
        counts[prefix + 'nz_swapped'] += value == observed[1 - j]
