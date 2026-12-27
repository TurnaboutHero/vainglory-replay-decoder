"""Run with python -m vg.decoder_v2.record_playback."""
import argparse
import json
from pathlib import Path
import sys

from ..elapsed_witness import elapsed_report
from ..inspect_records import _destination
from ..record_inspection import Inspection
from . import Playback
from .indexed_state import indexed_report
from .report import overview, render, selection


def _parser():
    p = argparse.ArgumentParser(allow_abbrev=False, description='Read a local VGR in stored order.')
    p.add_argument('start', type=Path, help='one match.0.vgr (all matching sections read locally)')
    p.add_argument('--packed', action='store_true', help='explicit, corroborated single-file chain')
    point = p.add_mutually_exclusive_group()
    point.add_argument('--references-to', type=int, help='retrospective row list for one registration row')
    point.add_argument('--file-offset', type=int, help='exact byte address in --packed mode')
    point.add_argument('--record', type=int, help='exact zero-based record')
    point.add_argument('--tick', type=int, help='global ordinal of a section-local timestamp group')
    point.add_argument('--section', type=int)
    point.add_argument('--projected-second', type=int, help='all rows in a projected game second')
    point.add_argument('--record-second', type=int, help='all rows in a raw record second')
    p.add_argument('--tie', type=int, help='zero-based row inside --tick')
    part = p.add_mutually_exclusive_group()
    part.add_argument('--offset', type=int, help='exact byte address within --section')
    part.add_argument('--index', type=int, help='zero-based row inside --section')
    p.add_argument('--span', type=int, help='consecutive whole-second queries (1..120)')
    p.add_argument('--step', choices=('record', 'group', 'section'), help='unit for signed --move')
    p.add_argument('--move', type=int, help='signed steps from an explicit address')
    p.add_argument('--compact-refs', action='store_true', help='conditional short-reference checks, no actor roles')
    p.add_argument('--indexed-state', action='store_true', help='audit 042b updates against adjacent headers in JSON')
    p.add_argument('--progression-evidence', action='store_true', help='use the existing progression field profile')
    p.add_argument('--combat-evidence', action='store_true', help='include the existing conditional resource path')
    p.add_argument('--verify', action='store_true', help='compare every checkpoint seek with linear traversal')
    p.add_argument('--timer-evidence', action='store_true', help='separate retrospective elapsed checks for --section')
    p.add_argument('--html', action='store_true', help='write an offline viewer to a new file')
    p.add_argument('-o', '--output', type=Path, help='private new file, never a recording or existing path')
    return p


def _select(cursor, a):
    for name in ('projected', 'record'):
        second = getattr(a, name + '_second')
        if second is not None:
            windows = [cursor.axis.window(s, name) for s in range(second, second + (a.span or 1))]
            return dict(windows=windows, selected_coverage=selection(cursor, windows))
    if a.references_to is not None:
        return dict(registration=a.references_to, trace=cursor.trace(a.references_to))
    if a.file_offset is not None:
        n = cursor.view.locate_file(a.file_offset)
    elif a.offset is not None:
        n = cursor.book.locate(a.section, a.offset)
    elif any(x is not None for x in (a.record, a.tick, a.section)):
        n = cursor.locate(record=a.record, section=a.section, index=a.index or 0,
                          tick=a.tick, tie=a.tie or 0)
    else:
        return {}
    return dict(record=cursor.move(n, a.step, a.move) if a.step else n)


def main(argv=None):
    p = _parser()
    a = p.parse_args(argv)
    point = any(x is not None for x in (a.record, a.tick, a.section, a.file_offset))
    if a.file_offset is not None and not a.packed:
        p.error('--file-offset requires --packed')
    if (a.offset is not None or a.index is not None) and a.section is None:
        p.error('--offset and --index require --section')
    if a.tie is not None and a.tick is None:
        p.error('--tie requires --tick')
    if a.span is not None and (not 1 <= a.span <= 120 or (a.projected_second is None and a.record_second is None)):
        p.error('use --span 1..120 with a whole-second query')
    if (a.step is None) != (a.move is None) or (a.step and not point):
        p.error('--step and --move belong together with a record, group or section address')
    if a.timer_evidence and (a.section is None or a.html or a.step):
        p.error('--timer-evidence requires a fixed --section in JSON')
    if a.indexed_state and a.html:
        p.error('--indexed-state requires JSON')
    if a.html and not a.output:
        p.error('HTML needs a new file')
    try:
        view = Inspection(a.start, packed=a.packed, evidence=True,
                          progression=a.progression_evidence, combat=a.combat_evidence)
        cursor = Playback(view, compact=a.compact_refs)
        selected = _select(cursor, a)
        result = cursor.verify() if a.verify else None
        if a.html:
            if not len(cursor.book):
                raise ValueError('empty')
            content = render(cursor, selected, result)
        else:
            report = dict(summary=overview(cursor), sections=list(cursor.axis.boundaries()),
                          verification=result, **selected)
            if point:
                report['frame'] = cursor.frame(selected['record'])
            if a.timer_evidence:
                report['elapsed_check'] = elapsed_report(cursor.book, section=a.section)
            if a.indexed_state:
                report['indexed_state'] = indexed_report(cursor, selected)
            content = json.dumps(report, allow_nan=False, sort_keys=True) + '\n'
        if a.output:
            with _destination(view, a.output, False) as stream:
                stream.write(content.encode('utf-8'))
        else:
            view.recheck()
            sys.stdout.write(content)
    except (IndexError, KeyError, OSError, ValueError, OverflowError) as exc:
        print('Playback unavailable:', type(exc).__name__,
              'check the input family, exact address, packing or output.', file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
