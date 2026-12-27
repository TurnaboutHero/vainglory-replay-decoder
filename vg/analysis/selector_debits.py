"""Replay-local selector predictions with separate, explicitly later scoring."""
from collections import Counter, defaultdict
import struct


def _unique(values):
    return values[0] if len(values) == 1 else None


class SelectorHistory:
    """No per-hero lookup. Only closed groups from this same player are training data.

    A cost is a magnitude on the wire, not proof of an applied cost.
    A second distinct value for the same selector/rank vetoes that pairing.
    """

    def __init__(self):
        self.slots = self.ranks = self.last = None
        self.history = defaultdict(Counter)
        self.amounts = defaultdict(Counter)
        self.pending = set()

    def header(self, raw):
        slots = struct.unpack_from('>3I', raw, 554)
        ranks = struct.unpack_from('>3I', raw, 566)
        if self.slots != slots:
            self.history.clear()
            self.amounts.clear()
            self.pending.clear()
            self.last = None
        self.slots = slots
        self.ranks = (list(ranks) if slots[0] < slots[1] < slots[2] <= 31
                      and max(ranks) <= 7 else None)

    def grant(self, opcode, selector):
        # Same conservative interruption rule as CombatEvidence. Wait for
        # another direct snapshot after an override or unknown selector.
        if self.ranks is None:
            return
        if opcode != 0x043a or selector not in self.slots:
            self.ranks = None
            return
        col = self.slots.index(selector)
        if self.ranks[col] >= 7:
            self.ranks = None
        else:
            self.ranks[col] += 1

    def category(self, selector):
        if self.ranks is None:
            return 'unresolved'
        if selector not in self.slots:
            return 'outside'
        return 'positive' if self.ranks[self.slots.index(selector)] else 'zero'

    def predict(self, magnitude):
        """Called at the debit with no later record or selector as input."""
        known = self.amounts.get(magnitude)
        by_amount = next(iter(known)) if known and len(known) == 1 and known.total() >= 2 else None
        candidates, flat = [], []
        if self.ranks is not None:
            for slot, rank in zip(self.slots, self.ranks):
                if not rank:
                    continue
                for key, matched in (((slot, rank), candidates), ((slot, None), flat)):
                    counts = self.history.get(key)
                    if counts and len(counts) == 1 and counts[magnitude] >= 2:
                        matched.append(slot)
        reason = ('unresolved' if self.ranks is None else 'ambiguous' if len(candidates) > 1
                  else 'unique' if candidates else 'insufficient_or_conflicting')
        return dict(reason=reason, predictions=dict(ranked=_unique(candidates), pooled=_unique(flat),
                                                    amount=by_amount, last=self.last))

    def stage(self, selector, magnitude):
        rank = self.ranks[self.slots.index(selector)] if self.category(selector) == 'positive' else None
        self.pending.add((selector, rank, magnitude))

    def close_group(self):
        if not self.pending:
            return
        # Repeated identical events in one tie are at most one support unit.
        self.last = _unique(list({s for s, _, _ in self.pending}))
        for s, amount in {(s, v) for s, _, v in self.pending}:
            self.amounts[amount][s] += 1
        # A grant between two copies inside one group can change the rank.
        # The rank-blind control still has just one group for that pair.
        ranked = [(s, r, v) for s, r, v in self.pending if r is not None]
        for s, rank, amount in ranked:
            self.history[s, rank][amount] += 1
        for s, amount in {(s, v) for s, _, v in ranked}:
            self.history[s, None][amount] += 1
        self.pending.clear()


def adjacent(book, seq, actor, direction=1):
    """Score a fixed signature. Never scan through unrelated intervening rows."""
    pos = book.position(seq)
    left, right = book.tick_bounds(pos.tick)
    step = seq + direction
    if not left <= step < right:
        return None
    row = book.record(step)
    if row.opcode == 0x03fb:
        if len(row.payload) != 22 or struct.unpack_from('>I', row.payload)[0] != actor:
            return None
        step += direction
        if not left <= step < right:
            return None
        row = book.record(step)
    where = {0x0415: (14, 8), 0x0416: (22, 16)}.get(row.opcode)
    if not where or len(row.payload) != where[0] or struct.unpack_from('>I', row.payload)[0] != actor:
        return None
    return dict(seq=step, form=f'{row.opcode:04x}', selector=row.payload[where[1]],
                bridge=abs(step - seq) == 2)


# Numeric channel selected on development data. It is not a skill ID.
PROBE_KEY = 0xd60c580b


class TimerContext:
    """One closed timestamp group. These are descriptions, never predictors."""

    def __init__(self):
        self.debits = defaultdict(list)
        self.inputs = defaultdict(list)
        self.counts = defaultdict(Counter)

    def observe(self, actor, seq, p):
        key, value = struct.unpack_from('>If', p, 4)
        if p[12] == 1 and 0 < value < float('inf'):
            self.inputs[actor].append((seq, 'key' if key == PROBE_KEY else 'other'))

    def close_group(self):
        for actor, debits in self.debits.items():
            times = self.inputs.get(actor, ())
            by_channel = {c: [idx for idx, k in times if k == c] for c in ('key', 'other')}
            for seq, link, row in debits:
                for channel in ('key', 'other'):
                    selected = by_channel[channel]
                    side = ('absent' if not selected else 'multiple' if len(selected) > 1
                            else 'before' if selected[0] < seq else 'after')
                    self.counts[link + '_' + channel][side] += 1
                    if row is not None:
                        row['timer'][channel] = dict(side=side, count=len(selected),
                                                     seq=selected[0] if len(selected) == 1 else None)
        for actor, times in self.inputs.items():
            debits = self.debits.get(actor, ())
            label = ('no_debit' if not debits else 'multiple' if len(debits) > 1 else debits[0][1])
            for _, channel in times:
                self.counts['inputs_' + channel][label] += 1
        self.inputs.clear()
        self.debits.clear()
