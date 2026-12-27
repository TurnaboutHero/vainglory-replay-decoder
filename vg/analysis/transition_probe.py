"""Opt-in offline comparison of fixed and moving resource-2 limits.

python -m vg.analysis.transition_probe sample.0.vgr [--details]
"""
import argparse
from collections import Counter, defaultdict
import json
import math
from pathlib import Path
import struct

from vg.analysis.debit_probe import _CHANGE, _FORMS, _inputs
from vg.analysis.impact_accounting import Withheld
from vg.analysis.resource_transition import FIELDS, Header, History, predict, read_change
from vg.analysis.resource_two import Window
from vg.core.native_gold import _float32 as f32
from vg.core.replay_input import numbered_sections


SCHEMA = 'research.resource_transition.v1'


def _same(prediction, actual):
    if prediction is None or actual is None:
        return None
    return struct.pack('>f', prediction) == struct.pack('>f', actual)


def _score(forecast, payload):
    actual = {}
    for key, offset in (('level', 294), ('base', 126), ('bonus', 130), ('value', 122)):
        number, = struct.unpack_from('>f', payload, offset)
        actual[key] = number if math.isfinite(number) else None
    actual['limit'] = None
    if actual['base'] is not None and actual['bonus'] is not None:
        try:
            actual['limit'] = f32(actual['base'] + actual['bonus'])
        except ValueError:
            pass
    hits = {key: _same(forecast['predicted'][key], actual[key]) for key in FIELDS}
    hits['joint'] = None if None in hits.values() else all(hits.values())
    return actual, hits


def _group(signals):
    if 'level' in signals:
        return 'both' if 'capacity' in signals else 'level'
    return 'bonus' if 'capacity' in signals else 'other'


def _paired(counter, fixed, moving):
    counter['total'] += 1
    counter['static'] += int(fixed)
    if moving is None:
        counter['withheld'] += 1
        counter['static_on_withheld'] += int(fixed)
        return
    counter['moving'] += int(moving)
    if moving:
        counter['both' if fixed else 'new_only'] += 1
    else:
        counter['old_only' if fixed else 'neither'] += 1


class Interval:
    def __init__(self, seq, payload, section):
        self.section = section
        self.static = Window(seq, payload)
        self.seed = Header.read(payload)
        self.rows = []

    def push(self, seq, tick, op, p):
        if op in _CHANGE:
            self.static.signal(_CHANGE[op])
        elif op == 0x041c and p[12] == 2:
            self.static.signal('capacity')
        elif op == 0x041d and p[8] == 2:
            self.static.write(struct.unpack_from('>f', p, 4)[0], p[9])
        row = read_change(seq, tick, op, p)
        if row is not None:
            self.rows.append(row)

    def score(self, player, seq, payload, history, details):
        trace = [] if details and self.static.signals & {'capacity', 'level', 'set'} else None
        forecast = predict(self.seed, self.rows, history, trace=trace)
        reference = self.static.score(seq, payload)
        group = reference['stratum']
        result = dict(player=player, start=self.static.start, stop=seq, section=self.section,
                      stratum=group, negative=self.static.negative)
        if 'exact' in reference:
            actual, hits = _score(forecast, payload)
            result.update(kind=_group(self.static.signals), observed=actual, exact=hits,
                          forecast=forecast, static=reference['predicted']['ordered'],
                          static_exact=reference['exact']['ordered'])
            if details and group == 'changed_input':
                result['events'] = [dict(seq=r.seq, tick=r.tick, kind=r.kind,
                                         amount=r.amount if math.isfinite(r.amount) else None)
                                    for r in self.rows]
                if forecast['reason'] is None:
                    for event, step in zip(result['events'], trace, strict=True):
                        event.update(step)
        # A new direct header can train later sections only.
        history.update(self.seed, self.rows, Header.read(payload))
        return result


def _observe(book, labels, details):
    histories = {a: History() for a in labels}
    opened = {}
    groups = defaultdict(Counter)
    controls = defaultdict(Counter)
    reasons, unscored = Counter(), Counter()
    checks = [] if details else None
    forms = {i: op for i, (op, _) in enumerate(book.forms) if op in _FORMS and op != 0x03fb}
    for seq, code in enumerate(book.codes):
        op = forms.get(code)
        if op is None:
            continue
        p = book.wire(seq)[10:]
        actor, = struct.unpack_from('>I', p, 8 if op == 0x03f3 else 0)
        if actor not in labels:
            continue
        pos = book.position(seq)
        previous = opened.get(actor)
        if op != 0x03f3:
            if previous is None or previous.section != pos.section:
                raise Withheld('before_player_header')
            previous.push(seq, pos.tick, op, p)
            continue
        if pos.section and pos.tick != book.position(book.sections[pos.section].start).tick:
            raise Withheld('late_header')
        opened[actor] = Interval(seq, p, pos.section)
        if previous is None:
            continue
        row = previous.score(labels[actor], seq, p, histories[actor], details)
        if checks is not None:
            for event in row.get('events', ()):
                cursor = book.position(event['seq'])
                event.update(tie=cursor.tie, record_time=cursor.record_time,
                             projected_time=cursor.projected_time)
            checks.append(row)
        group = row['stratum']
        if 'exact' not in row:
            unscored[group] += 1
            continue
        moving = row['exact']['value']
        _paired(groups[group], row['static_exact'], moving)
        groups[group]['joint'] += int(row['exact']['joint'] is True)
        if row['forecast']['reason']:
            reasons[group + '.' + row['forecast']['reason']] += 1
        if group == 'changed_input':
            _paired(groups['changed.' + row['kind']], row['static_exact'], moving)
            for key, value in row['forecast']['controls'].items():
                target = row['observed']['value']
                control = _same(value, target)
                if moving is None or control is None:
                    controls[key]['unpaired'] += 1
                else:
                    controls[key]['primary' if moving and not control else
                                  'control' if control and not moving else
                                  'both' if moving else 'neither'] += 1
                controls[key]['exact'] += int(control is True)
                controls[key]['withheld'] += int(control is None)
                controls[key]['total'] += 1
    unscored['no_next_header'] += len(opened)
    return dict(groups=groups, reasons=reasons, controls=controls, unscored=unscored, checks=checks)


def analyze(series, *, details=False):
    empty = dict(schema=SCHEMA, event_meaning=None, hud_verified=False, application_verified=False)
    try:
        book, labels = _inputs(series)
        result = _observe(book, labels, details)
    except Withheld as exc:
        return dict(empty, status='withheld', reason=str(exc))
    return dict(empty, status='observed', sections=len(book.sections), records=len(book),
                projected_reversals=book.reversals, players=len(labels), **result)


def read(path, *, details=False):
    try:
        files = numbered_sections(path)
        if any(p.is_symlink() or not p.is_file() for _, p in files):
            raise ValueError
        return analyze(tuple((i, p.read_bytes()) for i, p in files), details=details)
    except (OSError, ValueError, OverflowError):
        return dict(schema=SCHEMA, status='withheld', reason='invalid_input')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('replay', type=Path, help='one authorized local .0.vgr series')
    parser.add_argument('--details', action='store_true', help='include private record checks')
    args = parser.parse_args(argv)
    result = read(args.replay, details=args.details)
    print(json.dumps(result, sort_keys=True, allow_nan=False, separators=(',', ':')))
    return 0 if result['status'] == 'observed' else 2


if __name__ == '__main__':
    raise SystemExit(main())
