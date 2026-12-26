"""Corroborate timing in record order without fitting a HUD or selecting a tick."""
from bisect import bisect_left, bisect_right
from collections import Counter

from vg.analysis.elapsed_inputs import pairs, read_inputs, timer_forms
from vg.core.recorded_mode import nominal_layout, recorded_game_mode
from .timeline_checks import MAX_GAP_SECONDS


SCHEMA = 'decoder_v2.elapsed_witness.v1'
_LIMITS = (('10ms', .010), ('50ms', .050))


class _Peers:
    """Complete extrema by owner, so one busy owner cannot qualify by itself."""

    def __init__(self, rows):
        values = {}
        self.keys = Counter()
        for row in rows:
            if not row.direct:
                self.keys[row.owner] += 1
                values.setdefault(row.owner, []).append(row.elapsed)
        # At most one owner (the direct operand's) is excluded per query.
        self.low = sorted((min(v), k) for k, v in values.items())[:2]
        self.high = sorted(((max(v), k) for k, v in values.items()), reverse=True)[:2]
        self.total = self.keys.total()

    def witness(self, row, elapsed, stamps):
        count = len(self.keys) - int(row.owner in self.keys)
        result = dict(other_owners=count, keys=self.total - self.keys[row.owner])
        if count < 2:
            return dict(result, withheld='thin')
        low = next(v for v, k in self.low if k != row.owner)
        high = next(v for v, k in self.high if k != row.owner)
        if high - low > .010:
            return dict(result, withheld='spread')
        # Only operands determine the witness. R is unmasked for comparison.
        lo, hi = low - row.elapsed, high - row.elapsed
        result['seconds'] = [lo, hi]
        for name, eps in _LIMITS:
            left = bisect_left(stamps, lo, key=lambda t: t + eps)
            end = bisect_right(stamps, hi, key=lambda t: t - eps)
            outside = hi < elapsed - eps or lo > elapsed + eps
            inside = lo >= elapsed - eps and hi <= elapsed + eps
            status = ('multiple' if end - left > 1 else 'mismatch' if outside
                      else 'unique' if inside else 'partial')
            result[name] = dict(candidates=end - left, status=status,
                                relation='outside' if outside else 'inside' if inside else 'partial')
        return result


def _blockers(book):
    if not book.mapped or book.missing or book.issues:
        return [name for name, bad in (('unmapped', not book.mapped), ('missing_sections', book.missing),
                                       ('framing', book.issues)) if bad]
    # Check each anchor's mode. Unknown mixed with a known mode is not enough.
    forms = {n for n, (op, _) in enumerate(book.forms) if op == 0x046f}
    modes = {recorded_game_mode((book.record(i),)) for i, code in enumerate(book.codes) if code in forms}
    if len(modes) != 1 or not nominal_layout(next(iter(modes)))[0]:
        return ['mode']
    return []


def _interval(book, old, new):
    start, g = old.anchor
    stop, following = new.anchor
    a = book.position(old.start)
    b = book.position(new.start)
    if a.record_time != start or b.record_time != stop:
        return 'misplaced'
    if g <= 0:
        return 'startup'
    if following <= g:
        return 'anchor_order'
    if not 9 <= stop - start <= 11:
        return 'spacing'
    if book.position(old.stop - 1).record_time >= stop:
        return 'shared'
    if bisect_right(book.gaps, new.start) > bisect_right(book.gaps, old.start):
        return 'gap'
    if max(start, stop, g, following) >= 2**14:
        return 'resolution'
    return a.tick, b.tick


def _observe(book, rows, ticks, old, new, counts, details):
    first, end = ticks
    start, g = old.anchor
    stop, following = new.anchor
    stamps = [book.record(book.tick_bounds(t)[0]).timestamp - start for t in range(first, end + 1)]
    peers = _Peers(rows)
    for row in rows:
        pos = book.position(row.source)
        elapsed = stamps[pos.tick - first]
        r = stop - pos.record_time
        p = (following - g) - elapsed
        kind = 'direct' if row.direct else 'header'
        counts[kind] += 1
        for name, eps in _LIMITS:
            counts[f'{kind}.record.{name}'] += abs(row.elapsed - r) <= eps
            counts[f'{kind}.projected.{name}'] += abs(row.elapsed - p) <= eps
        interior = None
        if row.direct:
            interior = peers.witness(row, elapsed, stamps)
            if 'withheld' in interior:
                counts['interior.withheld.' + interior['withheld']] += 1
            else:
                counts['interior'] += 1
                for name, _ in _LIMITS:
                    counts['interior.' + name + '.' + interior[name]['status']] += 1
        if details is not None:
            details.append(dict(kind=kind, tick=pos.tick, tie=pos.tie, source=row.source,
                                repeat=row.repeat, byte16_changed=row.byte16_changed,
                                operand_elapsed=row.elapsed, record_elapsed=r, projected_elapsed=p,
                                interior=interior))


def elapsed_report(book, *, section=None):
    """An optional, retrospective check over an existing Ledger, in seconds.

    With section=n also return locators for n → n+1, not the whole recording.
    No actor/key words, private bytes, player state, clock adjustments or
    client claims. No later header means no check for that final section.
    """
    if section is not None and (type(section) is not int or section not in book.sections):
        raise ValueError('expected an existing zero-based section')
    blockers = _blockers(book)
    counts, held, skipped = Counter(), Counter(), Counter()
    report = dict(schema_version=SCHEMA, unit='seconds', can_score_capture=False,
                  status='withheld', reasons=blockers, counts=counts, held_keys=held,
                  held_sections=skipped, input_sections=len(book.sections))
    if blockers:
        return report
    forms = timer_forms(book)
    for number, old in book.sections.items():
        if section is not None and number != section:
            continue
        new = book.sections.get(number + 1)
        ticks = _interval(book, old, new) if new else 'no_successor'
        if not isinstance(ticks, str):
            src = read_inputs(book, old, forms)
            dst = read_inputs(book, new, forms, header_only=True)
            if src.invalid or dst.invalid:
                ticks = 'width'
        if isinstance(ticks, str):
            skipped[ticks] += 1
            continue
        counts['intervals'] += 1
        rows, omitted = pairs(book, src, dst, ticks[0], ticks[1] - 1)
        held.update(omitted)
        details = None
        if section is not None:
            details = []
            report['detail'] = dict(section=number, next_section=number + 1, rows=details)
        _observe(book, rows, ticks, old, new, counts, details)
    if counts['header'] or counts['direct']:
        report['status'] = 'observed'
    else:
        blockers.append('no_comparison')
    return report


def main(argv=None):
    """Reuse the inspector's file, packed-stream and mutation checks."""
    import argparse
    import json
    import sys

    from .record_inspection import Inspection

    parser = argparse.ArgumentParser(description='Check elapsed timer evidence offline. Never aligns a screen.')
    parser.add_argument('start', help='one local .0.vgr start')
    parser.add_argument('--packed', action='store_true', help='require the supported single-file chain')
    parser.add_argument('--section', type=int, help='inspect one source section and the next header, zero-based')
    args = parser.parse_args(argv)
    try:
        view = Inspection(args.start, packed=args.packed)
        result = elapsed_report(view.book, section=args.section)
        encoded = json.dumps(result, allow_nan=False, sort_keys=True)
        view.recheck()
    except (OSError, ValueError, OverflowError):
        print('Elapsed check failed. Check input, section number and packing.', file=sys.stderr)
        return 2
    print(encoded)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
