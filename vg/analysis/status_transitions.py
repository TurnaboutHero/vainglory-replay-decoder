"""Optional v6 comparisons, without altering a v5 row or carrying state forward."""
from collections import Counter, defaultdict

from . import status_auxiliary
from .status_forecasts import Forecasts
from .status_outcomes import key_check, time_check
from .status_projections import TOLERANCE


def _header(old, now, blocked):
    """Include outside keys. A first-tick *signal* is not a repeat."""
    found = defaultdict(list)
    issues = dict(blocked)
    n = Counter()
    for key, s in now.keys.items():
        owner = s.owner, s.kind
        if s.width != 34:
            issues.setdefault(owner, 'header_signal')
            continue
        if s.problem or s.op:
            issues.setdefault(owner, 'contested_header')
        n[owner] += 1
        if n[owner] > 1:
            issues.setdefault(owner, 'multiple_headers')
        earlier = old.keys.get(key)
        if earlier and earlier.signature != s.signature:
            issues[owner] = 'header_conflict'
            earlier = None
        found[s.signature].append((earlier.seq if earlier else None, s.seq))
    for a, _, kind in now.contested:
        issues.setdefault((a, kind), 'contested_header')
    return found, issues


class Transitions:
    """Aggregate by old first/last payload width, with optional exact record jumps."""

    def __init__(self, retain, unavailable):
        self.retain, self.unavailable = retain, unavailable
        self.rows = {}
        self.by_width = defaultdict(Counter)
        self.auxiliary = Counter()

    def summary(self):
        totals = Counter()
        for counts in self.by_width.values():
            totals.update(counts)
        return dict(unavailable=self.unavailable, scope='v5_renewal_windows',
                    tolerance=TOLERANCE, counts=dict(totals),
                    by_width={k: dict(v) for k, v in self.by_width.items()},
                    auxiliary=dict(self.auxiliary), effect=None, expiry=None,
                    kill_credit=None, applied_damage=None, position=None)

    def observe(self, section, seq, record):
        status_auxiliary.observe(section, seq, record, self.auxiliary)

    def repeated(self, old, now, span, repeat):
        status_auxiliary.compare(old, now, span, repeat, self.auxiliary)

    def close(self, seq, old, now, previous_stamp, windows, blocked):
        """The new header supplies only the bound stamp and scoring targets."""
        forecasts = Forecasts(old, now.stamp, previous_stamp)
        found, issues = _header(old, now, blocked)
        for span, repeat in windows:
            p = forecasts.choose(span)
            label = str(span.width) + '-' + str(p.source.width)
            c = self.by_width[label]
            c['windows'] += 1
            issue = issues.get((span.owner, span.kind))
            key = key_check(c, p, found.get(span.signature, ()), issue, self.retain)
            timing = time_check(c, p, now.stamp, repeat, issue, self.retain)
            if self.retain:
                self.rows.setdefault(seq, []).append(dict(
                    opening=span.seq, last=p.source.seq, widths=label,
                    repeat=repeat.seq if repeat else None, key=key, timing=timing))
