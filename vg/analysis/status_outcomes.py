"""Paired checks. Where the additional hypothesis abstains, keep the v5 score."""
import math

from .status_projections import TOLERANCE


def _paired(c, prefix, before, after):
    c[prefix + '.before'] += before
    c[prefix + '.after'] += after
    c[prefix + '.helped'] += after and not before
    c[prefix + '.hurt'] += before and not after


def _bin(x, precision, lower):
    return math.ldexp(1., max(math.frexp(abs(x))[1] - precision, lower))


def _outside_bins(p, stamp, value):
    # Generous diagnostic bound: a whole representable step at both
    # binary16 values and both binary32 stamps. No offset correction.
    bound = (_bin(value, 11, -24) + _bin(p.source.timer, 11, -24)
             + _bin(stamp, 24, -149) + _bin(p.source.stamp, 24, -149))
    return abs(value - p.v5) > bound


def time_check(c, p, stamp, repeat, header_issue, retain):
    c['suffix.' + (p.reason or 'ordered')] += 1
    before = after = value = None
    if repeat and math.isfinite(repeat.timer):
        value = repeat.timer
        before = abs(value - p.v5) <= TOLERANCE
        after = abs(value - p.estimate) <= TOLERANCE
        c['time.checks'] += 1
        _paired(c, 'time', before, after)
        _paired(c, 'whole_section', before, before if p.prior_tie else after)
        if p.prior_tie and p.candidate:
            c['time.prefix_only'] += 1
            _paired(c, 'prefix_only', before, after)
        if not before:
            c['time.low' if value > p.v5 else 'time.high'] += 1
            c['time.outside_bins'] += _outside_bins(p, stamp, value)
            c['miss.' + (p.reason or 'ordered')] += 1
        if not after:
            c['after.low' if value > p.estimate else 'after.high'] += 1
            if before:
                c['hurt.low' if value > p.estimate else 'hurt.high'] += 1
        if p.candidate:
            c['time.proposed'] += 1
            _paired(c, 'candidate', before, after)
            if not header_issue:
                c['time.uncontested'] += 1
                _paired(c, 'uncontested', before, after)
        c['control.initial'] += abs(value - (p.first.timer - (stamp - p.first.stamp))) <= TOLERANCE
        c['control.hold'] += abs(value - p.source.timer) <= TOLERANCE
        c['control.previous'] += abs(value - (p.source.timer - (p.previous - p.source.stamp))) <= TOLERANCE
        for name, s in (('owner', p.owner.latest), ('peer', p.peer), ('kind', p.kind)):
            if not 0 < s.timer < math.inf:
                c['control.' + name + '_missing'] += 1
                continue
            ok = abs(value - (s.timer - (stamp - s.stamp))) <= TOLERANCE
            _paired(c, 'control.' + name, before, ok)
    if retain:
        raw = p.owner.latest
        wire = raw.timer - (stamp - raw.stamp) if 0 < raw.timer < math.inf else None
        return dict(prior_tie=p.prior_tie, wire_estimate=wire,
                    candidate=p.candidate.seq if p.candidate else None, reason=p.reason,
                    v5=p.v5, estimate=p.estimate, observed=value, before=before, after=after,
                    header_issue=header_issue)


def key_check(c, p, observed, header_issue, retain):
    """observed is [(old ordinal or None for a new key, header ordinal), ...]."""
    fst, last = p.first.seq, p.source.seq
    original = fst if p.v5 > 0 else None
    latest = last if p.v5 > 0 else None
    chain = p.owner
    chosen = chain.forecast(p.first)
    narrow = p.narrow.forecast(p.first)
    reason = chain.reason or header_issue or ('edge' if chain.edge else None)

    def exact(pred):
        if pred is None:
            return not observed
        return len(observed) == 1 and observed[0][0] == pred

    present = any(a == fst for a, _ in observed)
    if not observed:
        kind = 'absent'
    elif len(observed) > 1:
        kind = 'multiple'
    else:
        match = observed[0][0]
        kind = 'first' if present else 'last' if match == last else 'outside' if match is None else 'middle'
    c['seen.' + kind] += 1
    if header_issue:
        c['header.' + header_issue] += 1
    c['key.last'] += exact(latest)
    if not p.narrow.reason:
        c['narrow.checks'] += 1
        _paired(c, 'narrow', exact(original), exact(narrow))
    if not chain.reason:
        c['owner.checks'] += 1
        _paired(c, 'owner', exact(original), exact(chosen))
        c['owner.edge'] += chain.edge
        c['owner.longest'] += exact(chain.long_forecast(p.first))
    before = exact(original)
    if reason:
        c['held.' + reason] += 1
    else:
        c['key.strict'] += 1
        _paired(c, 'strict', before, exact(chosen))
        c['strict.last'] += exact(latest)
        c['strict.narrow'] += exact(narrow)
        c['strict.longest'] += exact(chain.long_forecast(p.first))
        c['strict.switch'] += bool(chain.switches)
        c['strict.peer_change'] += chain.current.peer != p.first.peer
        c['strict.middle'] += chosen is not None and chosen not in (fst, last)
        if before and not exact(chosen):
            move = 'absent' if chosen is None else 'first' if chosen == fst else 'last' if chosen == last else 'middle'
            c['hurt.' + kind + '_to_' + move] += 1

    effective = original if reason else chosen
    _paired(c, 'key', before, exact(effective))
    _paired(c, 'presence', (original == fst) == present, (effective == fst) == present)
    c['presence.fp'] += effective == fst and not present
    c['presence.fn'] += effective != fst and present
    if retain:
        return dict(v5=original, narrow=narrow, selected=chain.current.seq if chain.current else None,
                    prior=chain.before.seq if chain.before else None, switches=chain.switches,
                    margin=chain.margin, edge=chain.edge, reason=reason,
                    proposal=chosen if not reason else None,
                    observed=[s for _, s in observed], seen=kind,
                    before=before, after=None if reason else exact(chosen))
