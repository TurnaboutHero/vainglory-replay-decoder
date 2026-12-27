"""Compare fixed wire projections to the next directly repeated key."""
import math


TOLERANCE = 0.05  # recorded seconds, fixed before replication


def _timer(old, span):
    """Choose exclusively from the old section. Never select by observed value."""
    family = old.groups[span.signature]
    if family[0] is not span:
        return 'other_key'
    if span.signature in old.contested:
        return 'contested'
    if span.marker or span.subtracted:
        return 'marker_or_decrement'
    if not 0 < span.timer < math.inf:
        return 'initial_unavailable'
    if len(family) > 1:
        previous = span
        for signal in family[1:]:
            if (signal.width == 34 or signal.stamp <= previous.stamp or signal.problem
                    or signal.reset or signal.marker or signal.subtracted or span.reset):
                return 'ambiguous_signals'
            previous = signal
        if not 0 < previous.timer < math.inf:
            return 'signal_unavailable'
        # Only the first key will be compared. No other key is treated
        # as a continuation, even when its value is a better fit.
        return 'renewal', previous.seq, previous.stamp, previous.timer
    if span.reset:
        if span.assigned is not None or not 0 < span.reset[2] < math.inf:
            return 'reset_unavailable'
        return 'reset', *span.reset
    return 'single' + str(span.width), span.seq, span.stamp, span.timer


def _quantity(old, span, repeat, result):
    c = old.counts
    if (span.marker or span.reset or span.signature in old.contested
            or len(old.groups[span.signature]) != 1 or span.quantity is None
            or (span.subtracted and span.assigned is not None)):
        c['quantity.withheld'] += 1
        return
    if span.assigned is not None:
        rule, control = 'assign', span.assigned + 1
    elif span.subtracted:
        rule, control = 'subtract', span.quantity - span.last_subtraction
    else:
        c['quantity.plain'] += 1
        c['quantity.plain_equal'] += repeat.quantity == span.quantity
        return
    prefix = 'quantity.' + rule + '.'
    observed = repeat.quantity
    c[prefix + 'checks'] += 1
    c[prefix + 'equal'] += span.estimate == observed
    c[prefix + 'unchanged'] += span.quantity == observed
    c[prefix + 'control_equal'] += control == observed
    c[prefix + 'one_below'] += observed == span.estimate - 1
    if control != span.estimate:
        c[prefix + 'distinct'] += 1
        c[prefix + 'distinct_equal'] += span.estimate == observed
        c[prefix + 'distinct_control_equal'] += control == observed
    if result is not None:
        result['quantity'] = dict(rule=rule, projected=span.estimate, observed=observed,
                                  equal=span.estimate == observed, control_equal=control == observed,
                                  unchanged=span.quantity == observed)


def projections(old, span, stamp, repeat, result):
    """A missing repeat is evaluable only for the header-presence control."""
    c = old.counts
    if repeat:
        _quantity(old, span, repeat, result)
    choice = _timer(old, span)
    if isinstance(choice, str):
        c['timer.skip.' + choice] += 1
        if result is not None:
            result['timer_skip'] = choice
        return
    rule, source, start, value = choice
    prefix = 'timer.' + rule + '.'
    elapsed = stamp - start
    initial = span.timer - (stamp - span.stamp)
    projected = value - elapsed
    present = repeat is not None
    c[prefix + 'presence_checks'] += 1
    c[prefix + 'presence_equal'] += (projected > 0) == present
    c[prefix + 'initial_presence_equal'] += (initial > 0) == present
    c[prefix + 'false_positive'] += projected > 0 and not present
    c[prefix + 'false_negative'] += projected <= 0 and present
    c[prefix + 'present'] += present
    close = initial_close = hold_close = observed = None
    if repeat and math.isfinite(repeat.timer):
        observed = repeat.timer
        close = abs(projected - observed) <= TOLERANCE
        initial_close = abs(initial - observed) <= TOLERANCE
        hold_close = abs(value - observed) <= TOLERANCE
        c[prefix + 'checks'] += 1
        c[prefix + 'close'] += close
        c[prefix + 'initial_close'] += initial_close
        c[prefix + 'hold_close'] += hold_close
        c[prefix + 'nonpositive'] += observed <= 0
        if abs(initial - projected) > 2 * TOLERANCE:
            c[prefix + 'distinct'] += 1
            c[prefix + 'distinct_close'] += close
            c[prefix + 'distinct_initial_close'] += initial_close
    if result is not None:
        result['timer'] = dict(rule=rule, elapsed=elapsed, projected=projected, observed=observed,
                               close=close, initial_close=initial_close, hold_close=hold_close,
                               predict_repeat=projected > 0, **{'from': source})
    return rule
