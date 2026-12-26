"""Strict, conditional HUD-second probes over an existing offline inspection.

An integer readout is a hypothesis about a projected second, never evidence
that the replay cursor, renderer or client used this clock.
"""

from array import array
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from operator import itemgetter

from vg.core.recorded_mode import nominal_layout, recorded_game_mode
from .timeline_checks import MAX_GAP_SECONDS


FIELDS = ('kills', 'deaths', 'assists', 'minion_kills', 'gold_balance')
CONTEXTS = ('unknown', 'sequential-1x', 'sequential-5x', 'post-seek')
_MAX_SECOND = 2**31 - 1
_VISIBLE = itemgetter(0)


def validate_second(seconds):
    if type(seconds) is not int or not 0 <= seconds <= _MAX_SECOND:
        raise ValueError('expected a nonnegative 31-bit HUD second')
    return seconds


def _teams(view):
    modes = {recorded_game_mode((view.book.record(n),)) for n in view.select(opcodes=(0x046f,))}
    size, _ = nominal_layout(next(iter(modes)) if len(modes) == 1 else None)
    counts = Counter(p['team'] for p in view.state.profiles)
    if not size or not view.state.roster_valid or counts != {1: size, 2: size}:
        return None
    return {p['key']: p['team'] for p in view.state.profiles}


def _offset(anchor):
    record, game = anchor
    return game - record


class HudClock:
    """Index repeated interval queries without sorting the recording by time."""

    def __init__(self, view):
        self.view = view
        self.book = book = view.book
        self.teams = _teams(view) if book.mapped else None
        self.blockers = [name for name, invalid in (
            ('framing', book.issues), ('missing_sections', book.missing),
            ('unmapped', not book.mapped), ('unresolved_roster', not self.teams),
        ) if invalid]
        self._high = array('d')
        self._barriers = {}
        if self.blockers:
            return
        spans = defaultdict(list)
        prev = None
        for tick in range(book.tick_count):
            row = book.position(book.tick_bounds(tick)[0])
            now = row.projected_time
            self._high.append(max(now, self._high[-1]) if self._high else now)
            if prev is not None:
                then = prev.projected_time
                edge = min(then, now), max(then, now)
                if now < then:
                    spans['projection_reversal'].append(edge)
                if row.record_time - prev.record_time > MAX_GAP_SECONDS:
                    spans['record_gap'].append(edge)
                if now - then > MAX_GAP_SECONDS:
                    spans['projection_jump'].append(edge)
                if prev.section != row.section:
                    old, new = (book.sections[b.section].anchor for b in (prev, row))
                    if _offset(old) != _offset(new):
                        spans['offset_change'].append(edge)
            prev = row
        for key, intervals in spans.items():
            starts, stops = zip(*intervals)
            self._barriers[key] = sorted(starts), sorted(stops)

    def span_barriers(self, second, upper):
        # Closed hazard spans touching [second, upper). This also catches a
        # reversal wholly inside a span despite two valid endpoint cuts.
        return [reason for reason, (starts, stops) in self._barriers.items()
                if bisect_left(starts, upper) > bisect_left(stops, second)]

    def _probe(self, second):
        if self.blockers:
            return self.blockers[:], None
        upper = second + 1
        reasons = self.span_barriers(second, upper)
        if self._high[0] > second or self._high[-1] < upper:
            reasons.append('outside_coverage')
        if reasons:
            return reasons, None

        # Prefix maxima are monotone. Once all crossings have been excluded,
        # these identify the actual wire-order cuts, including equal stamps.
        first = bisect_left(self._high, second)
        left = bisect_right(self._high, second) - 1
        following = bisect_left(self._high, upper)
        if first == following:
            return ['no_tick'], None
        return [], (first, left, following)

    def _position(self, seq):
        p = self.book.position(seq)
        return dict(section=p.section, tick=p.tick, seq=seq, tie=p.tie,
                    record_time=p.record_time, projected_time=p.projected_time,
                    anchor=list(self.book.sections[p.section].anchor))

    def _cell(self, column, first, left, last, floor):
        # The start is the inclusive prefix <= second. In addition, expose
        # every write *at* the left edge and the immediately preceding state.
        at = bisect_right(column, left, key=_VISIBLE)
        if not at or column[at - 1][1] < floor:
            return dict(status='unavailable', stable_value=None)
        _, source, value, op, _ = column[at - 1]
        lo = bisect_left(column, first, key=_VISIBLE) if first <= left else at
        stop = bisect_right(column, last, key=_VISIBLE)
        before = column[lo - 1][2] if lo and column[lo - 1][1] >= floor else None
        previous = before
        stamp = None
        same = False
        edge = changes = 0
        for visible, _, current, _, _ in column[lo:stop]:
            if previous is not None and current != previous:
                now = self.book.position(visible).record_time
                same |= now == stamp
                stamp = now
                if visible <= left:
                    edge += 1
                else:
                    changes += 1
            previous = current
        end = column[stop - 1][2]
        baseline = first <= left and before is None
        status = 'changed' if changes else 'left_edge' if edge or baseline else 'stable'
        return dict(status=status, stable_value=value if status == 'stable' else None,
                    start=value, end=end, source_seq=source, source_op=op,
                    before_left=before if first <= left else None,
                    left_changes=edge, left_baseline=baseline,
                    writes=stop - at, changes=changes, same_time_correction=same,
                    endpoint_blind=bool(changes and value == end))

    def window(self, second, *, context='unknown', playhead_second=None):
        """Conditional recorded state only, with no matching or clock correction."""
        validate_second(second)
        if context not in CONTEXTS:
            raise ValueError('unknown playback context')
        if playhead_second is not None:
            validate_second(playhead_second)
        reasons, cuts = self._probe(second)
        result = dict(hud_second=second, playhead_second=playhead_second,
                      context=context, can_score_capture=False, reasons=reasons)
        if reasons:
            return dict(result, status='withheld')

        first, left, following = cuts
        begin = self.book.tick_bounds(first)[0]
        a = self.book.tick_bounds(left)[1] - 1
        b = self.book.tick_bounds(following)[0] - 1
        gap = bisect_right(self.book.gaps, a)
        floor = self.book.gaps[gap - 1] if gap else 0
        fields = {}
        history = self.view.state.fields
        for key in self.teams:
            columns = history.columns.get(key, {})
            fields[key] = {}
            for f in FIELDS:
                # A divergent checkpoint cannot establish which branch the
                # renderer used. Quarantine this field from that row onwards.
                if history.first_conflict.get((key, f), b + 1) <= b:
                    cell = dict(status='unavailable', stable_value=None, reason='checkpoint_conflict')
                else:
                    cell = self._cell(columns.get(f, ()), begin, a, b, floor)
                fields[key][f] = cell
        total = []
        for team in (1, 2):
            values = [fields[k]['kills']['stable_value'] for k, side in self.teams.items() if side == team]
            total.append(sum(values) if None not in values else None)
        return dict(result, status='conditional', left=self._position(a), last=self._position(b),
                    following=self._position(b + 1), in_bin_ticks=following - first,
                    fields=fields, team_kills=total)
