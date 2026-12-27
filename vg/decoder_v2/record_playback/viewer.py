"""Offline 2D viewer. Only consume existing timeline and playback contracts."""

import argparse
from pathlib import Path
from string import Template
import sys

from ..inspect_records import _destination
from ..match_timeline import decode_timeline
from ..record_inspection import Inspection
from ..timeline_view import _data, _digest
from . import Playback
from .report import payload


FIELDS = ('kills', 'deaths', 'assists', 'minion_kills', 'gold_balance', 'net_worth', 'items')
ASSETS = Path(__file__).parent


class ContractMismatch(ValueError):
    """The two reports cannot safely be joined by recording-local addresses."""


def _journal(cursor, timeline):
    # #33 reports changes. #69 also reports unchanged assignments, late
    # associations, gaps and checkpoint holds. Only #69 supplies cell values.
    groups = cursor.axis.groups
    if (timeline['schema_version'] != 'decoder_v2.match_timeline.v1'
            or timeline['players'] != cursor.view.state.profiles
            or timeline['clock']['ticks'] != [list(g[1:]) for g in groups]):
        raise ContractMismatch('inconsistent axes or roster')
    journal = []
    compared = held = 0
    for change in timeline['changes']:
        tick = change['tick']
        if type(tick) is not int or not 0 <= tick < len(groups):
            raise ContractMismatch('invalid tick')
        start, section, *_ = groups[tick]
        seq = cursor.book.locate(section, change['record_offset'])
        if not start <= seq < cursor.book.tick_bounds(tick)[1] or (journal and seq < journal[-1][0]):
            raise ContractMismatch('inconsistent order')
        touched = []
        if change['kind'] != 'end_request':
            for field, value in change['values'].items():
                key = change['player'] + '.' + field
                edit = cursor.edits.get(seq, {}).get(key)
                if edit is None or edit[1] is None:
                    # Never fill a playback gap or publish a rejected value.
                    held += 1
                elif field not in FIELDS or edit[1] != value:
                    raise ContractMismatch('conflicting field')
                else:
                    compared += 1
                    touched.append(key)
        journal.append([seq, change['kind'], touched])
    return dict(schema=timeline['schema_version'], status=timeline['support_status'],
                changes=journal, compared=compared, held=held)


def _display(value):
    # Avoid rounding an explicit integer in the browser's JSON parser.
    if type(value) is int and abs(value) > 2**53 - 1:
        return str(value)
    if isinstance(value, list):
        return [dict(item, quantity=_display(item['quantity'])) for item in value]
    return value


def model(cursor, focus, *, synthetic=False, verify=False):
    """Keep the unaltered #69 seek model, excluding unrelated hypotheses."""
    cursor.locate(record=focus)
    view = cursor.view
    journal = None
    if not cursor.blockers:
        journal = _journal(cursor, decode_timeline(view.path))
    view.recheck()
    pack = payload(cursor, dict(record=focus), cursor.verify() if verify else None)
    summary = pack['summary']
    summary['players'] = view.state.profiles
    rows = {}
    for seq, edits in cursor.edits.items():
        for key, (source, value, op, relation) in edits.items():
            if key.partition('.')[2] in FIELDS:
                rows.setdefault(seq, {})[key] = [source, _display(value), op, relation]
    return dict(schema='decoder_v2.replay_viewer.v1', summary=summary,
                synthetic=synthetic, timeline=journal, position_verified=False,
                rows=rows, refs={}, **{k: pack[k] for k in (
                    'focus', 'verification', 'parts', 'groups', 'guards', 'codes', 'notes', 'breaks')})


def render(data):
    """Use the existing JS model through its CommonJS export, without auto-starting its UI."""
    def asset(name):
        return (ASSETS / name).read_text(encoding='utf-8')

    style = asset('viewer.css')
    script = ("'use strict';\nconst {readIndex}=(()=>{const module={exports:{}};\n"
              + asset('player.js') + '\nreturn module.exports;})();\n' + asset('viewer.js'))
    return Template(asset('viewer.html')).substitute(
        data=_data(data), style=style, script=script,
        style_hash=_digest(style), script_hash=_digest(script))


def main(argv=None):
    parser = argparse.ArgumentParser(allow_abbrev=False,
                                     description='Export a private offline 2D replay viewer from numbered VGR sections.')
    parser.add_argument('start', type=Path, help='local match.0.vgr with its numbered siblings')
    parser.add_argument('-o', '--output', type=Path, required=True, help='new HTML file')
    address = parser.add_mutually_exclusive_group()
    address.add_argument('--record', type=int, help='initial zero-based record')
    address.add_argument('--tick', type=int, help='initial section-local timestamp group in global order')
    parser.add_argument('--tie', type=int, help='zero-based position inside --tick')
    parser.add_argument('--verify', action='store_true', help='verify checkpoint seeks, independent of screen evidence')
    parser.add_argument('--synthetic', action='store_true', help='label a synthetic example explicitly')
    a = parser.parse_args(argv)
    if a.tie is not None and a.tick is None:
        parser.error('--tie requires --tick')
    if a.output.suffix.lower() not in ('.html', '.htm'):
        parser.error('choose a new HTML file')
    try:
        view = Inspection(a.start, evidence=True)
        cursor = Playback(view)
        focus = (cursor.locate(tick=a.tick, tie=a.tie or 0) if a.tick is not None
                 else cursor.locate(record=a.record or 0))
        page = render(model(cursor, focus, synthetic=a.synthetic, verify=a.verify))
        with _destination(view, a.output, False) as stream:
            stream.write(page.encode('utf-8'))
    except ContractMismatch:
        print('Viewer withheld: timeline and record playback disagree.', file=sys.stderr)
        return 2
    except (OSError, ValueError, KeyError, IndexError, OverflowError) as exc:
        print('Viewer unavailable:', type(exc).__name__,
              'Check the input sections, exact address and unused output path.', file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
