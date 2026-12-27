"""Opt-in, source-only check of resource words and neighboring play records.

python -m vg.analysis.debit_probe replay.0.vgr [--details]

The input is read once. No roster names, raw actor identifiers, paths, patch,
ability names, screenshots or judgments about gameplay are returned.
"""
import argparse
from collections import Counter, defaultdict
import json
import math
from pathlib import Path
import struct

from vg.analysis.impact_accounting import Withheld
from vg.analysis.resource_two import Window
from vg.analysis.selector_debits import SelectorHistory, TimerContext, adjacent
from vg.core.native_query import AuditedFrames
from vg.core.native_roster import read_native_roster
from vg.core.replay_input import numbered_sections
from vg.decoder_v2.impact_totals import _boundaries, _stream
from vg.decoder_v2.record_ledger import Ledger


SCHEMA = 'research.resource_two.v1'
_FORMS = {0x03f3: (746, 750), 0x03fb: (22,), 0x0415: (14,), 0x0416: (22,),
          0x041a: (14,), 0x041b: (14,), 0x041c: (22,), 0x041d: (14,),
          0x0428: (14,), 0x0430: (14,), 0x0432: (22,), 0x0434: (14,),
          0x043a: (14,), 0x043b: (14,), 0x044c: (22,)}
_CHANGE = {0x0430: 'close', 0x0432: 'reset', 0x0434: 'level'}
_CONTROLS = {2: 'r2_positive', 3: 'r3_negative', 6: 'r6_negative'}


def _inputs(series):
    frames = AuditedFrames(series)
    if not frames.query.valid:
        raise Withheld('frame_audit')
    roster = read_native_roster(frames)
    if not roster.valid:
        raise Withheld('unresolved_roster')
    teams = {p.entity_id: p.team_id for p in roster.players}
    if set(teams) & {0, 0xffffffff}:
        raise Withheld('reserved_actor')
    book = Ledger(frames)
    _boundaries(book)
    for opcode, width in book.forms:
        if opcode == 0x0417 or opcode in _FORMS and width not in _FORMS[opcode]:
            raise Withheld('unsupported_form')
    # Existing identity, mode, marker and lifetime guards. Structural preflight
    # applies to the entire file. No scoring data leave this preflight pass.
    for _ in _stream(book, teams):
        pass
    return book, {actor: f'P{i}' for i, actor in enumerate(teams, 1)}


def _outcome(left, right):
    if left:
        return 'both' if right else 'only_primary'
    return 'only_control' if right else 'neither'


class Summary:
    def __init__(self, details):
        self.edges = defaultdict(Counter)
        self.plays = defaultdict(Counter)
        self.inputs = Counter()
        self.forecasts = defaultdict(Counter)
        self.windows = defaultdict(Counter)
        self.debits = [] if details else None
        self.checks = [] if details else None
        self.unscored = Counter()

    def link(self, kind, neighbor, reverse):
        group = self.edges[kind]
        group['total'] += 1
        group[_outcome(neighbor is not None, reverse is not None)] += 1
        if neighbor:
            key = 'via_stop' if neighbor['bridge'] else 'direct'
            group[key + '_' + neighbor['form']] += 1

    def prediction(self, decision, actual):
        self.forecasts['eligibility'][decision['reason']] += 1
        results = decision['predictions']
        primary = results['ranked']
        for name, slot in results.items():
            if slot is None:
                self.forecasts[name]['withheld'] += 1
                continue
            self.forecasts[name]['hit' if slot == actual else 'miss'] += 1
            if primary is not None and name != 'ranked':
                self.forecasts['ranked_vs_' + name][_outcome(primary == actual, slot == actual)] += 1

    def window(self, player, row):
        group = row['stratum']
        if 'exact' not in row:
            self.unscored[group] += 1
        else:
            part = self.windows[group + ('_negative' if row['negative'] else '_no_negative')]
            part['total'] += 1
            part['ordered'] += int(row['exact']['ordered'])
            for name, hit in row['exact'].items():
                if name != 'ordered':
                    part[name + '.' + _outcome(row['exact']['ordered'], hit)] += 1
        if self.checks is not None:
            self.checks.append(dict(player=player, **row))

    def report(self):
        return dict(inputs=self.inputs, edges=self.edges, plays=self.plays, forecasts=self.forecasts,
                    windows=self.windows, unscored=self.unscored,
                    debits=self.debits, checks=self.checks)


def _address(book, seq):
    p = book.position(seq)
    return dict(seq=seq, tick=p.tick, tie=p.tie, section=p.section, offset=p.offset,
                record_time=p.record_time, projected_time=p.projected_time)


def _observe(book, labels, details):
    summary = Summary(details)
    histories = {a: SelectorHistory() for a in labels}
    windows = {}
    staged = set()
    linked = set()
    timers = TimerContext()
    seeded = {}
    last_tick = None
    allowed = {i: op for i, (op, _) in enumerate(book.forms) if op in _FORMS and op != 0x03fb}
    for seq, code in enumerate(book.codes):
        op = allowed.get(code)
        if op is None:
            continue
        p = book.wire(seq)[10:]
        actor, = struct.unpack_from('>I', p, 8 if op == 0x03f3 else 0)
        player = labels.get(actor)
        if not player:
            continue
        pos = book.position(seq)
        if pos.tick != last_tick:
            for history in staged:
                history.close_group()
            staged.clear()
            timers.close_group()
            last_tick = pos.tick
        history = histories[actor]
        window = windows.get(actor)
        if op == 0x03f3:
            if pos.section and pos.tick != book.position(book.sections[pos.section].start).tick:
                raise Withheld('late_header')
            if window:
                summary.window(player, window.score(seq, p))
            seeded[actor] = pos.section
            windows[actor] = Window(seq, p)
            history.header(p)
            continue
        if not window or seeded[actor] != pos.section:
            raise Withheld('before_player_header')
        if op in _CHANGE:
            window.signal(_CHANGE[op])
        elif op == 0x041c and p[12] == 2:
            window.signal('capacity')
        elif op in (0x041a, 0x041b, 0x043a, 0x043b):
            history.grant(op, struct.unpack_from('>I', p, 4)[0])
        elif op in (0x0415, 0x0416):
            selector = p[8 if op == 0x0415 else 16]
            key = f'{op:04x}.' + history.category(selector)
            summary.plays[key]['linked' if seq in linked else 'no_link'] += 1
            linked.discard(seq)
        elif op == 0x044c:
            summary.plays['044c']['item_messages'] += 1
        elif op == 0x0428:
            timers.observe(actor, seq, p)
        elif op == 0x041d:
            index, mode = p[8], p[9]
            value, = struct.unpack_from('>f', p, 4)
            if index == 2:
                kind = ('nonfinite' if not math.isfinite(value) else 'unsupported_mode' if mode > 1
                        else 'set' if mode else 'negative' if value < 0 else 'positive' if value > 0 else 'zero')
                summary.inputs[kind] += 1
                window.write(value, mode)
            if index not in _CONTROLS or mode or not math.isfinite(value) or value == 0:
                continue
            if value > 0 and index != 2:
                continue
            primary = value < 0 and index == 2
            # Only earlier, fully closed groups and the present debit are
            # visible here. The observed neighbor is read AFTER predict().
            decision = history.predict(-value) if primary else None
            neighbor = adjacent(book, seq, actor)
            summary.link('r2_negative' if primary else _CONTROLS[index],
                         neighbor, adjacent(book, seq, actor, -1))
            if not primary:
                continue
            actual = neighbor['selector'] if neighbor else None
            summary.prediction(decision, actual)
            row = None
            if details:
                row = dict(at=_address(book, seq), player=player, operand=value,
                           seed=window.start, before=decision, observed=neighbor,
                           timer={}, rank=None)
                summary.debits.append(row)
            if neighbor:
                linked.add(neighbor['seq'])
                if history.category(actual) == 'positive' and row is not None:
                    row['rank'] = history.ranks[history.slots.index(actual)]
                history.stage(actual, -value)
                staged.add(history)
            timers.debits[actor].append((seq, 'linked' if neighbor else 'unlinked', row))
    timers.close_group()
    summary.unscored['no_next_header'] += len(windows)
    if linked:
        raise Withheld('unconsumed_link')
    return dict(timers=timers.counts, **summary.report())


def analyze(series, *, details=False):
    """An accepted result describes a numbered recording, not a verified match."""
    report = dict(schema=SCHEMA, application_verified=False, hud_verified=False,
                  event_meaning=None, patch=None)
    try:
        book, labels = _inputs(series)
        result = _observe(book, labels, details)
    except Withheld as exc:
        return dict(report, status='withheld', reason=str(exc))
    return dict(report, status='observed', sections=len(book.sections), records=len(book),
                projected_reversals=book.reversals, players=len(labels), **result)


def read(path, *, details=False):
    try:
        paths = numbered_sections(path)
        if any(p.is_symlink() or not p.is_file() for _, p in paths):
            raise ValueError
        return analyze(tuple((i, p.read_bytes()) for i, p in paths), details=details)
    except (ValueError, OSError, OverflowError):
        return dict(schema=SCHEMA, status='withheld', reason='invalid_input')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('replay', type=Path, help='one local ordinary .0.vgr family')
    parser.add_argument('--details', action='store_true',
                        help='private row addresses, predictions and later header comparisons')
    args = parser.parse_args(argv)
    report = read(args.replay, details=args.details)
    print(json.dumps(report, allow_nan=False, sort_keys=True, separators=(',', ':')))
    return 0 if report['status'] == 'observed' else 2


if __name__ == '__main__':
    raise SystemExit(main())
