"""Optional timing hypothesis for gold labels. Never changes recorded resources."""

from dataclasses import dataclass
import math
import struct

from vg.analysis.final_screen_checks import comparison
from vg.core.display_values import GoldRefreshTracker
from vg.core.native_query import NativeQuery


@dataclass(frozen=True, slots=True)
class DeferredLabel:
    label: str | None = None
    intervals: int | None = None
    open_at_boundary: bool | None = None
    issue: str | None = None


class DeferredGoldRefresh:
    """Test a delayed row refresh between actor die and respawn actions.

    Consume the audited actions alongside the native worth callback. Retain
    one lookahead and bounded state per selected actor. At equal record times
    the last worth and the resulting action state apply together.
    """

    def __init__(self, query: NativeQuery, actors: set[int]):
        self._actions = (r for _, r in query.records() if r.opcode in (0x0430, 0x0432))
        self._next = next(self._actions, None)
        self._counts = dict.fromkeys(actors, 0)
        self._issues: dict[int, str] = {}
        self._paused: set[int] = set()
        self._changed: dict[int, float] = {}
        self._worth: dict[int, float] = {}
        self._refresh = GoldRefreshTracker()
        self._eof = (query.frames[-1].records[-1].timestamp
                     if query.valid and query.cutoff is None else None)

    def _advance(self, through: float) -> None:
        while self._next is not None and self._next.timestamp <= through:
            action = self._next
            self._next = next(self._actions, None)
            pause = action.opcode == 0x0430
            # Only the leading actor reference in these exact layouts is used.
            if len(action.payload) != (14 if pause else 22):
                self._issues.update(dict.fromkeys(self._counts, 'unsupported_action_layout'))
                self._next = None
                return
            actor = struct.unpack_from('>I', action.payload)[0]
            if actor not in self._counts or actor in self._issues:
                continue
            if actor not in self._worth:
                self._issues[actor] = 'action_before_baseline'
            elif self._changed.get(actor) == action.timestamp or pause == (actor in self._paused):
                self._issues[actor] = 'ambiguous_action_order'
            elif pause:
                self._paused.add(actor)
                self._counts[actor] += 1
            else:
                self._paused.remove(actor)
                self._refresh.record(actor, action.timestamp, self._worth[actor])
            self._changed[actor] = action.timestamp

    def record(self, actor: int, timestamp: float, worth: float) -> None:
        if actor in self._counts:
            self._advance(timestamp)
            self._worth[actor] = worth
            if actor not in self._paused:
                self._refresh.record(actor, timestamp, worth)

    def finish(self) -> dict[int, DeferredLabel]:
        """Drain actions after the last credit. Never flush a timed query."""
        self._advance(math.inf)
        if self._eof is not None:
            for actor in self._paused:
                # The same high-water rule applies at the final display.
                self._refresh.record(actor, self._eof, self._worth[actor])
        return {actor: DeferredLabel(issue=self._issues[actor]) if actor in self._issues else
                DeferredLabel(self._refresh.label(actor), count, actor in self._paused)
                for actor, count in self._counts.items()}


def compare_deferred(side: str, players: list[dict], supported: dict,
                     tracker: DeferredGoldRefresh | None) -> dict:
    """Compare the caller's chosen scenario without fitting a side or a label."""
    estimates = tracker.finish() if tracker is not None else {}
    rows = []
    for index, player in enumerate(players):
        if player['screen_side'] != side:
            continue
        actor = player['entity_id_be']
        if actor not in supported:
            estimate = DeferredLabel(issue='unavailable_resource')
        elif actor not in estimates:
            estimate = DeferredLabel(issue='requires_framed_teams_and_queued_end')
        else:
            estimate = estimates[actor]
        rows.append({'player_index': index, 'label': estimate.label,
                     'status': comparison(player['gold']['display'], estimate.label),
                     'intervals': estimate.intervals, 'open_at_eof': estimate.open_at_boundary,
                     'issue': estimate.issue})
    return {'scope': 'conditional_estimate', 'screen_side': side, 'rows': rows,
            'assumption': 'Pause row refresh between die and respawn actions, then offer the '
                          'latest worth on resume or final display. Actual UI timing is unknown.'}
