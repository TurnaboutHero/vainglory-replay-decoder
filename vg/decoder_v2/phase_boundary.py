"""Opt-in, ordinal-only audit of 0478/14 and the next same-reference boundary."""
import argparse
from bisect import bisect_right
from collections import Counter
from dataclasses import dataclass, field
import json
from pathlib import Path
import struct

from vg.analysis.impact_accounting import Withheld
from vg.core.native_query import AuditedFrames
from vg.core.native_roster import read_native_roster
from vg.core.replay_input import numbered_sections

from .impact_totals import _boundaries, _stream
from .record_ledger import Ledger

_WIDTHS = {0x03f2: (122, 126), 0x040b: (6,), 0x042c: (6,), 0x0478: (14,)}
_SCHEMA = 'decoder_v2.phase_boundary.v1'


@dataclass
class _Span:
    signature: bytes
    section: int
    stop: int
    cause: str = 'terminal'
    seen: bool = False
    prior_c: bool = False
    ordered: list[int] = field(default_factory=list)
    candidates: list[int] = field(default_factory=list)


def _tag(row):
    """Response shape, never used to choose between eligible rows."""
    p = row.payload
    if row.opcode == 0x042c:
        return {(0, 0): 'c00', (0, 3): 'c03'}.get(tuple(p[4:6]), 'c_other')
    if p[9:] == bytes(5):
        if p[4:8] == bytes(4) and p[8] in (0, 1, 3):
            return 'p' + str(p[8])
        if p[8] == 2 and struct.unpack_from('>f', p, 4)[0] in (10.0, 20.0):
            return 'p2'
    return 'p_other'


def _index(book, terminal):
    """Keep prefix decisions separate from later observations and lifetime cuts."""
    live, anchors, any_ref, declared = {}, [], [], set()
    forms = {i: op for i, (op, _) in enumerate(book.forms) if op in _WIDTHS}

    def cut(key, at, why):
        old = live.pop(key, None)
        if old is not None:
            old.stop, old.cause = at, why

    for section, part in book.sections.items():
        if part.start >= terminal:
            break
        start = book.record(part.start).timestamp
        for seq in range(part.start, min(part.stop, terminal)):
            op = forms.get(book.codes[seq])
            if op is None:
                continue
            row = book.record(seq)
            p = row.payload
            if op == 0x03f2:
                definition, _, key = struct.unpack_from('>III', p)
                sig = bytes(p[:8]) + bytes(p[112:116]) + bytes(p[121:122])
                span = live.get(key)
                if (span and len(p) == 122 and span.signature == sig
                        and span.section + 1 == section and row.timestamp == start):
                    span.section = section
                else:
                    cut(key, seq if not span or span.section == section else part.start, 'declaration')
                    if (key not in declared and len(p) == 126 and 349 <= definition <= 354
                            and key not in (0, 0xffffffff)):
                        live[key] = _Span(sig, section, terminal)
                declared.add(key)
                continue
            key = struct.unpack_from('>I', p)[0]
            if key in live and live[key].section != section:
                cut(key, part.start, 'missing_header')
            if op == 0x040b:
                declared.discard(key)
                cut(key, seq, 'removed')
                continue
            eligible = op == 0x0478 or p[4] == 0
            if eligible:
                any_ref.append(seq)
            span = live.get(key)
            if op == 0x0478:
                anchors.append((seq, span, bool(span and span.seen), bool(span and span.prior_c)))
            if span:
                span.ordered.append(seq)
                if eligible:
                    span.candidates.append(seq)
                if op == 0x042c:
                    span.prior_c = True
                else:
                    span.seen = True
        for key, span in list(live.items()):
            if span.section != section:
                cut(key, part.start, 'missing_header')
    return anchors, any_ref


def _observe(book, anchor, any_ref, nominal):
    seq, span, repeat, prior_c = anchor
    row = book.record(seq)
    tag = _tag(row)
    out = dict(record=seq, tag=tag)
    if not span or tag == 'p_other':
        return dict(out, status='unbound' if not span else 'unsupported')
    delay = struct.unpack_from('>f', row.payload, 4)[0] if tag == 'p2' else nominal
    end = row.timestamp + delay + 0.5

    def following(indices):
        i = bisect_right(indices, seq)
        if i < len(indices) and indices[i] < span.stop:
            return indices[i]
        return None

    def observe(n):
        if n is None or book.record(n).timestamp > end:
            return dict(shape='none')
        other = book.record(n)
        return dict(record=n, shape=_tag(other), lag=other.timestamp - row.timestamp,
                    cross=book.position(n).section != book.position(seq).section)

    nxt = following(span.ordered)
    immediate = (nxt == seq + 1 and book.position(nxt).tick == book.position(seq).tick
                 and _tag(book.record(nxt)) == 'c00')
    out.update(repeat=repeat, prior_c=prior_c, delay=delay, immediate=immediate)
    # Equal-time cuts are censored even when an apparent response came first.
    if book.record(span.stop).timestamp <= end:
        return dict(out, status=span.cause)
    response = observe(following(span.candidates))
    shape = response['shape']
    expected = ('c03',) if prior_c else ('p0', 'p3')
    hit = shape in expected and abs(response['lag'] - delay) <= 0.5
    return dict(out, status='observed', response=response, raw_next=observe(nxt),
                any_reference=observe(following(any_ref)), hit=hit)


def _withheld(reason):
    return dict(schema=_SCHEMA, status='withheld', reason=reason, game_meaning=None)


def report(parts, *, details=False):
    try:
        frames = AuditedFrames(tuple(parts))
        if not frames or not frames.query.valid:
            raise Withheld('input_or_clock')
        roster = read_native_roster(frames)
        teams = {p.entity_id: p.team_id for p in roster.players}
        if (not roster.valid or not teams or len(teams) != len(roster.players)
                or teams.keys() & {0, 0xffffffff}):
            raise Withheld('roster')
        book = Ledger(frames)
        terminal, _, _ = _boundaries(book)
        if any(op in _WIDTHS and width not in _WIDTHS[op] for op, width in book.forms):
            raise Withheld('unsupported_width')
        for _ in _stream(book, teams):
            pass  # Check mode, identities and the tail, including after the marker.
        anchors, any_ref = _index(book, terminal)
        if len(teams) not in (6, 10):
            raise Withheld('mode_or_layout')
        nominal = 10 if len(teams) == 6 else 20
        trials = [_observe(book, a, any_ref, nominal) for a in anchors]
    except Withheld as exc:
        return _withheld(str(exc))
    except (OSError, ValueError):
        return _withheld('input')
    statuses = Counter(t['status'] for t in trials)
    statuses['after_marker'] = book.variants[0x0478, 14] - len(trials)
    arms = {}
    for t in trials:
        if 'repeat' not in t:
            continue
        name = ('repeat' if t['repeat'] else 'first') + ('_positive' if t['tag'] == 'p2' else '_zero')
        c = arms.setdefault(name, Counter())
        c['n'] += 1
        c['immediate_c00'] += t['immediate']
        if t['status'] == 'observed':
            c['complete'] += 1
            c['joint_hits'] += t['hit']
    result = dict(schema=_SCHEMA, status='observed', counts=dict(statuses), arms=arms,
                  game_meaning=None)
    if details:
        result['windows'] = trials
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('frame0', type=Path)
    parser.add_argument('--details', action='store_true', help='include ordinal-level local evidence')
    args = parser.parse_args(argv)
    try:
        paths = numbered_sections(args.frame0)
        if any(p.is_symlink() or not p.is_file() for _, p in paths):
            raise ValueError
        result = report(((i, p.read_bytes()) for i, p in paths), details=args.details)
    except (ValueError, OSError):
        result = _withheld('input')
    print(json.dumps(result, sort_keys=True, allow_nan=False))
    return 0 if result['status'] == 'observed' else 2


if __name__ == '__main__':
    raise SystemExit(main())
