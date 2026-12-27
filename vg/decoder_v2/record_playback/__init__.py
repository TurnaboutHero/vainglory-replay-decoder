"""Exact-prefix, checkpointed debugging on an existing Inspection.

Whole-record support gates still apply. The clock is a lookup aid, never a
sort key. Keys are player fields or local registration row numbers. A memo
holds only the row of the last observation for each key, not replay bytes.
"""
from bisect import bisect_left, bisect_right
from copy import deepcopy
from dataclasses import asdict

from .references import References
from .windows import Windows


SCHEMA = 'decoder_v2.record_playback.v1'


def _index(value, size):
    if type(value) is not int or not 0 <= value < size:
        raise IndexError('outside recorded range')
    return value


def _reset(state, reason):
    if reason == 'gap':
        state.clear()
    elif reason:
        for key in tuple(state):
            pool = isinstance(key, str) and key.endswith('.pool_candidate')
            local = isinstance(key, int) or key.endswith('.header_primary')
            if pool or (reason == 'section' and local):
                del state[key]


class Playback:
    """Cursor over all indexed rows. A checkpoint is just BEFORE its row."""

    def __init__(self, view, *, stride=128, compact=False):
        if type(stride) is not int or not 1 <= stride <= 65536:
            raise ValueError('invalid stride')
        self.view = view
        self.book = book = view.book
        self.stride = stride
        self.axis = Windows(view)
        self.sections = [part.number for part in book.sections.values() if part.start < part.stop]
        self.breaks = {book.sections[s].start: 'section' for s in self.sections}
        self.breaks.update(dict.fromkeys(book.gaps, 'gap'))
        self.edits = {}
        self.blockers = [name for name, bad in (
            ('framing', book.issues), ('missing_sections', book.missing),
            ('invalid_order_or_clock', not book.clock.valid)
        ) if bad]
        refs = References(view, compact=compact)
        self.compact = compact
        self.short = refs.compact.short if compact else {}
        self.tag_rows = refs.compact.tags if compact else {}
        self.checks = refs.compact.checks if compact else {}
        self.refs, self.reference_hold = refs.rows, refs.held
        if not self.blockers:
            self._player_columns()
            for seq, (player, value) in refs.headers.items():
                self._put(seq, player, 'header_primary', value, seq, '03f3+42',
                          'sample' if value is not None else 'unavailable')
        self.samples = self._row_samples() if not self.blockers else {}
        self._events = sorted(set(self.edits) | set(self.refs))
        self._marks = sorted(set(range(0, len(book), stride)) | set(self.breaks))
        self._checkpoints = []
        state = {}
        cursor = 0
        for mark in self._marks:
            while cursor < len(self._events) and self._events[cursor] < mark:
                self._apply(state, self._events[cursor])
                cursor += 1
            _reset(state, self.breaks.get(mark))
            self._checkpoints.append(state.copy())

    def _put(self, seq, player, name, value, source, op, relation):
        self.edits.setdefault(seq, {})[player + '.' + name] = (source, value, op, relation)

    def _player_columns(self):
        history = self.view.state.fields
        # Respect the HUD reader's quarantine, without changing historical
        # snapshots or suppressing a different field on the same player.
        for seq, writes in history.at.items():
            for player, field, source, value, op, relation in writes:
                if seq < history.first_conflict.get((player, field), len(self.book)):
                    self._put(seq, player, field, value, source, op, relation)
        for (player, field), seq in history.first_conflict.items():
            self._put(seq, player, field, None, seq, 'checkpoint_conflict', 'unavailable')
        if self.view.levels:
            for key, column in self.view.levels.columns.items():
                for seq, value, basis in column:
                    self._put(seq, key, 'level_candidate', value, seq, basis,
                              'candidate' if value is not None else 'unavailable')

        combat = getattr(self.view, 'combat', None)
        if combat:
            for seq in combat.starts:
                self.breaks.setdefault(seq, 'pool_cut')
            for key, column in combat.history.items():
                for seq, anchor, words, cap in column:
                    value = [*words, cap] if words is not None else None
                    self._put(seq, key, 'pool_candidate', value, anchor,
                              f'{self.book.forms[self.book.codes[seq]][0]:04x}',
                              'unavailable' if value is None else 'sample' if seq == anchor else 'computed')

    def _row_samples(self):
        """Existing optional evidence. Only its own row can show a sample."""
        extra = {}
        vectors = getattr(self.view, 'vectors', None)
        if vectors:
            for player, column in vectors.columns.items():
                for seq, values in column:
                    if values is not None and self.refs.get(seq, (None,))[0] == 'register':
                        extra.setdefault(seq, {})['triple'] = dict(
                            player=player, components=list(values), position_verified=False)
        training = getattr(self.view, 'training', None)
        if training:
            for seq, row in training.rows.items():
                skill = row.get('skill')
                if not skill or skill.get('kind') != 'grant_operand':
                    continue
                if not 0 <= skill['source'] < seq:
                    continue
                extra.setdefault(seq, {})['grant'] = dict(
                    player=skill['player'], selector=skill['selector'], column=skill['column'],
                    source=skill['source'], application_verified=False)
        return extra

    def _apply(self, state, seq):
        for key in self.edits.get(seq, ()):
            state[key] = seq
        if seq in self.refs:
            kind, first, _ = self.refs[seq]
            if first is not None:
                if kind in ('register', 'signal'):
                    state[first] = seq
                elif kind in ('remove_request', 'reused'):
                    state.pop(first, None)

    def _addresses(self, seq, before=False):
        _index(seq, len(self.book))
        slot = bisect_right(self._marks, seq) - 1
        state = self._checkpoints[slot].copy()
        first = bisect_left(self._events, self._marks[slot])
        stop = bisect_left(self._events, seq + int(not before))
        for i in range(first, stop):
            self._apply(state, self._events[i])
        return state

    def state(self, seq, *, before=False):
        """Expose availability, carry vs fresh write, and the exact source row."""
        players, registrations = {}, {}
        for key, visible in self._addresses(seq, before).items():
            if isinstance(key, int):
                registrations[key] = visible
                continue
            player, name = key.split('.', 1)
            source, value, operation, relation = self.edits[visible][key]
            players.setdefault(player, {})[name] = dict(
                value=deepcopy(value), source=source, visible=visible,
                operation=operation, relation=relation,
                fresh=source == seq and value is not None)
        return dict(players=players, registrations=registrations)

    def locate(self, *, record=None, section=None, index=0, tick=None, tie=0):
        if sum(x is not None for x in (record, section, tick)) != 1:
            raise ValueError('choose one row address')
        if (section is None and index != 0) or (tick is None and tie != 0):
            raise ValueError('index belongs to section and tie belongs to group')
        if section is not None:
            if type(section) is not int or section not in self.book.sections:
                raise IndexError('unknown section')
            p = self.book.sections[section]
            return p.start + _index(index, p.stop - p.start)
        if tick is not None:
            a, b = self.book.tick_bounds(_index(tick, self.book.tick_count))
            return a + _index(tie, b - a)
        return _index(record, len(self.book))

    def move(self, seq, unit, delta):
        """Signed steps. Changing groups/sections lands on the first row."""
        p = self.book.position(_index(seq, len(self.book)))
        if type(delta) is not int or unit not in ('record', 'group', 'section'):
            raise ValueError('invalid movement')
        if not delta or unit == 'record':
            return self.locate(record=seq + delta)
        if unit == 'group':
            return self.locate(tick=p.tick + delta)
        n = bisect_left(self.sections, p.section) + delta
        return self.locate(section=self.sections[_index(n, len(self.sections))])

    def links(self, seq):
        """Distinct resolved registration rows used by this row, in operand order."""
        _index(seq, len(self.book))
        refs = [*self.refs.get(seq, ())[1:], *self.short.get(seq, ())[1:]]
        refs.extend(n for _, _, n in self.tag_rows.get(seq, ()))
        return tuple(dict.fromkeys(n for n in refs if n is not None))

    def trace(self, registration):
        """Explicit whole-section lookup, separate from the state at a prefix."""
        p = self.book.position(_index(registration, len(self.book)))
        if self.refs.get(registration, (None,))[0] != 'register':
            raise ValueError('requires a supported registration row')
        stop = self.book.sections[p.section].stop
        return [n for n in range(registration, stop) if registration in self.links(n)]

    def frame(self, seq):
        """An exact position with boundary-local facts. No winner or exact clock."""
        row = self.book.position(_index(seq, len(self.book)))
        d = self.view.layouts[self.book.codes[seq]]
        packed = self.view.packed
        file_offset = packed.section_offsets[row.section] + row.offset if packed else None
        return dict(position=asdict(row), group=self.book.tick_bounds(row.tick), file_offset=file_offset,
                    reset_before=self.breaks.get(seq), kind=d['kind'], unparsed=d['unparsed'],
                    row_reference=self.refs.get(seq), registrations_used=self.links(seq),
                    notes=deepcopy(self.view.state.fields.notes.get(seq, [])),
                    samples=deepcopy(self.samples.get(seq, {})), short_reference=self.short.get(seq),
                    at_group_end=list(self.checks.get(seq, ())), tag_references=list(self.tag_rows.get(seq, ())),
                    before=self.state(seq, before=True), after=self.state(seq))

    def verify(self):
        """Check every seek against a forward fold without using the checkpoint table.

        Equality compares the exact last-write address of every field and
        registration, including assignments that left a value unchanged.
        This tests indexing; it cannot validate the game's semantics.
        """
        linear = {}
        n = changes = 0
        for seq in range(len(self.book)):
            _reset(linear, self.breaks.get(seq))
            # Inside a block the pre-state shares the previous row's
            # exact prefix. At each memo boundary an immediate write may
            # mask a bad pre-state, even when the value did not change.
            if (seq % self.stride == 0 or seq in self.breaks) and linear != self._addresses(seq, True):
                raise ValueError(f'checkpoint divergence before {seq}')
            if seq in self.refs or seq in self.edits:
                self._apply(linear, seq)
                changes += 1
            if linear != self._addresses(seq):
                raise ValueError(f'checkpoint divergence at {seq}')
            n += 1
        return dict(checked=n, edit_or_reference_rows=changes, checkpoints=len(self._marks),
                    stride=self.stride, scope='index_only', state_blockers=self.blockers)
