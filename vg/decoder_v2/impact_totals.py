"""Read-only source-slot accounting, separate from game results and screen timing."""
from collections import Counter
import math
import struct

from vg.analysis.impact_accounting import Accumulator, Withheld, read_slots
from vg.analysis.combat_pools import equal, impact, observed
from vg.core.recorded_mode import nominal_layout, recorded_game_mode


SCHEMA = 'decoder_v2.impact_totals.v1'
_FORMS = {
    0x03ee: (216, 222), 0x03f2: (122, 126), 0x03f3: (746, 750), 0x040b: (6,),
    0x041c: (22,), 0x041d: (14,), 0x041e: (22,), 0x0430: (14,), 0x0432: (22,),
    0x0434: (14,), 0x0452: (6,), 0x046f: (69,), 0x048d: (1614,), 0x03f1: (6,),
}


def _word(p, at=0):
    return struct.unpack_from('>I', p, at)[0]


def _boundaries(book):
    if book.issues or book.missing or not book.mapped or book.gaps:
        raise Withheld('recording_coverage')
    if any(op in _FORMS and width not in _FORMS[op] for op, width in book.forms):
        raise Withheld('unsupported_width')
    locators = []
    for op, reason in ((0x0452, 'marker'), (0x048d, 'snapshot'), (0x03f1, 'request')):
        form = op, _FORMS[op][0]
        if book.variants[form] != 1:
            raise Withheld('missing_or_repeated_' + reason)
        locators.append(book.codes.index(book.forms.index(form)))
    marker, snapshot, end = locators
    if (not marker < snapshot == end - 1 or book.position(snapshot).section != max(book.sections)
            or book.record(end).timestamp != book.record(len(book) - 1).timestamp):
        raise Withheld('boundary_order')
    return marker, snapshot, end


def _roster(view):
    aliases = view.state.xp.players
    sides = {p['key']: p['team'] for p in view.state.profiles}
    if (not view.state.roster_valid or not aliases or set(aliases) & {0, 0xffffffff}
            or len(aliases) != len(sides) or set(aliases.values()) != sides.keys()):
        raise Withheld('roster')
    return aliases, {a: sides[name] for a, name in aliases.items()}


def _stream(book, teams):
    """Validate every section including the tail, not just the first spawn."""
    forms = {i: op for i, (op, _) in enumerate(book.forms) if op in _FORMS}
    identity = {}
    mode = None
    for section, span in book.sections.items():
        declared = set()
        spawned = set()
        for seq in range(span.start, span.stop):
            op = forms.get(book.codes[seq])
            if op is None:
                continue
            row = book.record(seq)
            p = row.payload
            if op == 0x046f:
                current = recorded_game_mode((row,))
                size, _ = nominal_layout(current)
                if (not size or mode is not None and current != mode
                        or Counter(teams.values()) != {1: size, 2: size}
                        or row.timestamp != book.record(span.start).timestamp):
                    raise Withheld('mode_or_layout')
                mode = current
            elif op == 0x03ee:
                actor, definition, skin = struct.unpack_from('>III', p, 160)
                if ((actor, len(p)) in declared or teams.get(actor) != p[210]
                        or identity.setdefault(actor, (definition, skin)) != (definition, skin)):
                    raise Withheld('changed_roster')
                declared.add((actor, len(p)))
            elif op == 0x03f3:
                definition, skin, actor = struct.unpack_from('>III', p)
                if (actor in spawned or (actor, 216) not in declared or teams.get(actor) != p[15]
                        or identity.get(actor) != (definition, skin)
                        or len(p) != (746 if section else 750) or _word(p, 326) or _word(p, 705) != 1):
                    raise Withheld('spawn_identity')
                spawned.add(actor)
            elif op in (0x03f2, 0x040b):
                if _word(p, 8 if op == 0x03f2 else 0) in teams:
                    raise Withheld('reused_or_removed')
            elif op == 0x041e:
                if any(a in teams and a not in spawned for a in struct.unpack_from('>II', p)):
                    raise Withheld('before_spawn')
            yield seq, op, p
        if spawned != teams.keys():
            raise Withheld('missing_spawn')


def _model_step(combat, seq, target):
    # Existing same-subject projection. Never use a later observed value to
    # decide which inputs to substitute, or continue through a lifetime cut.
    item = combat.rows.get(seq, {})
    if item.get('player') == target and 'step' in item:
        step = item['step']
        return step['before'], step['predicted']
    return None


def _cuts_model(op, p):
    return (op in (0x0430, 0x0432, 0x0434)
            or op == 0x041c and p[12] == 0
            or op == 0x041d and (p[8] == 1 or p[8] in (0, 4, 5) and p[9] > 1))


def _next_words(book, at, dst, value, transition):
    """Additional check on just the final step. Never repair a slot sum."""
    if transition is None or min(transition[0][0], transition[1][0]) <= 0:
        return dict(withheld='no_live_step')
    successor = book.sections.get(at.section + 1)
    if not successor:
        return dict(withheld='no_successor')
    for seq in range(at.seq + 1, successor.stop):
        op = book.forms[book.codes[seq]][0]
        if op not in _FORMS:
            continue
        row = book.record(seq)
        p = row.payload
        if op == 0x03f3 and _word(p, 8) == dst:
            delta = row.timestamp - at.record_time
            if row.timestamp != successor.anchor[0] or not 0 < delta <= 1:
                return dict(withheld='header_time')
            try:
                words, _ = observed(p)
            except ValueError:
                return dict(withheld='observation')
            # Same pre-step values on both sides. A negative operand cannot
            # increase HP, so its prior value suffices as an upper bound.
            before, predicted = transition
            plain = impact(before, before[0], value, split=False)
            return dict(seq=seq, record_delta=delta, observed=list(words), plain=list(plain),
                        different=not equal(predicted, plain), split_equal=equal(predicted, words),
                        plain_equal=equal(plain, words))
        if (op == 0x041e or op == 0x041d and p[8] in (0, 4, 5) or _cuts_model(op, p)) and _word(p) == dst:
            return dict(withheld='intervening_write')
    return dict(withheld='missing_header')


def _previous(book, at, payload):
    """Closest exact payload repeat in this section, excluding envelope time."""
    form = book.codes[at.seq]
    for seq in range(at.seq - 1, book.sections[at.section].start - 1, -1):
        if book.codes[seq] == form and book.record(seq).payload == payload:
            return seq
    return None


def _collect(view, record):
    book, combat = view.book, view.combat
    marker, snapshot, request = _boundaries(book)
    aliases, teams = _roster(view)
    slots = read_slots(book.record(snapshot).payload, teams)
    accounts = {key: Accumulator(contrast=combat is not None) for key in aliases}
    counts = Counter()
    detail = None
    stamp = book.record(snapshot).timestamp
    cuts = set()
    for seq, op, p in _stream(book, teams):
        if op == 0x03f3:
            cuts.discard(_word(p, 8))
        if combat is not None and _cuts_model(op, p) and _word(p) in teams:
            cuts.add(_word(p))
        if op != 0x041e:
            continue
        dst, src, value = struct.unpack_from('>IIf', p)
        if not math.isfinite(value):
            raise Withheld('operand')
        step = movement = None
        if seq > snapshot:
            status = 'after_snapshot'
        elif value >= 0:
            status = 'nonnegative'
        elif dst not in teams or src not in teams:
            status = 'not_roster_pair'
        elif teams[dst] == teams[src]:
            status = 'same_team'
        else:
            status = 'included'
            if combat is not None and dst not in cuts:
                step = _model_step(combat, seq, aliases[dst])
            movement = accounts[src].add(seq, p[14], -value, step)
            counts['after_marker'] += int(seq > marker)
            counts['same_time_before'] += int(book.record(seq).timestamp == stamp)
        counts[status] += 1
        if seq == record:
            at = book.position(seq)
            detail = dict(seq=seq, status=status, section=at.section, tick=at.tick, tie=at.tie,
                          record_time=at.record_time, source=aliases.get(src), receiver=aliases.get(dst),
                          signed_operand=value, channel=p[14], expected_step=movement,
                          model_step=dict(before=step[0], after=step[1]) if step else None,
                          previous_identical=_previous(book, at, p), next_observation=None)
            if combat is not None and status == 'included':
                detail['next_observation'] = _next_words(book, at, dst, value, step)
    if not counts['included']:
        raise Withheld('no_inputs')
    players = []
    for actor, account in accounts.items():
        index, observed = slots[actor]
        players.append(dict(player=aliases[actor], team=teams[actor], slot=index, **account.compare(observed)))
    active = [r for r in players if r['inputs']]
    exact = sum(row['exact'] for row in players)
    return dict(status='exact' if exact == len(players) else 'mismatch', players=players, detail=detail,
                active_sources=len(active), active_exact=sum(row['exact'] for row in active),
                exact_sources=exact, counts=dict(counts),
                boundary=dict(marker=marker, snapshot=snapshot, request=request, snapshot_time=stamp))


def impact_report(view, *, record=None):
    """Compare full-recording slot words. Optional detail never changes the cutoff."""
    if record is not None and (type(record) is not int or not 0 <= record < len(view.book)
                               or view.book.record(record).opcode != 0x041e):
        raise ValueError('expected an index of an impact record')
    result = dict(schema_version=SCHEMA, scope='serialized_words_only', reasons=[],
                  columns=['total', 'channel_0', 'channel_1', 'channel_2'],
                  applied_damage=None, applied_healing=None, shield_absorption=None, kill_credit=None)
    try:
        result.update(_collect(view, record))
    except Withheld as exc:
        result.update(status='withheld', reasons=[str(exc)], players=[], detail=None)
    return result


def main(argv=None):
    import argparse
    import json
    import sys

    from .record_inspection import Inspection

    parser = argparse.ArgumentParser(description='Compare recorded source totals locally. No hit or kill attribution.')
    parser.add_argument('start', help='local recording start (.0.vgr)')
    parser.add_argument('--packed', action='store_true', help='require a supported packed chain')
    parser.add_argument('--contrast', action='store_true', help='also test a partial HP-model substitution')
    parser.add_argument('--record', type=int, help='trace one 041e by zero-based record index')
    args = parser.parse_args(argv)
    try:
        view = Inspection(args.start, packed=args.packed, combat=args.contrast)
        output = json.dumps(impact_report(view, record=args.record), sort_keys=True, allow_nan=False)
        view.recheck()
    except (OSError, ValueError, OverflowError, struct.error):
        print('Check the input recording, packing and record index.', file=sys.stderr)
        return 2
    print(output)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
