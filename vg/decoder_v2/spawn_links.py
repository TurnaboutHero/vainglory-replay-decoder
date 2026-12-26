"""Opt-in 03f2 spawn reference comparisons. No ownership or position inference."""

import argparse
from collections import Counter
import json
import struct
import sys

from vg.analysis.combat_projectiles import FORMS
from vg.analysis.impact_accounting import Withheld
from vg.analysis.score_signals import Point, word
from vg.analysis.spawn_comparisons import Comparisons
from vg.analysis.spawn_section import SIZES, SpawnSection
from vg.analysis.spawn_tags import MOTION
from vg.analysis.status_spans import ANCHORS
from vg.core.recorded_mode import nominal_layout, recorded_game_mode
from .impact_totals import _roster


SCHEMA = 'decoder_v2.spawn_links.v1'


def _location(book, seq):
    if seq is None:
        return None
    p = book.position(seq)
    return dict(seq=seq, section=p.section, offset=p.offset, tick=p.tick, tie=p.tie,
                opcode=f'{p.opcode:04x}', width=p.payload_length, record_time=p.record_time,
                projected_time=p.projected_time)


def _describe(view, detail):
    if not detail:
        return None
    obs, checks = detail

    def place(seq):
        return _location(view.book, seq)

    tag = obs.tag
    return dict(at=place(obs.at.seq), actor=view.alias(obs.at.seq, 'actor', obs.actor),
                peer=view.alias(obs.peer_at, 'actor', obs.peer) if obs.bound else None,
                peer_at=place(obs.peer_at), binding=obs.binding, same_side_byte=obs.same_side,
                checks={k: dict(status=v['status'], at=place(v['seq']), self_reference=v['self_reference'])
                        for k, v in checks.items()},
                closed_by=obs.closed_by, close=place(obs.close_seq), destroy=place(obs.destroy),
                next=dict(status=obs.next_status, at=place(obs.next_seq)),
                tag=dict(state=tag.state, previous=place(tag.previous), retired=place(tag.retired),
                         first_use=place(tag.first_use), last_use=place(tag.last_use), uses=tag.uses))


_EVENTS = {0x0415, 0x041e, 0x040b, *ANCHORS, *MOTION, *FORMS}


def _event(view, current, at, row):
    """Take a prefix view before processing this event, including before a cut."""
    op, p = row.opcode, row.payload
    if op in MOTION or op in FORMS:
        slots = current.tags.slots(op, p)
        roles = [(i, *current.tags.resolve(p[i])) for i in slots]
    else:
        roles = []
        for i in ((0,) if op == 0x040b else (0, 4)):
            key, = word(p, i)
            state = ('zero' if not key else 'sentinel' if key == 0xffffffff else
                     'bound' if key in current.life.active else
                     'closed' if key in current.life.seen else 'missing')
            roles.append((i, state, key if state == 'bound' else None))
    refs = []
    for i, status, key in roles:
        actor = peer = source = peer_source = None
        if key is not None:
            source = current.life.active[key].origin.seq
            actor = view.alias(source, 'actor', key)
            obs = current.by_actor.get(key)
            if obs and obs.bound and not obs.closed_by:
                peer_source = obs.peer_at
                peer = view.alias(peer_source, 'actor', obs.peer)
        refs.append(dict(offset=i, status=status, actor=actor, spawn=_location(view.book, source),
                         prior_peer=peer, peer_at=_location(view.book, peer_source)))
    return dict(at=_location(view.book, at.seq), references=refs)


def _scan(view, record, event, *, visit=None, additional=()):
    """Optionally expose the pre-row bindings to a local index builder.

    Callers must discard provisional observations if any section is withheld.
    Additional rows are read-only for the visitor, never spawn inputs.
    """
    book = view.book
    if not book.clock.valid or book.missing or book.issues:
        raise Withheld('record_order')
    if book.gaps:
        raise Withheld('record_gap')
    players, sides = _roster(view)
    study = Comparisons(record)
    tracked = set()
    for i, (op, width) in enumerate(book.forms):
        if op in SIZES:
            if width not in SIZES[op]:
                raise Withheld('unsupported_width')
            tracked.add(i)
        elif visit is not None and op in additional:
            tracked.add(i)
    identities = {}
    mode = previous = None
    trace = None
    for span in book.sections.values():
        stamp = book.record(span.start).timestamp
        current = SpawnSection(study, span.number, stamp, players, sides, identities)
        anchor = False
        for seq in range(span.start, span.stop):
            if book.codes[seq] not in tracked:
                continue
            p = book.position(seq)
            row = book.record(seq)
            if row.opcode == 0x046f:
                name = recorded_game_mode((row,))
                size, _ = nominal_layout(name)
                if (not size or anchor or mode not in (None, name) or p.record_time != stamp
                        or Counter(sides.values()) != {1: size, 2: size}):
                    raise Withheld('mode_or_layout')
                mode, anchor = name, True
            else:
                at = Point(seq, p.record_time, p.tick)
                if seq == event:
                    trace = _event(view, current, at, row)
                if visit is not None:
                    visit(current, at, row)
                if row.opcode in SIZES:
                    current.read(at, row.opcode, row.payload)
        if not anchor or current.heroes != players.keys():
            raise Withheld('incomplete_header')
        if previous:
            previous.finish(current)
        previous = current
    if previous:
        previous.finish(None)
    return dict(status='observed', counts=dict(study.counts), examples=study.examples, event=trace,
                team_size=len(players) // 2, detail=_describe(view, study.detail))


def spawn_report(view, *, record=None, event=None):
    """Return aggregated numeric tests and optionally trace one 03f2 row."""
    book = view.book
    if record is not None and (type(record) is not int or not 0 <= record < len(book)
                               or book.record(record).opcode != 0x03f2):
        raise ValueError('expected the index of a spawn row')
    if event is not None and (record is not None or type(event) is not int or not 0 <= event < len(book)
                              or book.record(event).opcode not in _EVENTS):
        raise ValueError('expected one tracked event index')
    result = dict(schema_version=SCHEMA, scope='serialized_peer_references', mapped=book.mapped, event=None,
                  reasons=[], counts={}, examples={}, detail=None, team_size=None,
                  owner=None, unit_kind=None, position=None, hit=None, kill_credit=None)
    try:
        result.update(_scan(view, record, event))
    except Withheld as exc:
        result.update(status='withheld', reasons=[str(exc)])
    return result


def main(argv=None):
    from .record_inspection import Inspection

    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('start', help='local recording start (.0.vgr)')
    parser.add_argument('--packed', action='store_true', help='require an audited packed recording')
    select = parser.add_mutually_exclusive_group()
    select.add_argument('--event', type=int, help='trace the earlier spawn references at a tracked event')
    select.add_argument('--record', type=int, help='inspect a 03f2 by zero-based ledger sequence number')
    args = parser.parse_args(argv)
    try:
        view = Inspection(args.start, packed=args.packed)
        encoded = json.dumps(spawn_report(view, record=args.record, event=args.event), allow_nan=False, sort_keys=True)
        view.recheck()
    except (ValueError, IndexError, OSError, KeyError, OverflowError, struct.error):
        print('Check the local recording, packing and spawn record index.', file=sys.stderr)
        return 2
    print(encoded)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
