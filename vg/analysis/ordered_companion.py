"""Opt-in audit of immediate 043e/22 -> 0440/14 rows, in physical order."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import struct

from vg.core.native_query import AuditedFrames
from vg.core.recorded_mode import nominal_layout, recorded_game_mode


SCHEMA = "vgr.ordered_companion.v1"
# Decimal selectors and wire signatures. No game label is attached.
TAGS = {206: 8, 806: 13}
WIDTHS = {0x03f2: (122, 126), 0x03f3: (746, 750), 0x040b: (6,), 0x043e: (22,),
          0x0440: (14,), 0x0452: (6,), 0x048d: (1614,), 0x03f1: (6,)}
SUFFIX = b'\xff' * 4 + bytes(4)


class _Hold(ValueError):
    pass


def _word(p, start=0):
    return struct.unpack_from('>I', p, start)[0]


def _validated(parts):
    data = AuditedFrames(tuple(parts))
    q = data.query
    if not data or not q.valid or not q.audit.game_time_mapping_valid:
        raise _Hold('input_or_clock')
    previous = roster = mode = None
    n = 0
    markers = []
    for i, frame in enumerate(q.frames):
        if i != frame.number or not frame.records:
            raise _Hold('sections')
        current = recorded_game_mode(frame.records)
        size = nominal_layout(current)[0]
        if frame.anchor_record_time != frame.records[0].timestamp:
            raise _Hold('anchor')
        if size not in (3, 5) or (mode and mode != current):
            raise _Hold('mode')
        mode = current
        players = {}
        for row in frame.records:
            now, op, p = row.timestamp, row.opcode, row.payload
            if previous is not None and not 0 <= now - previous <= 5:
                raise _Hold('gap')
            previous = now
            if op in WIDTHS and len(p) not in WIDTHS[op]:
                raise _Hold('width')
            if op == 0x03f3:
                key = _word(p, 8)
                if (key in players or key in (0, 0xffffffff)
                        or len(p) != (746 if i else 750)):
                    raise _Hold('roster')
                players[key] = (bytes(p[:8]), p[15])
            elif op in (0x0452, 0x048d, 0x03f1):
                markers.append((op, n, i, now))
            n += 1
        if Counter(side for _, side in players.values()) != {1: size, 2: size}:
            raise _Hold('roster')
        if roster is not None and roster != players:
            raise _Hold('roster')
        roster = players
    if ([x[0] for x in markers] != [0x0452, 0x048d, 0x03f1]
            or markers[2][1] != markers[1][1] + 1
            or markers[1][2] != len(data) - 1 or markers[2][3] != previous):
        raise _Hold('terminal')
    return q.frames, set(roster), markers[0][1], n


def _scan(frames, players, stop):
    """Keep prefix decisions independent of the response and its timestamp."""
    counts = Counter()
    trials = []
    n = -1
    pending = None
    for frame in frames:
        epoch, timers = {}, {}
        live, blocked = set(), set()
        group = None
        seen, by_id, by_type = set(), set(), set()
        for row in frame.records:
            n += 1
            p, op = row.payload, row.opcode
            tick = (frame.number, row.timestamp)
            if tick != group:
                seen.clear()
                by_id.clear()
                by_type.clear()
                group = tick
            # Resolve at exactly n+1, without scanning forward or borrowing a later tag.
            linked = False
            if pending is not None:
                trial, at, subject, second = pending
                pending = None
                if n >= stop:
                    counts['cut'] += 1
                else:
                    trail = struct.pack('>H', TAGS[trial['selector']]) + SUFFIX
                    adjacent = op == 0x0440 and at == tick
                    linked = adjacent and p == struct.pack('>I', subject) + trail
                    trial['actual'] = 'exact' if linked else 'other' if adjacent else 'absent'
                    trial['second_exact'] = adjacent and p == struct.pack('>I', second) + trail
                    trial['other_tick'] = op == 0x0440 and at != tick
                    trials.append(trial)
            if n >= stop:
                if op in (0x043e, 0x0440):
                    counts[f'tail_{op:04x}'] += 1
                continue
            if op in (0x03f3, 0x03f2, 0x040b):
                key = _word(p, 0 if op == 0x040b else 8)
                if op != 0x03f3 and key in players:
                    raise _Hold('player_collision')
                if op == 0x040b:
                    live.discard(key)
                    blocked.discard(key)
                    epoch[key] = epoch.get(key, 0) + 1
                elif (key in live or key in (0, 0xffffffff)
                      or (len(p) == 122 and (key in epoch or row.timestamp != frame.records[0].timestamp))):
                    blocked.add(key)
                else:
                    live.add(key)
                continue
            if op not in (0x043e, 0x0440):
                continue
            key = _word(p)
            bound = key in live and key not in blocked
            if op == 0x0440:
                counts['targets'] += 1
                counts['unbound_target'] += not bound
                counts['roster_target'] += bound and key in players
                swapped = int.from_bytes(p[:4], 'little')
                counts['little_endian_bound'] += swapped in live and swapped not in blocked
                counts['fixed_suffix'] += p[6:] == SUFFIX
                counts['linked_targets'] += linked
                counts['known_tag'] += struct.unpack_from('>H', p, 4)[0] in TAGS.values()
                continue
            selector = struct.unpack_from('>H', p, 14)[0]
            if selector not in TAGS:
                counts['other_selector'] += 1
                continue
            counts['candidates'] += 1
            if not bound:
                counts['unbound_source'] += 1
                continue
            subject = (key, epoch.get(key, 0), selector)
            token = (subject, _word(p, 10))
            span = struct.unpack_from('>e', p, 8)[0]
            # Timer is a comparison arm only. It never changes the prediction.
            elapsed = row.timestamp - timers.get(subject, -float('inf'))
            trial = dict(record=n, selector=selector, repeat=subject in seen,
                         repeated_id=token in by_id, repeated_type=selector in by_type,
                         in_interval=elapsed < span, references_equal=key == _word(p, 4),
                         roster=key in players)
            pending = trial, tick, key, _word(p, 4)
            seen.add(subject)
            by_id.add(token)
            by_type.add(selector)
            timers[subject] = row.timestamp
    return counts, trials


def withheld(reason):
    return dict(schema=SCHEMA, status='withheld', reason=reason, game_meaning=None)


def report(parts, *, details=False):
    try:
        frames, players, stop, total = _validated(parts)
        counts, trials = _scan(frames, players, stop)
    except _Hold as e:
        return withheld(str(e))
    except (ValueError, OSError, struct.error):
        return withheld('input')
    arms = {}
    for t in trials:
        label = str(t['selector']) + ('_repeat' if t['repeat'] else '_first')
        a = arms.setdefault(label, Counter())
        a['n'] += 1
        a[t['actual']] += 1
        a['baseline'] += t['actual'] == 'exact'
        a['ordered'] += t['actual'] == ('absent' if t['repeat'] else 'exact')
    result = dict(schema=SCHEMA, status='observed', layout=len(players) // 2,
                  records=total, counts=dict(counts), arms=arms, game_meaning=None)
    if details:
        result['trials'] = trials
    return result


def _files(start):
    if not start.name.endswith('.0.vgr'):
        raise _Hold('input')
    pattern = re.compile(re.escape(start.name[:-6]) + r'\.([0-9]+)\.vgr\Z')
    paths = {}
    for p in start.parent.iterdir():
        m = pattern.fullmatch(p.name)
        if m:
            i = int(m[1])
            if i in paths or p.is_symlink() or not p.is_file() or not p.stat().st_size:
                raise _Hold('sections')
            paths[i] = p
    if paths.get(0) != start or set(paths) != set(range(len(paths))):
        raise _Hold('sections')
    for i in range(len(paths)):
        yield i, paths[i].read_bytes()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('frame0', type=Path)
    ap.add_argument('--details', action='store_true', help='Include local ordinals without IDs')
    args = ap.parse_args(argv)
    result = report(_files(args.frame0), details=args.details)
    print(json.dumps(result, allow_nan=False, sort_keys=True))
    return 0 if result['status'] == 'observed' else 2


if __name__ == '__main__':
    raise SystemExit(main())
