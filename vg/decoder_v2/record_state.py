"""Sparse record-boundary checkpoints from the existing player-state readers.

The native readers and their full-recording support decisions are authoritative.
An explicit same-value operation touches only its operands. Reading the last
state at another record is a carry, not a new measurement.
"""

from bisect import bisect_right
from collections import Counter, defaultdict
from operator import itemgetter
import struct

from vg.analysis.record_progression import Progression
from vg.core.native_stats import NativePlayerStats
from .match_timeline import _profiles


_COUNTERS = ('kills', 'deaths', 'assists', 'minion_kills')
_GOLD = ('gold_balance', 'net_worth')
_ATTRIBUTES = {41: 'kills', 42: 'deaths'}
_RESOURCES = {6: 'gold_balance', 7: 'net_worth', 11: 'assists', 14: 'minion_kills'}
_BY_SEQ = itemgetter(0)


class FieldHistory:
    """One ordered column per player and field. Writes are the checkpoints."""

    def __init__(self, ledger):
        self.ledger = ledger
        self.columns = {}
        self.counts = Counter()
        self.at = defaultdict(list)
        self._pending = {}
        self.notes = defaultdict(list)
        self.first_conflict = {}

    def note(self, seq, field, reason):
        self.notes[seq].append([field, reason])
        self.counts[reason] += 1

    def _floor(self, seq):
        gaps = self.ledger.gaps
        i = bisect_right(gaps, seq)
        return gaps[i - 1] if i else 0

    def write(self, seq, key, field, value, op, first):
        """A later roster association may expose prior state, never backdate it."""
        column = self.columns.setdefault(key, {}).setdefault(field, [])
        floor = self._floor(seq)
        # Pending rows are private until the first corroborated roster boundary.
        prior = self._pending.get((key, field)) if seq < first else (column[-1] if column else None)
        if prior and prior[1] < floor:
            prior = None
        if prior is None and op not in ('seed', 'set', 'checkpoint'):
            self.note(seq, field, 'unbased_operation')
            return
        relation = ('baseline' if prior is None else
                    'unchanged' if prior[2] == value else 'changed')
        # A relative operation can round or clamp to the prior value. A grant
        # can be ignored or only affect a hidden slot. Neither measures the
        # displayed field again. Keep the operand on the wire and the earlier
        # source in state. Only full assignments and checks refresh equal values.
        if relation == 'unchanged' and op not in ('seed', 'set', 'checkpoint'):
            self.counts['nonrefreshing_operation'] += 1
            return
        row = [seq, seq, value, op, relation]
        if seq < first:
            self._pending[key, field] = row
            return
        self._append(key, field, row)

    def link(self, seq, key):
        for player, field in list(self._pending):
            if player == key:
                _, source, value, _, _ = self._pending.pop((player, field))
                if source >= self._floor(seq):
                    self._append(key, field, [seq, source, value, 'linked', 'baseline'])

    def _append(self, key, field, row):
        self.columns[key][field].append(row)
        self.at[row[0]].append([key, field, *row[1:]])
        self.counts[row[-1]] += 1

    def seek(self, seq: int, *, before=False):
        """Find the last valid write per field without replaying the prefix."""
        if not 0 <= seq < len(self.ledger):
            raise IndexError('record out of range')
        # A gap is a barrier even immediately before its next recorded row.
        floor = self._floor(seq)
        end = seq - int(before)
        state = {}
        for key, fields in self.columns.items():
            for name, column in fields.items():
                i = bisect_right(column, end, key=_BY_SEQ) - 1
                if i < 0:
                    continue
                visible, source, value, op, relation = column[i]
                if source >= floor:
                    state.setdefault(key, {})[name] = dict(value=value, source=source, visible=visible,
                                                           operation=op, relation=relation,
                                                           fresh=source == seq)
        return state

    def steps(self):
        """Independent linear traversal of sparse writes, including every equal-time row."""
        state = {}
        gaps = set(self.ledger.gaps)
        for seq in range(len(self.ledger)):
            if seq in gaps:
                state.clear()
            for key, field, source, value, op, relation in self.at.get(seq, ()):
                state[key, field] = (value, source)
            yield seq, state.copy()


def _affected(record):
    """Map only the fields touched, including same-value accepted assignments."""
    op, p = record.opcode, record.payload
    if op == 0x041c and len(p) == 22 and p[13] == 0 and p[12] in _ATTRIBUTES:
        return [(_ATTRIBUTES[p[12]], 'set' if p[14] else 'add')]
    if op == 0x041d and len(p) == 14 and p[8] in _RESOURCES:
        rows = [(_RESOURCES[p[8]], 'set' if p[9] else 'add')]
        if p[8] == 6 and not p[9] and struct.unpack_from('>f', p, 4)[0] > 0:
            rows.append(('net_worth', 'credit'))
        return rows
    return []


def _inventory_op(row, record):
    if row.before is None:
        return 'seed'
    if row.kind != 'baseline':
        return row.kind
    # A repeated snapshot may corroborate inventory, never replace it. Check
    # the entire native list including HUD-hidden entries, order, instance and
    # full quantity. Visible counts or definition IDs alone cannot suffice.
    p = record.payload
    if len(p) not in (746, 750) or struct.unpack_from('>I', p, 326)[0]:
        return 'inventory_gate'
    count = struct.unpack_from('>I', p, 350)[0]
    if count > 10 or count != len(row.after):
        return 'inventory_count'
    seen = [tuple(struct.unpack_from('>I', p, j + 4 * i)[0] for j in (354, 394, 434))
            for i in range(count)]
    held = [(item.definition_id, item.instance_id, item.quantity) for item in row.after]
    if seen == held:
        return 'checkpoint'
    return 'inventory_order' if sorted(seen) == sorted(held) else 'inventory_entries'


def _snapshot(fields, seq, values, record, key, first, seeded):
    if struct.unpack_from('>I', record.payload, 326)[0]:
        return
    for name, offset in zip(_COUNTERS + _GOLD, (298, 302, 306, 310, 286, 290)):
        if name not in values:
            continue
        value = values[name]
        if name in seeded:
            fields.write(seq, key, name, value, 'seed', first)
        elif struct.unpack_from('>f', record.payload, offset)[0] == value:
            # A repeated spawn is never a native reset. It can independently
            # corroborate a specific unchanged value, including after a gap.
            fields.write(seq, key, name, value, 'checkpoint', first)
        else:
            fields.first_conflict.setdefault((key, name), seq)
            fields.note(seq, name, 'checkpoint_disagreement')


class LevelIndex:
    """An as-of view of existing XP evidence. Never repair drift with a later snapshot."""

    def __init__(self, progression):
        self.columns = {}
        blocked = set()
        for seq, events in progression.trace.items():
            for key, action, values, info in events:
                if key in blocked:
                    continue
                if action == 'stop' or action == 'check' and not all(info):
                    blocked.add(key)
                    entry = [seq, None, info if action == 'stop' else 'drift']
                elif action in ('seed', 'check', 'delta_one', 'base_level_set', 'base_level_add'):
                    entry = [seq, int(values[0]), action]
                else:
                    continue
                self.columns.setdefault(key, []).append(entry)

    def seek(self, seq, *, before=False):
        out = {}
        for key, values in self.columns.items():
            i = bisect_right(values, seq - int(before), key=_BY_SEQ)
            if i:
                source, value, basis = values[i - 1]
                out[key] = dict(candidate=value, source=source, basis=basis)
        return out


class StateIndex:
    def __init__(self, book, state, history):
        self.fields = FieldHistory(book)
        self.labels = {}
        self.profiles = []
        self.roster_valid = book.clock.valid and history.roster.valid
        if not book.clock.valid:
            self.xp = Progression({})
            return
        profiles, first = _profiles(state, history)
        self.profiles = list(profiles.values())
        for actor, profile in profiles.items():
            if profile['support']['counters'] != 'identity_unproved':
                self.labels[actor] = (book.locate(*first[actor]), profile['key'])
        # No player-tagged projections before the roster link. Unlike native
        # state checkpoints this optional trace has no deferred association.
        xp_players = {}
        for source in history.roster.players:
            actor = source.entity_id
            if actor in self.labels and source.spawn_observations:
                spawn = source.spawn_observations[0]
                if first[actor] <= (spawn.section, spawn.record_offset):
                    xp_players[actor] = self.labels[actor][1]
        self.xp = Progression(xp_players)
        if not self.labels:
            return

        writes = defaultdict(dict)
        for section, offset, player in history.writes:
            actor = player.entity_id
            if actor not in self.labels:
                continue
            kind, names = ('counters', _COUNTERS) if isinstance(player, NativePlayerStats) else ('gold', _GOLD)
            if profiles[actor]['support'][kind] == 'supported':
                writes[book.locate(section, offset)].update({n: getattr(player, n) for n in names})
        held = {book.locate(row.section, row.record_offset): row for row in history.inventory
                if row.entity_id in self.labels and profiles[row.entity_id]['support']['items'] == 'supported'
                and row.after is not None and row.kind != 'spawn_without_baseline'}

        # on_change intentionally omits an unchanged assignment. The wire
        # identifies exactly which field a successful same-value write touched.
        # Provisional writes for fields that failed validation were removed above.
        current = defaultdict(dict)
        link = {seq: key for seq, key in self.labels.values()}
        gaps = set(book.gaps)
        for seq, (_, record) in enumerate(history.frames.query.records()):
            if seq in gaps:
                self.xp.stop_all(seq, 'record_gap')
            if seq in link:
                self.fields.link(seq, link[seq])
            self.xp.observe(seq, record)
            if seq in held:
                row = held[seq]
                start, key = self.labels[row.entity_id]
                op = _inventory_op(row, record)
                if not op.startswith('inventory_'):
                    items = [dict(definition_id=i.definition_id, name=i.name, quantity=i.quantity)
                             for i in row.after if not i.hud_hidden]
                    self.fields.write(seq, key, 'items', items, op, start)
                else:
                    self.fields.note(seq, 'items', op)
            if record.opcode not in (0x03f3, 0x041c, 0x041d):
                continue
            p = record.payload
            off = 8 if record.opcode == 0x03f3 else 0
            if len(p) < off + 4:
                continue
            actor = struct.unpack_from('>I', p, off)[0]
            if actor not in self.labels:
                continue
            start, key = self.labels[actor]
            values = current[actor]
            incoming = writes.get(seq, {})
            values.update(incoming)
            if record.opcode == 0x03f3:
                if len(p) in (746, 750):
                    _snapshot(self.fields, seq, values, record, key, start, incoming)
                continue
            for name, op in _affected(record):
                if name in values:
                    self.fields.write(seq, key, name, values[name], op, start)
