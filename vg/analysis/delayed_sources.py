"""Prefix-only diagnostics for a delayed hero 0430 reference.

A later negative input can leave a pool at zero. Neither a shared recorded
stamp nor a matching word identifies a gameplay cause, attacker or kill.
"""
from collections import Counter
from dataclasses import dataclass
import math
import struct


@dataclass(slots=True)
class _Bucket:
    crossing: int
    first: int
    last: int
    initial: int
    latest: int
    distinct: set
    bound: bool


class DelayedSources:
    """Observe v4's still-pending forecast *before* v4 consumes it."""

    def __init__(self, rows, retain):
        self.rows = rows
        self.retain = retain
        self.counts = Counter()
        self.pending = {}

    def close(self, actors, *, cut):
        # A bucket not paired with a comparison is a negative control.
        # A section change, gap or EOF cannot close an ordinary trial.
        if self.pending:
            for who, bucket in self.pending.items():
                current = actors.get(who)
                valid = (not cut and current and current.forecast
                         and current.forecast.row == bucket.crossing)
                self.counts['bucket.no_check' if valid else 'bucket.censored'] += 1
            self.pending.clear()

    def observe(self, seq, record, actors, life):
        p, stamp = record.payload, record.timestamp
        negative = record.opcode == 0x041e
        if len(p) != (22 if negative else 14):
            return
        who = struct.unpack_from('>I', p)[0]
        subject = actors.get(who)
        if not subject or not subject.player or not subject.forecast:
            return
        f = subject.forecast
        bucket = self.pending.get(who)
        if bucket and bucket.crossing != f.row:
            self.counts['bucket.censored'] += 1
            del self.pending[who]
            bucket = None
        if negative:
            value = struct.unpack_from('>f', p, 8)[0]
            if stamp <= f.time or not math.isfinite(value) or value >= 0:
                return
            word = struct.unpack_from('>I', p, 4)[0]
            anchor = life.before(word, stamp)
            if not bucket:
                self.counts['bucket.opened'] += 1
                bucket = self.pending[who] = _Bucket(f.row, seq, seq, word, word, {word}, bool(anchor))
            else:
                bucket.last, bucket.latest = seq, word
                bucket.distinct.add(word)
                bucket.bound &= bool(anchor)
            if self.retain:
                self.rows.setdefault(seq, {})['input'] = dict(crossing=f.row, first=bucket.first,
                                                          candidate_spawn=anchor.seq if anchor else None)
            return

        # Preserve the exact population from Subject.death, even when a
        # stronger lifetime constraint prohibits the new comparison.
        old = actors.get(f.source)
        if not old or old.spawn != f.spawn:
            return
        if bucket:
            self.counts['bucket.paired'] += 1
            del self.pending[who]
        later = stamp > f.time
        proposal = anchor = None
        if not later:
            reason = 'same_tick'
        elif not bucket:
            reason = 'no_input'
        elif len(bucket.distinct) != 1:
            reason = 'multiple'
        elif (not bucket.bound or not life.before(who, stamp) or not life.before(f.source, stamp)
              or not life.before(bucket.initial, stamp)):
            reason = 'unbound'
        else:
            reason = 'singleton'
            proposal = bucket.initial
            anchor = life.before(proposal, stamp)

        # Selection above must never depend on the answer at +4.
        answer = struct.unpack_from('>I', p, 4)[0]
        equal = f.source == answer
        candidate = proposal == answer if proposal is not None else None
        group = 'later.' if later else 'same.'
        prefix = group + ('right.' if equal else 'wrong.')
        c = self.counts
        c[group + 'checks'] += 1
        c[group + 'equal'] += equal
        c[prefix + reason] += 1
        if later:
            delay = stamp - f.time
            band = 'short' if delay <= .15 else 'middle' if delay <= 1 else 'long'
            c[prefix + 'delay.' + band] += 1
        if candidate is not None:
            c[prefix + reason + '.equal'] += candidate
        if bucket:
            c[prefix + 'inputs'] += 1
            c[prefix + reason + '.member'] += answer in bucket.distinct
            c[prefix + 'member'] += answer in bucket.distinct
            c[prefix + 'first_equal'] += answer == bucket.initial
            c[prefix + 'last_equal'] += answer == bucket.latest
        if self.retain:
            self.rows.setdefault(seq, {})['source'] = dict(
                crossing=f.row, delay=stamp-f.time, status=reason, original_equal=equal,
                first=bucket.first if bucket else None, last=bucket.last if bucket else None,
                distinct=len(bucket.distinct) if bucket else 0,
                candidate_spawn=anchor.seq if anchor else None, candidate_equal=candidate,
                member=answer in bucket.distinct if bucket else None,
                first_equal=answer == bucket.initial if bucket else None,
                last_equal=answer == bucket.latest if bucket else None)
