"""Prefix-only comparisons of contact order at roster 0430 rows.

Inputs and counters are deliberately handled on opposite sides of an
immutable prediction. The action's second word is a comparison only.
"""
from collections import Counter, defaultdict
from dataclasses import dataclass, field
import math
import struct

from .combat_pools import impact, resource
from .score_signals import Point, WIDTHS, word


LIMIT = 128  # per receiving roster slot; overflow is a hold, not a prefix sample
_WIRE = {**WIDTHS, 0x0434: (14,)}
_UNRESOLVED = {'zero', 'sentinel', 'unbound', 'inactive', 'same_stamp'}


def test(predicted, observed, *, blocked=False):
    if blocked:
        return 'withheld'
    if predicted is None or observed is None:
        return 'unknown'
    return 'true' if predicted == observed else 'false'


@dataclass(slots=True)
class _Trace:
    inputs: list = field(default_factory=list)
    writes: list = field(default_factory=list)
    origins: list = field(default_factory=list)
    reasons: list = field(default_factory=list)
    plain: tuple | None = None
    no_split: list = field(default_factory=list)

    def hold(self, reason):
        if reason not in self.reasons:
            self.reasons.append(reason)

    def room(self):
        if len(self.inputs) + len(self.writes) < LIMIT:
            return True
        self.hold('overflow')
        return False

    def append(self, info, step, cap):
        if not self.room():
            return
        self.inputs.append(info)
        value = info['operand']
        if value is None:
            self.hold('nonfinite')
            return
        if value < 0 and info['relation'] in _UNRESOLVED:
            self.hold('unresolved_sender')
        if not step or cap is None:
            self.hold('no_model')
            return
        before, after = step['before'], step['predicted']
        if before[0] > 0 and after[0] == 0:
            self.origins.append(info)
        if self.plain is None:
            self.plain = tuple(before)
        prior = self.plain
        self.plain = impact(prior, cap, value, split=False)
        if prior[0] > 0 and self.plain[0] == 0:
            self.no_split.append(info)

    def direct(self, seq, op, p, cap):
        if not self.room():
            return
        self.writes.append(seq)
        if op != 0x041d or p[8] == 1:
            self.hold('capacity')
            return
        value = struct.unpack_from('>f', p, 4)[0]
        if not math.isfinite(value) or cap is None:
            self.hold('no_model')
            return
        if p[8] == 0:
            if self.origins and p[9] and value > 0:
                self.hold('hp_restore')
            if value <= 0:
                self.hold('other_hp_writer')
        if self.plain is not None:
            self.plain = resource(self.plain, cap, p[8], p[9], value)

    def freeze(self, target, book, at):
        enemy = [v for v in self.inputs if v['relation'] == 'opponent'
                 and v['operand'] is not None and v['operand'] < 0]
        names = [v['player'] for v in enemy]
        if any(not book.live(k, at) for k, label in book.players.items() if label in names):
            self.hold('lost_sender')
        cross = self.origins[0] if len(self.origins) == 1 else None
        if len(self.origins) > 1:
            self.hold('multiple_zero')
        elif cross and cross['relation'] != 'opponent':
            self.hold('cross_' + cross['relation'])
        elif not cross and any(a['operand'] is not None and a['operand'] < 0 for a in self.inputs):
            self.hold('no_zero')
        candidate = cross['player'] if cross and not self.reasons else None
        plain = None
        if len(self.no_split) == 1 and self.no_split[0]['relation'] == 'opponent':
            plain = self.no_split[0]['player']
        rotated = None
        if candidate:
            team = book.identities[candidate][1]
            peers = [p for p in book.players.values() if book.identities[p][1] == team]
            rotated = peers[(peers.index(candidate) + 1) % len(peers)]
        controls = dict(first=names[0] if names else None, last=names[-1] if names else None,
                        rotate=rotated, no_split=plain)
        return dict(subject=target, inputs=self.inputs, direct=self.writes, candidate=candidate,
                    competitors=len(set(names)), multiple=len(set(names)) > 1,
                    boundary=cross['seq'] if cross else None, reasons=list(self.reasons), **controls)


@dataclass(slots=True)
class _Waiting:
    at: Point
    opening: dict
    counters: list = field(default_factory=list)
    post: list = field(default_factory=list)
    extra: int = 0

    def finish(self, why, blocked):
        o = self.opening
        # The first K after D has its own horizon. An invalid subsequent
        # assist must not retroactively select or erase a K.
        pair = len(self.counters) >= 2
        k = self.counters[1]['player'] if pair else None
        held = bool(o['reasons']) or (blocked and not pair)
        controls = {k0: test(o[k0], k, blocked=held) for k0 in ('first', 'last', 'rotate', 'no_split')}
        return dict(opening=self.at.seq, counters=self.counters, stop=why,
                    after_inputs=self.post, more_after=self.extra, k_player=k, controls=controls,
                    multiple=o['multiple'], k_test=test(o['candidate'], k, blocked=held),
                    pair_status='observed' if pair else 'withheld' if blocked else 'unknown',
                    assist_status='withheld' if blocked else 'observed' if len(self.counters) > 2 else 'unknown',
                    screen_test='unknown', kill_credit=None, target_confirmed=None)


def _relation(key, target, at, book, structures):
    if key in (0, 0xffffffff):
        return dict(relation='zero' if not key else 'sentinel', player=None, spawn=None)
    known = book.active.get(key)
    relation, player = 'unbound', None
    if known:
        if key in book.down and key != target:
            relation = 'inactive'
        elif known.origin.stamp >= at.stamp:
            relation = 'same_stamp'
        elif known.player:
            player = known.player
            side = book.identities[book.players[target]][1]
            relation = 'self' if key == target else 'ally' if side == known.team else 'opponent'
        elif (structures and structures.rows.get(key) == known.origin.seq and key not in structures.dead
              and structures.seek(at.seq, before=True)['status'] == 'candidate'):
            relation = 'structure_candidate'
        else:
            relation = 'unit'
    return dict(relation=relation, player=player, spawn=known.origin.seq if known else None)


class EncounterWindows:
    """Observe after the combat and score observers at this exact sequence."""

    def __init__(self, scores):
        self.book = scores.book
        self.rows = {}
        self.counts = Counter()
        self.unavailable = scores.unavailable or ('unsupported_roster' if self.book.limit is None else None)
        self.current = self.pending = None
        self.section = self.barrier = None
        self.traces = defaultdict(_Trace)
        self.loss = {}
        self.plays = {}

    def summary(self):
        return dict(counts=dict(self.counts), unavailable=self.unavailable,
                    pending=self.pending.at.seq if self.pending else None,
                    applied_damage=None, healing=None, absorption=None, kill_credit=None,
                    cast=None, winner=None, independently_observed=None)

    def _close(self, seq, why, blocked=True):
        if self.pending:
            result = self.pending.finish(why, blocked)
            self.counts['k.' + result['k_test']] += 1
            self.counts['closed'] += 1
            self.rows.setdefault(seq, {})['result'] = result
            self.pending = None

    def _counter(self, at, signal):
        q = self.pending
        counters = q.counters
        kind, player = signal['kind'], signal['player']
        subject = q.opening['subject']
        if not counters:
            if kind != 'D' or player != subject:
                return self._close(at.seq, 'first_not_d')
        elif len(counters) == 1:
            if kind != 'K':
                return self._close(at.seq, 'second_not_k')
        elif kind != 'A':
            return self._close(at.seq, 'counter', False)
        if counters:
            if self.book.identities[player][1] == self.book.identities[subject][1]:
                return self._close(at.seq, 'same_side_counter')
            if any(u['player'] == player for u in counters):
                return self._close(at.seq, 'duplicate_counter')
            if len(counters) > self.book.limit + 1:
                return self._close(at.seq, 'counter_capacity')
        counters.append(dict(seq=at.seq, player=player, kind=kind))

    def _advance(self, at, op, p, row):
        q = self.pending
        if not q:
            return
        if not q.at.covers(at):
            return self._close(at.seq, 'limit', False)
        if op == 0x0430:
            return self._close(at.seq, 'overlap')
        if op in (0x03f2, 0x03f3, 0x040b, 0x0432):
            if word(p, 8 if op in (0x03f2, 0x03f3) else 0)[0] in self.book.players:
                return self._close(at.seq, 'lifetime')
        if op == 0x041e and at.tick == q.at.tick:
            if self.book.players.get(word(p)[0]) == q.opening['subject']:
                if len(q.post) < LIMIT:
                    q.post.append(at.seq)
                else:
                    q.extra += 1
        raw_counter = ((op == 0x041c and p[12] in (41, 42))
                       or (op == 0x041d and p[8] in (11, 14)))
        if raw_counter:
            if 'score' not in row:
                return self._close(at.seq, 'unsupported_counter')
            self._counter(at, row['score'])

    def _input(self, at, p, item, combat, structures):
        target, source, value, code = struct.unpack_from('>IIfH', p)
        if target not in self.book.players or target in self.book.down:
            return
        trace = self.traces[target]
        actor = self.book.live(target, at)
        if not actor:
            trace.hold('target_unbound')
        source_info = _relation(source, target, at, self.book, structures)
        play = self.plays.get(source)
        selector = None
        if (play and source_info['spawn'] == play[0] and 0 <= at.stamp - play[1] <= 2):
            receiver = self.book.live(play[2], at) if play[2] is not None else None
            selector = dict(play[3], same_time=play[1] == at.stamp,
                            same_receiver=(play[2] == target) if receiver else None)
        step = item.get('step')
        before, after, delta = None, None, None
        if step and actor and item.get('anchor') == actor.origin.seq:
            before, after = step['before'], step['predicted']
            delta = [v-u for u, v in zip(before, after, strict=True)]
        else:
            step = None
        info = dict(**source_info, seq=at.seq, operand=value if math.isfinite(value) else None,
                    code=code, flags=list(p[14:16]), selector=selector, before=before, after=after,
                    pool_delta=delta, model_stop=None if step else self.loss.get(target))
        cap = combat.rows.get(actor.origin.seq, {}).get('capacity') if actor else None
        trace.append(info, step, cap)

    def _opening(self, at, p, row, structures, context):
        target = word(p)[0]
        name = self.book.players.get(target)
        if not name:
            return
        trace = self.traces.pop(target, _Trace())
        bound = row.get('action', {}).get('subject') == name
        if not bound:
            trace.hold('target_unbound')
        if self.barrier == at.tick:
            trace.hold('width')
        # No +4, future K/D/A or display value participates in freeze().
        frozen = trace.freeze(name, self.book, at)
        ref = _relation(word(p, 4)[0], target, at, self.book, structures)
        frozen.update(action=ref, subject_bound=bound, prior_gate='prior' in context,
                      action_test=test(frozen['candidate'], ref['player'], blocked=bool(frozen['reasons'])))
        self.rows.setdefault(at.seq, {})['opening'] = frozen
        self.pending = _Waiting(at, frozen)
        self.counts['opened'] += 1
        self.counts['multi'] += frozen['multiple']
        for item in frozen['inputs']:
            self.counts['input.' + item['relation']] += 1
        for reason in frozen['reasons']:
            self.counts['held.' + reason] += 1

    def observe(self, seq, section, record, scores, combat, context, *, gap=False, structures=None):
        if self.unavailable:
            return
        op, p = record.opcode, record.payload
        if gap or self.section != section:
            self._close(seq, 'gap' if gap else 'section')
            self.loss.clear()
            self.plays.clear()
            self.traces.clear()
            self.section = section
        if scores.tick != self.current:
            self.current = scores.tick
            self.traces.clear()
        if op in _WIRE and len(p) not in _WIRE[op]:
            self._close(seq, 'width')
            self.barrier = self.current
            self.plays.clear()
            return
        if not self.pending and op not in _WIRE and op not in (0x0415, 0x0416):
            return
        at = Point(seq, record.timestamp, scores.tick)
        row = scores.rows.get(seq, {})
        self._advance(at, op, p, row)
        if op not in _WIRE and op not in (0x0415, 0x0416):
            return
        item = combat.rows.get(seq, {})
        if op in (0x0415, 0x0416):
            if 'play' not in item:
                self.plays.clear()
                return
            actor = word(p)[0]
            if actor in self.book.players and self.book.live(actor, at):
                choice = item['play']
                peer = word(p, 4)[0] if op == 0x0415 else None
                if not self.book.live(peer, at):
                    peer = None
                self.plays[actor] = (item['anchor'], at.stamp, peer,
                                     dict(seq=seq, form=f'{op:04x}', index=choice['index'], rank=choice['rank'],
                                          status=choice['status'], cast=None, ready=None))
            return
        who = word(p, 8 if op in (0x03f2, 0x03f3) else 0)[0]
        if who not in self.book.players:
            return
        if op in (0x03f2, 0x03f3, 0x040b, 0x0432):
            self.plays.pop(who, None)
            self.loss.pop(who, None)
            if who in self.traces:
                self.traces[who].hold('lifetime')
        if 'review' in item and 'observation' not in item:
            self.loss[who] = dict(seq=seq, reason=item['review'])
        if op == 0x041e:
            self._input(at, p, item, combat, structures)
        elif op == 0x0430:
            self._opening(at, p, row, structures, context)
        elif who in self.traces and (op == 0x0434 or op == 0x041c and p[12] == 0
                                     or op == 0x041d and p[8] in (0, 1, 4, 5)):
            cap = combat.rows.get(item.get('anchor'), {}).get('capacity')
            self.traces[who].direct(seq, op, p, cap)
