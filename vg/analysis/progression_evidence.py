"""Recording-local tests of progression semantics, independent of accepted state.

A checkpoint cannot select its own predictor. Keep a continuous trace under
each of two *fixed* arithmetic + boundary hypotheses. Close an equal-time
block only at the first later row, never on a seek or at an unclosed EOF.
"""

from bisect import bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass
import struct

from vg.analysis.observation_windows import ObservationWindows
from vg.analysis.synchronous_xp import SynchronousXP
from vg.core.native_gold import _float32


GRANT = 0x043a
DOWNGRADE = 0x043b
SKILL_OPS = (GRANT, DOWNGRADE)
_NAMES = ('contradiction', 'step32', 'wide_tick', 'ambiguous')


def _mask(pair):
    return int(pair[0]) | (int(pair[1]) << 1)


def _equal(a, b):
    # Compare the stored bits, including signed zero.
    return struct.pack('>fff', *a) == struct.pack('>fff', *b)


def _baseline(payload):
    return [struct.unpack_from('>f', payload, offset)[0] for offset in (294, 318, 322)]


@dataclass
class _Point:
    source: int
    seen: list
    step: list
    wide_before: list
    ranks: list | None
    counts: list | None
    grant_count: int
    previous: int
    prior_time_gap: float | None
    previous_values: tuple


class ProgressionEvidence:
    """Consume the existing validated Progression events alongside the wire.

    The primary model owns identity, widths, arithmetic guards and stops.
    Only its resource 8 arithmetic varies in the parallel trace. Invalid
    evidence stops the comparison rather than shrinking its denominator
    while still claiming the whole recording is consistent.
    """

    def __init__(self, players, *, identities=None, unavailable=None):
        self.players = players
        self._identities = identities
        self._received = set()
        self.barrier = None
        self.windows = ObservationWindows(players)
        self.batches = SynchronousXP(players, identities)
        self._start = None
        self.rows = {}
        self.changes = []
        self.skills = defaultdict(list)
        self.counts = Counter()
        self._step, self._wide = {}, {}
        self._slots, self._ranks, self._grants = {}, {}, {}
        self._last_snapshot = {}
        self._compared = {}
        self._pending = {}
        self._time = self._section = self._gap = None
        self._xp_mask = self._rank_mask = 3
        self._stopped = unavailable or (None if players else 'no_corroborated_players')
        self._rank_stop = self._stopped
        if self._stopped:
            self.changes.append([-1, 'unsupported', 'unsupported'])

    def _profiles(self):
        def status(mask, checked, stop):
            return 'unsupported' if stop else _NAMES[mask] if checked else 'unobserved'
        return (status(self._xp_mask, self.counts['xp_checks'], self._stopped),
                status(self._rank_mask, self.counts['rank_checks'], self._rank_stop))

    def _transition(self, seq):
        state = list(self._profiles())
        if not self.changes or state != self.changes[-1][1:]:
            self.changes.append([seq, *state])

    def _stop(self, seq, reason, *, skills_only=False):
        if not skills_only:
            self._stopped = reason
            self._pending.clear()
        self._rank_stop = self._rank_stop or reason
        self.rows.setdefault(seq, {}).update(review=True, stop=reason)
        self._transition(seq)

    def observe(self, seq, section, record, events, *, gap=False):
        if self._stopped:
            return
        if gap:
            self.barrier = seq
            self._stop(seq, 'record_gap')
            return
        if self._section != section or self._time != record.timestamp:
            if self._section != section and self._section is not None:
                if len(self._received) != len(self.players) or section != self._section + 1:
                    self._stop(seq, 'incomplete_previous_section')
                    return
            if self._pending:
                self._close(seq)
            groups = self.batches.close(seq, self._time, len(self._received))
            if groups:
                self.rows.setdefault(seq, {})['synchronous_xp'] = groups
            if self._section != section:
                self._received.clear()
            if self._section != section:
                self._gap = None if self._time is None else record.timestamp - self._time
            self._section, self._time = section, record.timestamp
            self._start = seq
        self.windows.operand(seq, record)
        if not self._rank_stop and record.opcode in SKILL_OPS:
            self._grant(seq, record)
        for player, action, value, detail in events:
            if action == 'stop':
                self._stop(seq, detail)
                break
            if action in ('seed', 'check'):
                self._snapshot(seq, player, action, value, record.payload)
            else:
                self._advance(seq, player, action, value, record.payload)

    def _advance(self, seq, player, action, value, p):
        # These events were accepted by Progression. Keep the same SET,
        # zero floor and old threshold. Never add a rounded state difference.
        xp = self._wide[player][1]
        if action == 'xp_progress_add':
            operand = struct.unpack_from('>f', p, 4)[0]
            xp = max(0., xp + operand)
        elif action == 'xp_progress_set':
            xp = value[1]
        elif action == 'delta_one':
            xp = max(0., xp - self._wide[player][2])
        try:
            _float32(xp)
        except ValueError:
            self._stop(seq, 'wide_overflow')
            return
        if action == 'xp_progress_add':
            self.batches.add(player, seq, operand)
        self._wide[player] = [value[0], xp, value[2]]
        self._step[player] = value

    def _snapshot(self, seq, player, action, step, p):
        # Only a full initialized lifetime, followed by one repeat per
        # consecutive section. Never bootstrap a live model from a prefix.
        seed = action == 'seed'
        if self._identities is not None:
            identity = struct.unpack_from('>I', p)[0], p[15]
            if p[15] not in (1, 2) or self._identities.get(player) != identity:
                self._stop(seq, 'uncorroborated_snapshot_identity')
                return
        if (seed and (self._section != 0 or len(p) != 750)
                or not seed and (player in self._received or not self._section)):
            self._stop(seq, 'unexpected_snapshot_sequence')
            return
        self._received.add(player)
        previous = self._last_snapshot.get(player)
        self._last_snapshot[player] = seq
        if seed:
            self._step[player] = step
            self._wide[player] = step.copy()
            self.counts['seeds'] += 1
        ranks = counts = None
        if not self._rank_stop:
            slots = list(struct.unpack_from('>3I', p, 554))
            observed = list(struct.unpack_from('>3I', p, 566))
            if (not 0 <= slots[0] < slots[1] < slots[2] <= 31 or max(observed) > 7
                    or self._slots.get(player, slots) != slots):
                self._stop(seq, 'unsupported_selectors_or_ranks', skills_only=True)
            else:
                self._slots[player] = slots
                self._ranks.setdefault(player, observed.copy())
                ranks, counts = observed, self._ranks[player].copy()
                self.skills[player].append([seq, slots, observed])
                self.rows.setdefault(seq, {})['skill'] = dict(
                    kind='seed' if seed else 'observation', player=player,
                    selectors=slots, observed=observed, previous=previous)
        seen = _baseline(p)
        earlier = self.windows.snapshot(player, self._start, p, seen, ranks)
        if not seed:
            self._pending[player] = _Point(seq, seen, step, self._wide[player].copy(), ranks, counts,
                                           len(self._grants.get(player, ())), previous, self._gap, earlier)

    def _grant(self, seq, record):
        p = record.payload
        if len(p) < 4:
            self._stop(seq, 'unresolved_grant_reference', skills_only=True)
            return
        player = self.players.get(struct.unpack_from('>I', p)[0])
        if player is None:
            return
        if record.opcode != GRANT or len(p) != 14 or player not in self._slots:
            self._stop(seq, 'unsupported_grant', skills_only=True)
            return
        slot = struct.unpack_from('>I', p, 4)[0]
        if slot not in self._slots[player]:
            self._stop(seq, 'unmapped_selector', skills_only=True)
            return
        column = self._slots[player].index(slot)
        if self._ranks[player][column] >= 7:
            self._stop(seq, 'rank_outside_model', skills_only=True)
            return
        self._ranks[player][column] += 1
        self._grants.setdefault(player, []).append(seq)
        self.counts['grants'] += 1
        self.rows.setdefault(seq, {})['skill'] = dict(
            kind='grant_operand', player=player, selector=slot, column=column,
            source=self._last_snapshot[player], application_verified=False)

    def _score(self, field, matches, prior, differs):
        c = self.counts
        c[field + '_checks'] += 1
        c[field + '_step_equal'] += int(matches[0])
        c[field + '_wide_tick_equal'] += int(matches[1])
        c[field + '_neither'] += int(not any(matches))
        if prior in (1, 2):
            name = 'prior_' + field
            hit = matches[prior - 1]
            c[name + '_checks'] += 1
            c[name + '_equal'] += int(hit)
            if differs:
                c[name + '_distinct'] += 1
                c[name + '_distinct_equal'] += int(hit)

    def _close(self, seq):
        prior = self._xp_mask
        prior_name = self._profiles()[0]
        checks = []
        for player, point in self._pending.items():
            wide = self._wide[player]
            projected = [wide[0], _float32(wide[1]), wide[2]]
            matches = [_equal(point.step, point.seen), _equal(projected, point.seen)]
            self._score('xp', matches, prior, not _equal(point.step, projected))
            self._xp_mask &= _mask(matches)
            self.counts['wide_before_equal'] += int(_equal(point.wide_before, point.seen))
            self.counts['step_tick_equal'] += int(_equal(self._step[player], point.seen))
            check = dict(player=player, source=point.source, previous=point.previous,
                         through=seq - 1, prior_time_gap=point.prior_time_gap,
                         xp=dict(observed=point.seen, step=point.step, wide_tick=projected, matches=matches))
            if not self._rank_stop:
                tail = self._ranks[player].copy()
                rank_matches = [point.counts == point.ranks, tail == point.ranks]
                self._score('rank', rank_matches, prior, point.counts != tail)
                self._rank_mask &= _mask(rank_matches)
                grants = self._grants.get(player, [])
                immediate, complete = self._compared.get(player, (0, 0))
                self._compared[player] = point.grant_count, len(grants)
                check['ranks'] = dict(observed=point.ranks, step=point.counts, wide_tick=tail,
                                      matches=rank_matches, step_sources=grants[immediate:point.grant_count],
                                      wide_tick_sources=grants[complete:])
            unmatched = self.windows.close(player, point.previous_values, inspect_ranks=not self._rank_stop)
            if unmatched:
                check['without_operand'] = unmatched
            checks.append(check)
        # All actors in a block share the prior, including a contradictory block.
        row = self.rows.setdefault(seq, {})
        row.update(checks=checks, prior_profile=prior_name)
        if any('without_operand' in check for check in checks):
            row['unexplained'] = True
        if (not self._xp_mask or not self._rank_stop and not (self._xp_mask & self._rank_mask)):
            row['review'] = True
        self._pending.clear()
        self._transition(seq)

    def seek(self, seq, *, before=False):
        stop = seq - int(before and seq != self.barrier)
        i = bisect_right(self.changes, stop, key=lambda r: r[0])
        xp, rank = self.changes[i - 1][1:] if i else ('unobserved', 'unobserved')
        observed = {}
        if rank != 'unsupported':
            for player, history in self.skills.items():
                j = bisect_right(history, stop, key=lambda r: r[0])
                if j:
                    source, slots, ranks = history[j - 1]
                    observed[player] = dict(source=source, selectors=slots, observed=ranks)
        return dict(profile=xp, rank_profile=rank, skills=observed)

    def summary(self):
        xp, rank = self._profiles()
        joint = ('unsupported' if self._rank_stop else 'unobserved' if not self.counts['rank_checks']
                 else _NAMES[self._xp_mask & self._rank_mask])
        # Do not credit a trailing operand to an earlier snapshot under
        # step32. A disagreement cannot be resolved by counting it twice.
        pending = [0, 0]
        for player, grants in self._grants.items():
            immediate, complete = self._compared.get(player, (0, 0))
            pending[0] += len(grants) - immediate
            pending[1] += len(grants) - complete
        return dict(scope='internal_checkpoint_comparisons', producer_build=None,
                    application_verified=False, xp_profile=xp, rank_profile=rank, joint_profile=joint,
                    stop=self._stopped, rank_stop=self._rank_stop, counts=dict(self.counts),
                    pending_snapshots=len(self._pending),
                    synchronous_xp=self.batches.summary(),
                    without_operand=dict(compared=dict(self.windows.compared), changed=dict(self.windows.changed)),
                    expected_players=len(self.players),
                    missing_latest_snapshots=len(self.players) - len(self._received),
                    pending_grants_by_profile=dict(step32=pending[0], wide_tick=pending[1]),
                    pending_grants=pending[1] if self._rank_mask == 2 else pending[0])
