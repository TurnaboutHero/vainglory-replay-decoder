"""Optional 042b observations. No camera, visibility or action attribution.

Only relative row addresses and comparisons leave this reader. The subsequent
header is an audit target, never an input to the preceding section's fold.
"""
from bisect import bisect_right
from collections import Counter

from vg.analysis.score_signals import word


def _test(data, i):
    return data[i] & ~(data[i + 8] | data[i + 16]) == 0


class _Block:
    def __init__(self, seq, op, p):
        hero = op == 0x03f3
        self.seq = seq
        self.side = p[15 if hero else 121]
        self.signature = op, bytes(p[:8]), self.side, p[745 if hero else 116]
        self.offset = 713 if hero else 88
        self.initial = bytes(p[self.offset:self.offset + 24])
        self.values = bytearray(self.initial)
        self.sources = [seq] * 8

    def apply(self, seq, p):
        i = p[4]
        before = _test(self.values, i)
        changed = self.values[i::8] != p[5:8]
        self.values[i::8] = p[5:8]
        source, self.sources[i] = self.sources[i], seq
        return source, changed, before, _test(self.values, i)


def _check(previous, headers, counts, trace):
    for key, block in previous.items():
        other = headers.get(key)
        if key not in headers:
            status = 'missing_header'
        elif other is None or block.signature != other.signature:
            status = 'conflict'
        else:
            # Compare all 24 bytes, including the untouched slots.
            status = 'compared'
            old = block.initial == other.initial
            new = block.values == other.initial
            counts['initial_equal'] += old
            counts['fold_equal'] += new
            counts['gained'] += new and not old
            counts['lost'] += old and not new
            counts['written_slots'] += sum(row != block.seq for row in block.sources)
            if block.seq == trace.get('registration'):
                trace.update(header=other.seq, initial_equal=old, fold_equal=new,
                             last_sources=block.sources.copy(),
                             differing_indices=[i for i in range(8)
                                                if block.values[i::8] != other.initial[i::8]])
        counts[status] += 1
        if block.seq == trace.get('registration'):
            trace['status'] = status


def indexed_report(cursor, selected):
    """Reuse the cursor's validated registration and pair decisions in JSON."""
    book = cursor.book
    base = dict(schema='decoder_v2.indexed_state.v1', scope='wire_only',
                visibility=None, engine_tick=None, hit=None)
    if cursor.reference_hold:
        return dict(base, status='withheld', reason=cursor.reference_hold)
    if any(op == 0x042b and size != 14 for op, size in book.forms):
        return dict(base, status='withheld', reason='042b_width')
    tracked = {0x03f2, 0x03f3, 0x040b, 0x042b, 0x0415, 0x041e}
    if cursor.compact:
        tracked.add(0x048c)
    codes = {i for i, (op, _) in enumerate(book.forms) if op in tracked}
    counts, window = Counter(), Counter()
    point = selected.get('record')
    ranges = sorted((lo, hi) for w in selected.get('windows', ()) for _, _, lo, hi in w['runs'])
    starts = [lo for lo, _ in ranges]
    trace = {}
    if 'registration' in selected:
        trace = dict(registration=selected['registration'], updates=[])
    detail = None
    previous = {}
    for part in book.sections.values():
        active, origins, closed, headers = {}, {}, {}, {}
        start = book.record(part.start).timestamp
        for seq in range(part.start, part.stop):
            if book.codes[seq] not in codes:
                continue
            row = book.record(seq)
            op, p = row.opcode, row.payload
            if op in (0x03f2, 0x03f3, 0x040b):
                kind = cursor.refs[seq][0]
                key, = word(p, 0 if op == 0x040b else 8)
                if kind == 'register':
                    block = active[key] = origins[seq] = _Block(seq, op, p)
                    counts['registered'] += 1
                    if row.timestamp == start and len(p) in (122, 746):
                        headers[key] = block
                else:
                    if kind == 'reused' and row.timestamp == start:
                        headers[key] = None
                    closed[key] = 'after_remove' if op == 0x040b else kind
                    block = active.pop(key, None)
                    if block:
                        del origins[block.seq]
                        counts[kind] += 1
                        if block.seq == trace.get('registration'):
                            trace.update(status=kind, stop=seq)
                if seq == point:
                    detail = dict(kind=kind, record=seq, registration=block.seq if block else None)
                    if kind == 'register':
                        detail.update(offset=block.offset, initial_tests=[_test(block.initial, i) for i in range(8)])
                continue

            which = bisect_right(starts, seq) - 1
            here = which >= 0 and seq < ranges[which][1]
            if op == 0x042b:
                if p[4] >= 8:
                    return dict(base, status='withheld', reason='042b_index')
                key, = word(p)
                block = active.get(key)
                status = 'written' if block else closed.get(key, 'missing')
                counts['042b'] += 1
                counts['042b.' + status] += 1
                if here:
                    window['042b'] += 1
                    window['042b.' + status] += 1
                if not block:
                    if seq == point:
                        detail = dict(kind='042b', record=seq, reason=status, registration=None)
                    continue
                source, changed, before, after = block.apply(seq, p)
                counts['test_changes'] += before != after
                counts['equal_writes'] += not changed
                if here:
                    window['test_changes'] += before != after
                if block.seq == trace.get('registration'):
                    trace['updates'].append(seq)
                if seq == point:
                    detail = dict(kind='042b', record=seq, registration=block.seq, index=p[4],
                                  previous_source=source, changed=changed, before=before, after=after)
            else:
                # 048c uses only the prefix link, never its later 0415 check.
                _, first, second = (cursor.short if op == 0x048c else cursor.refs)[seq]
                a, b = origins.get(first), origins.get(second)
                label = f'{op:04x}'
                if not a or not b or {a.side, b.side} != {1, 2}:
                    if seq == point:
                        detail = dict(kind=label, record=seq, reason='no_opposing_pair')
                    continue
                # 041e carries the comparable operands in the opposite order.
                # Preserve first/second in wire order. Do not read its amount.
                if op == 0x041e:
                    a, b = b, a
                result = _test(b.values, a.side)
                counts[label + '.opposing'] += 1
                counts[label + '.test_true'] += result
                if here:
                    window[label + '.opposing'] += 1
                    window[label + '.test_true'] += result
                if seq == point:
                    detail = dict(kind=label, record=seq, first=first, second=second, index=a.side,
                                  tested_registration=b.seq,
                                  source=b.sources[a.side], initial=_test(b.initial, a.side), result=result)
        _check(previous, headers, counts, trace)
        previous = active
    counts['open_end'] = len(previous)
    if trace:
        trace.setdefault('status', 'open_end')
    return dict(base, status='observed', retrospective=counts, point=detail,
                window=window if 'windows' in selected else None, trace=trace or None)
