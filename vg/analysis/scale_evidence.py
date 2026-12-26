"""Opt-in comparisons of signed wire magnitudes, without combat attribution.

The opening and the first response are separate immutable results. In
particular a later timer signal can affect the response-time diagnostic,
but cannot affect the frozen forecast. Record timestamps are not game ticks.
"""
from collections import Counter
import struct

from .combat_projectiles import FORMS
from .launch_evidence import _numeric
from .scale_signals import FACTOR, KIND, Markers, Transfers, factor
from .score_signals import WIDTHS, word
from .status_spans import ANCHORS, STATUS_OPS


SCALE_GROUPS = (
    'scale-open', 'scale-check', 'scale-gain', 'scale-loss', 'scale-miss',
    'scale-held', 'scale-direction', 'scale-transfer', 'scale-transition',
)


def _ratio(expected, now, prior, *, stale=False, reverse=False):
    a, b = factor(now, stale=stale), factor(prior, stale=stale)
    if a and b:
        return expected * (b / a if reverse else a / b)


def _verdict(old, current):
    if old not in ('true', 'false'):
        return old
    if current not in ('true', 'false'):
        return 'held'
    if old == current:
        return 'retained' if old == 'true' else 'miss'
    return 'gain' if current == 'true' else 'loss'


class ScaleChecks:
    """Run after v9, on precisely its launches and its first response rows."""

    def __init__(self, book, encounters):
        self.book = book
        self.launches = encounters.launches.rows
        self.unavailable = encounters.unavailable
        self.rows = {}
        self.counts = Counter()
        self.section = self.stamp = None
        self.arrivals = {}

    def summary(self):
        return dict(unavailable=self.unavailable, marker=KIND, factor=FACTOR,
                    clock='record_seconds', counts=dict(self.counts),
                    applied_damage=None, applied_healing=None, shield=None, kill_credit=None,
                    effect=None, independent_screens=0)

    def groups(self, seq):
        row = self.rows.get(seq, {})
        result = set()
        if 'opening' in row:
            result.add('scale-open')
        check = row.get('check')
        if check:
            result.add('scale-check')
            if check['change'] in ('gain', 'loss', 'miss'):
                result.add('scale-' + check['change'])
            if check['test'] == 'withheld':
                result.add('scale-held')
            if check['direction'] == 'false':
                result.add('scale-direction')
            if check['transfer_test'] in ('true', 'false'):
                result.add('scale-transfer')
            if check['signal_change'] is True:
                result.add('scale-transition')
        return result

    def _anchor(self, seq, record, status, bindings):
        op, p = record.opcode, record.payload
        info = status.rows.get(seq, {}).get('status')
        if not info or info['role'] == 'unknown':
            self.markers.unsupported = True
        elif op not in ANCHORS:
            self.markers.edit(word(p, 4)[0])
        else:
            key, kind = struct.unpack_from('>IH', p, 10)
            self.markers.conflict(key)
            if kind == KIND:
                actor = bindings.active.get(word(p)[0])
                if actor:
                    self.markers.mark(seq, actor.origin.seq, key, info['timer'], info['reason'])

    def _key(self, n, proposed):
        target = self.book.record(proposed['receiver_spawn']).payload
        return word(target)[0], word(self.book.record(n).payload, 4)[0]

    def _open(self, seq, stamp, p):
        source = self.markers.read(p['source_spawn'])
        target = self.markers.read(p['receiver_spawn'])
        prior = p['prior_input']
        opening = dict(source=source, target=target, prior_input=prior, expected=None,
                       reason=None, controls={}, transfer=None)
        self.rows[seq] = dict(opening=opening)
        self.counts['opened'] += 1
        if prior is None:
            opening['reason'] = 'no_history'
            if p['receiver_player'] is None:
                opening['transfer'] = self.transfers.propose(
                    self._key(seq, p), p['receiver_spawn'], stamp, p['scalar'], factor(source))
            return
        first = p['prior_launch']
        if self._key(first, self.launches[first]['launch']) != self._key(seq, p):
            opening['reason'] = 'different_form'
            return
        previous = self.rows[prior]['check']
        anchor = previous['source']
        expected = p['expected']
        opening['expected'] = _ratio(expected, source, anchor)
        if opening['expected'] is None:
            opening['reason'] = 'marker_hold'
        opening['controls'] = dict(
            reverse=_ratio(expected, source, anchor, reverse=True),
            receiver=_ratio(expected, target, previous['target']),
            stale=_ratio(expected, source, anchor, stale=True),
            both_launch=_ratio(expected, source, self.rows[first]['opening']['source']))

    def _check(self, seq, stamp, result, combat):
        n = result['opening']
        p = self.launches[n]['launch']
        opening = self.rows[n]['opening']
        source = self.markers.read(p['source_spawn'])
        target = self.markers.read(p['receiver_spawn'])
        direction, value = result['receiver_test'], result['operand']
        old = result['scale_test']

        def compare(expected):
            return _numeric(expected, value, direction)

        current = compare(opening['expected'])
        if current == 'unknown' and old in ('true', 'false'):
            current = 'withheld'
        later = None
        if p['prior_input'] is not None and opening['reason'] != 'different_form':
            anchor = self.rows[p['prior_input']]['check']['source']
            later = _ratio(p['expected'], source, anchor)
        a, b = factor(opening['source']), factor(source)
        transfer = opening['transfer'] or {}
        actual = result['actual_spawn']
        step = combat.rows.get(seq, {})
        pool = step.get('step') if actual is not None and step.get('anchor') == actual else None
        prior = self.arrivals.get(actual)
        check = dict(
            opening=n, direction=direction, baseline=old, test=current, change=_verdict(old, current),
            source=source, target=target, signal_change=a != b if a and b else None,
            controls={k: compare(v) for k, v in opening['controls'].items()},
            diagnostic=later, diagnostic_test=compare(later),
            transfer_test=compare(transfer.get('expected')),
            transfer_control=compare(transfer.get('control')),
            same_stamp_previous=prior[0] if prior else None,
            different_sender=prior[1] != p['source_spawn'] if prior and prior[1] is not None else None,
            actual_spawn=actual, step=pool)
        self.rows[seq] = dict(check=check)
        self.counts['checked'] += 1
        for name in ('change', 'test', 'direction', 'transfer_test', 'diagnostic_test'):
            self.counts[name + '.' + check[name]] += 1
        if direction == 'true' and value < 0 and p['receiver_player'] is None:
            self.transfers.add(self._key(n, p), seq, p['receiver_spawn'], stamp, -value / p['scalar'], b)

    def observe(self, seq, section, record, scores, status, combat):
        if self.unavailable:
            return
        t, op = record.timestamp, record.opcode
        if self.section != section:
            self.markers, self.transfers = Markers(), Transfers()
            self.section = section
            self.arrivals.clear()
        if self.stamp != t:
            self.arrivals.clear()
            self.stamp = t
        if ((op in WIDTHS and len(record.payload) not in WIDTHS[op])
                or (op in FORMS and len(record.payload) != FORMS[op][0])):
            # The launch tracker has cut its tag/history path. No numeric
            # donors may survive that cut, even for newly spawned actors.
            self.transfers = Transfers()
            self.markers.unsupported = True
            self.arrivals.clear()
            return
        if op not in STATUS_OPS and op not in (0x040d, 0x041e):
            return
        self.markers.advance(t)
        if op in STATUS_OPS:
            self._anchor(seq, record, status, scores.book)
            return
        row = self.launches.get(seq, {})
        if 'launch' in row:
            self._open(seq, t, row['launch'])
        if 'launch_check' in row:
            self._check(seq, t, row['launch_check'], combat)
        # Index the previous inbound word only after testing the current one.
        if op == 0x041e and len(record.payload) == 22:
            recipient, sender = struct.unpack_from('>II', record.payload)
            actor = scores.book.active.get(recipient)
            peer = scores.book.active.get(sender)
            if actor:
                self.arrivals[actor.origin.seq] = seq, peer.origin.seq if peer else None
