"""Close comparisons at the first strictly later record, never at EOF."""
from collections import Counter

from .status_spans import Section
from .status_projections import TOLERANCE, projections


def _continuity(old, now, span, repeat):
    if span.problem:
        return span.problem
    if repeat and (repeat.width != 34 or span.signature != repeat.signature):
        return 'header_conflict'
    if repeat and (repeat.problem or repeat.op):
        return 'contested_header'
    if not span.live(old.life):
        return 'lifetime'
    for word in span.signature[:2]:
        if word in (0, 0xffffffff):
            continue
        birth = now.life.get(word)
        if (not birth or not birth.repeatable or birth.stamp != now.stamp
                or birth.identity != old.life.get(word).identity):
            return 'identity'
    return None


class Windows:
    def __init__(self, rows, retain, transitions=None):
        self.transitions = transitions
        self.previous_stamp = None
        self.rows, self.retain = rows, retain
        self.counts = Counter()
        self.current = self.pending = None

    def boundary(self, seq, section, stamp, life, previous_stamp, gap):
        current = self.current
        changed = not current or current.number != section
        if self.pending:
            if gap or changed:
                self._discard('interrupted')
            elif stamp > current.stamp:
                if not current.has_header or current.unsupported:
                    self._discard('no_header')
                else:
                    self._compare(seq, self.pending, current)
                    self.pending = None
        if changed or gap:
            if current:
                if gap or section != current.number + 1 or current.unsupported or stamp <= previous_stamp:
                    self.counts['boundary.cut'] += len(current.keys)
                else:
                    self.pending = current
                    self.previous_stamp = previous_stamp
            self.current = Section(section, stamp, life, self.counts, self.retain)

    def _discard(self, why):
        self.counts['boundary.' + why] += len(self.pending.keys)
        self.pending = None

    def observe(self, seq, record):
        row = self.current.observe(seq, record)
        if self.transitions:
            self.transitions.observe(self.current, seq, record)
        if self.retain:
            self.rows.setdefault(seq, {})['status'] = row

    def summary(self):
        return dict(tolerance=TOLERANCE, counts=dict(self.counts),
                    pending_header=len(self.pending.keys) if self.pending else 0,
                    open_section=len(self.current.keys) if self.current else 0)

    def _compare(self, seq, old, now):
        results = []
        renewals, blocked = [], {}
        c = self.counts
        witnessed = any(s.width == 34 and not s.problem and not s.op and s.live(now.life)
                        for s in now.keys.values())
        for key, span in old.keys.items():
            repeat = now.keys.get(key)
            group = span.group
            match = bool(repeat and repeat.width == 34 and span.signature == repeat.signature)
            c['raw.' + group + '.checks'] += 1
            c['raw.' + group + '.present'] += match
            if span.problem == 'same_tick':
                c['tied.' + group + '.checks'] += 1
                c['tied.' + group + '.present'] += match
            reason = _continuity(old, now, span, repeat)
            if not reason and not witnessed:
                reason = 'no_clean_header'
            if key in now.early:
                reason = 'header_update'
            if reason:
                c['withheld.' + reason] += 1
            else:
                c['strict.' + group + '.checks'] += 1
                c['strict.' + group + '.present'] += match
            result = None
            if self.retain:
                result = dict(opening=span.seq, previous=span.last, group=group, reason=reason,
                              repeat=repeat.seq if match else None)
                results.append(result)
            if not reason:
                rule = projections(old, span, now.stamp, repeat, result)
                if self.transitions:
                    if repeat:
                        self.transitions.repeated(old, now, span, repeat)
                    if rule == 'renewal':
                        renewals.append((span, repeat))
            elif self.transitions and (repeat or key in now.early):
                blocked[span.owner, span.kind] = reason
        if renewals:
            self.transitions.close(seq, old, now, self.previous_stamp, renewals, blocked)
        if results:
            self.rows.setdefault(seq, {})['window'] = results
