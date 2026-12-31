"""Optional, section-local 0422/30 comparisons over an audited record prefix."""
from vg.core.native_query import AuditedFrames
from .record_links import _RESERVED, _word

_WIDTHS = {0x03f2: (122, 126), 0x03f3: (746, 750), 0x040b: (6,),
           0x0422: (24, 30), 0x0452: (6,)}


def _hold(reason):
    return dict(status='withheld', reason=reason, rows=None)


def pair_rows(frames: AuditedFrames, registration: int, *, through: int | None = None):
    """Find every later 0422/30 with +4 equal to a 03f2/126 (433) +8.

    Addresses are zero-based global ledger rows. The optional inclusive cap
    cannot extend the audited selection. Only the selected registration's
    section is linked. Rows are observations, even when two keys or byte
    pairs coincide. No entity, position, lifetime or role is inferred for
    the earlier pair of words. Equality of +0 or +8..15 points only to the
    first equal words in these rows. Lag is in record seconds. The query
    retains late comparisons too and makes no claim about missing events.
    """
    if type(registration) is not int or registration < 0:
        raise ValueError('invalid registration row')
    if through is not None and (type(through) is not int or through < registration):
        raise ValueError('invalid inclusive upper bound')
    query = frames.query
    if not query.valid:
        return _hold(query.status)
    if query.frames[0].number != 0:
        return _hold('missing_start')

    section = previous = origin = ref = None
    seen = set()
    rows, keys, pairs = [], {}, {}

    def finish(stop):
        if origin is None:
            return _hold('registration_outside_prefix')
        return dict(status='observed' if rows else 'unobserved', stop=stop,
                    section=section, registration=registration, rows=rows)

    for seq, (number, row) in enumerate(query.records()):
        if number != section:
            if origin is not None:
                return finish('section_end')
            section = number
            seen.clear()
        if previous is not None and row.timestamp - previous > 5:
            return _hold('record_gap')
        previous = row.timestamp
        op, p = row.opcode, row.payload
        if op in _WIDTHS and len(p) not in _WIDTHS[op]:
            return _hold('unsupported_width')
        if op == 0x0452:
            return finish('boundary')
        if seq == registration:
            if (op, len(p)) != (0x03f2, 126) or _word(p) != 433:
                return _hold('unsupported_registration')
            ref = _word(p, 8)
            if ref in _RESERVED or ref in seen:
                return _hold('ambiguous_registration')
            origin = row
        elif op in (0x03f2, 0x03f3, 0x040b):
            actor = _word(p, 0 if op == 0x040b else 8)
            if origin is None:
                seen.add(actor)
            elif actor == ref:
                return finish('remove_request' if op == 0x040b else 'redeclaration')
        elif (origin is not None and op == 0x0422 and len(p) == 30 and _word(p, 4) == ref):
            # Never require equality to admit a row: retain contrary values.
            # The two registration words are noncontiguous. Compare their
            # bits, not float equality (in particular +0.0 and -0.0).
            src = origin.payload
            key, prior = _word(p), bytes(p[8:16])
            rows.append(dict(seq=seq, offset=row.offset, lag=row.timestamp - origin.timestamp,
                             new_words_match=p[16:20] == src[12:16] and p[20:24] == src[20:24],
                             same_key_as=keys.get(key), same_prior_words_as=pairs.get(prior)))
            keys.setdefault(key, seq)
            pairs.setdefault(prior, seq)
        if seq == through:
            return finish('prefix')
    return finish('selection_end')
