"""Read a single VGR family into a local inspector or streaming record export."""

import argparse
from contextlib import contextmanager
import gzip
from itertools import islice
import json
import os
from pathlib import Path
import sys
import tempfile

from vg.analysis.boundary_evidence import BOUNDARY_GROUPS
from vg.analysis.scale_evidence import SCALE_GROUPS
from vg.core.packed_sections import PackedError
from vg.core.replay_input import ReplayInputError
from vg.core.replay_output import ReplayOutputError, validate_report_outputs
from .encounter_index import ENCOUNTER_GROUPS
from .hud_clock import CONTEXTS, HudClock, validate_second
from .record_inspection import (COMBAT_GROUPS, EVENT_GROUPS, Inspection, PROGRESSION_GROUPS,
                                SCORE_GROUPS, STATUS_GROUPS, TRANSITION_GROUPS)


def _integer(value):
    number = int(value, 16 if value.lower().startswith('0x') else 10)
    if number < 0:
        raise argparse.ArgumentTypeError('expected a nonnegative index')
    return number


def _parser():
    p = argparse.ArgumentParser(description='Offline VGR record inspector. All indices start at zero.',
                                allow_abbrev=False)
    p.add_argument('start', type=Path, help='explicit match.0.vgr')
    p.add_argument('--format', choices=('summary', 'json', 'jsonl', 'html'),
                   help='summary by default, JSON for selectors, JSONL for streaming')
    p.add_argument('-o', '--output', type=Path, help='new file, optional .jsonl.gz compression')
    p.add_argument('--field-evidence', action='store_true', help='include conditional research projections')
    p.add_argument('--progression-evidence', action='store_true',
                   help='include field evidence plus XP timing and skill checkpoint comparisons')
    p.add_argument('--combat-evidence', action='store_true',
                   help='add conditional pool, source word and ability checks to progression evidence')
    p.add_argument('--status-evidence', action='store_true',
                   help='add status lifetimes, adjacent header tests and delayed source diagnostics')
    p.add_argument('--transition-evidence', action='store_true',
                   help='include status evidence and paired key, timing and auxiliary operand tests')
    p.add_argument('--score-evidence', action='store_true',
                   help='compare ordered death, resource and score operands without assigning kills')
    p.add_argument('--event-evidence', action='store_true',
                   help='compare ordered senders, vectors and paired resource observations')
    p.add_argument('--encounter-evidence', action='store_true',
                   help='inspect same-time inputs, counter boundaries and prospective operand checks')
    p.add_argument('--scale-evidence', action='store_true',
                   help='test signed operand magnitudes against earlier status words and observed ratios')
    p.add_argument('--boundary-evidence', action='store_true',
                   help='compare prior roster columns, fixed checkpoints and pool scenarios with scale evidence')
    p.add_argument('--packed', action='store_true',
                   help='inspect a single multi-section file with corroborated repeated headers')
    p.add_argument('--hud-second', type=_integer, action='append',
                   help='conditional projected HUD interval, repeat up to 128 times (JSON only)')
    p.add_argument('--capture-context', choices=CONTEXTS,
                   help='reported playback route, never a clock correction')
    p.add_argument('--playhead-second', type=_integer,
                   help='separate observed playhead label for one HUD probe')
    p.add_argument('--hud-stdin', action='store_true',
                   help='compare one HUD probe to local alias fields from a small JSON object on stdin')
    single = p.add_mutually_exclusive_group()
    single.add_argument('--file-offset', type=_integer, help='exact file boundary with --packed')
    single.add_argument('--record', type=_integer, help='global record index')
    single.add_argument('--offset', type=_integer, help='exact byte boundary within --section')
    single.add_argument('--tick', type=_integer, help='all records in one section-local timestamp group')
    single.add_argument('--record-time', type=float, help='last included record, in recorded seconds')
    single.add_argument('--projected-time', type=float, help='last included record, in projected game seconds')
    p.add_argument('--section', type=_integer)
    p.add_argument('--from-record', type=_integer)
    p.add_argument('--stop-before', type=_integer)
    p.add_argument('--opcode', type=_integer, action='append', help='repeatable, e.g. 0x0434')
    p.add_argument('--payload-length', type=_integer)
    p.add_argument('--kind', help='wire layout name from summary')
    p.add_argument('--group', choices=('opaque', 'typed', 'residual', 'state', 'xp', 'unchanged', 'review', 'turret', 'linked', 'drift',
                                      *PROGRESSION_GROUPS, *COMBAT_GROUPS, *STATUS_GROUPS, *TRANSITION_GROUPS, *SCORE_GROUPS, *EVENT_GROUPS,
                                      *ENCOUNTER_GROUPS, *SCALE_GROUPS, *BOUNDARY_GROUPS))
    p.add_argument('--ref', help='exact local alias such as P1, A4, I2')
    p.add_argument('--family', help='exact atlas reference_family, including unparsed layouts')
    p.add_argument('--index', type=_integer, help='wire index for attribute, resource or state bits')
    p.add_argument('--state-field', choices=('kills', 'deaths', 'assists', 'minion_kills',
                                              'net_worth', 'gold_balance', 'items'))
    p.add_argument('--limit', type=_integer, help='JSON defaults to 100, maximum 1000. JSONL defaults to all.')
    p.add_argument('--snapshot', action='store_true', help='include state before and after each selected row')
    p.add_argument('--raw', action='store_true',
                   help='private local output only. Includes original bytes and scope. Never share.')
    return p


def _selection(x, args):
    exact = args.record
    if args.file_offset is not None:
        exact = x.locate_file(args.file_offset)
    if args.offset is not None:
        if args.section is None:
            raise ValueError('offset needs section')
        exact = x.book.locate(args.section, args.offset)
    if args.record_time is not None or args.projected_time is not None:
        exact = x.book.as_of(args.projected_time if args.projected_time is not None else args.record_time,
                             projected=args.projected_time is not None)
    if exact is not None and (args.from_record is not None or args.stop_before is not None):
        raise ValueError('single position conflicts with range')
    options = dict(start=args.from_record or 0, stop=args.stop_before, section=args.section, tick=args.tick,
                   opcodes=args.opcode or (), payload_length=args.payload_length, group=args.group,
                   kind=args.kind, reference=args.ref, family=args.family,
                   index=args.index, state_field=args.state_field)
    if exact is not None:
        options.update(start=exact, stop=exact + 1)
    return x.select(**options), exact is not None


def _dump(obj):
    return json.dumps(obj, allow_nan=False, separators=(',', ':')) + '\n'


def _hud_options(p, a, selectors):
    if not a.hud_second:
        if a.hud_stdin or a.playhead_second is not None or a.capture_context:
            p.error('capture options require --hud-second')
        return
    a.format = a.format or 'json'
    evidence = any(value for name, value in vars(a).items() if name.endswith('_evidence'))
    if selectors or a.raw or evidence or a.format != 'json':
        p.error('--hud-second requires standalone JSON without raw, evidence or record filters')
    if len(a.hud_second) > 128 or len(set(a.hud_second)) != len(a.hud_second):
        p.error('request at most 128 distinct HUD seconds')
    if len(a.hud_second) != 1 and (a.hud_stdin or a.playhead_second is not None):
        p.error('playhead and stdin comparisons require exactly one HUD second')
    try:
        for second in a.hud_second:
            validate_second(second)
        if a.playhead_second is not None:
            validate_second(a.playhead_second)
    except ValueError:
        p.error('capture clocks must fit a nonnegative 31-bit integer')


def _observations():
    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError('repeated HUD key')
        return result

    if sys.stdin is None or sys.stdin.isatty():
        raise ValueError('redirect a local JSON file into stdin')
    text = sys.stdin.read(8193)
    if len(text) > 8192:
        raise ValueError('excess HUD input')
    try:
        return json.loads(text, object_pairs_hook=unique)
    except RecursionError:
        raise ValueError('incorrect HUD shape') from None


def _hud_report(x, a):
    clock = HudClock(x)
    options = dict(context=a.capture_context or 'unknown', playhead_second=a.playhead_second)
    if a.hud_stdin:
        from .hud_support import compare_hud
        windows = [compare_hud(clock, a.hud_second[0], a.readings, **options)]
    else:
        windows = [clock.window(s, **options) for s in a.hud_second]
    return dict(schema_version='decoder_v2.hud_clock.v1', teams=clock.teams,
                clock=dict(status=x.book.clock.status, reversals=x.book.reversals if x.book.mapped else None,
                           gaps=len(x.book.gaps), basis='section_projection_half_open_seconds'),
                synchronization='unverified', windows=windows)


def _chunks(x, a):
    if a.hud_second:
        yield _dump(_hud_report(x, a))
        return
    if a.format == 'html':
        from .record_view import render
        yield render(x, raw=a.raw)
        return
    if a.format == 'summary':
        yield _dump(x.summary())
        return
    seqs, single = _selection(x, a)

    def row(n):
        return x.row(n, raw=a.raw, snapshot=a.snapshot or single)

    if a.format == 'json':
        limit = a.limit if a.limit is not None else 100
        records = list(islice(seqs, limit + 1))
        yield _dump(dict(schema_version=x.schema, clock=x.book.clock.status,
                         requested_record_time=a.record_time, requested_projected_time=a.projected_time,
                         rows=[row(n) for n in records[:limit]],
                         next_record=records[limit] if len(records) > limit else None))
        return
    yield _dump(dict(type='summary', **x.summary(raw=a.raw)))
    for n in islice(seqs, a.limit):
        yield _dump(row(n))
    # Tails are separate from the framed sequence. Never put unselected
    # input bytes into a filtered export.
    if not a.filtered and a.limit is None:
        for issue in x.book.issues:
            extra = {'tail_hex': x.book.tail(issue['section']).hex()} if a.raw else {}
            yield _dump(dict(type='unframed', **issue, **extra))


@contextmanager
def _destination(x, output, compressed):
    """Stage a stream privately. Hard-link publication is atomic, no clobber."""
    validate_report_outputs(x.inputs, [output])
    if output.exists() or output.suffix.lower() == '.vgr':
        raise ValueError('new non-VGR file required')
    staged = None
    try:
        with tempfile.NamedTemporaryFile(dir=output.parent, delete=False) as file:
            staged = Path(file.name)
            if compressed:
                with gzip.GzipFile(filename='', fileobj=file, mode='wb', mtime=0, compresslevel=3) as stream:
                    yield stream
            else:
                yield file
            file.flush()
            os.fsync(file.fileno())
        x.recheck()
        validate_report_outputs(x.inputs, [output])
        os.link(staged, output)
    finally:
        if staged is not None:
            staged.unlink(missing_ok=True)


def main(argv=None):
    p = _parser()
    a = p.parse_args(argv)
    a.filtered = any(getattr(a, name) is not None for name in (
        'record', 'file_offset', 'tick', 'section', 'offset', 'record_time', 'projected_time', 'from_record',
        'stop_before', 'opcode', 'payload_length', 'kind', 'group', 'ref', 'family', 'index', 'state_field'))
    selectors = a.filtered or a.limit is not None or a.snapshot
    _hud_options(p, a, selectors)
    a.format = a.format or ('json' if selectors else 'summary')
    if selectors and a.format in ('summary', 'html'):
        p.error('filters apply to json or jsonl only')
    if a.raw and (not a.output or a.format == 'summary'):
        p.error('--raw needs a private file destination and json, jsonl or html')
    if a.format == 'html' and not a.output:
        p.error('HTML needs -o FILE')
    if a.limit == 0 or (a.format == 'json' and a.limit and a.limit > 1000):
        p.error('use a positive limit, at most 1000 for JSON')
    if a.group in BOUNDARY_GROUPS and not a.boundary_evidence:
        p.error('filter requires --boundary-evidence')
    a.scale_evidence |= a.boundary_evidence
    if a.group in SCALE_GROUPS and not a.scale_evidence:
        p.error('filter requires --scale-evidence')
    a.encounter_evidence |= a.scale_evidence
    if a.group in ENCOUNTER_GROUPS and not a.encounter_evidence:
        p.error('filter requires --encounter-evidence')
    a.event_evidence |= a.encounter_evidence
    if a.group in EVENT_GROUPS and not a.event_evidence:
        p.error('filter requires --event-evidence')
    a.score_evidence |= a.event_evidence
    if a.group in SCORE_GROUPS and not a.score_evidence:
        p.error('filter requires --score-evidence')
    a.transition_evidence |= a.score_evidence
    if a.group in TRANSITION_GROUPS and not a.transition_evidence:
        p.error('filter requires --transition-evidence')
    a.status_evidence |= a.transition_evidence
    if a.group in STATUS_GROUPS and not a.status_evidence:
        p.error('filter requires --status-evidence')
    a.combat_evidence |= a.status_evidence
    if a.group in COMBAT_GROUPS and not a.combat_evidence:
        p.error('filter requires --combat-evidence')
    a.progression_evidence |= a.combat_evidence
    if a.group in PROGRESSION_GROUPS and not a.progression_evidence:
        p.error('filter requires --progression-evidence')
    if a.group in ('turret', 'linked', 'drift') and not (a.field_evidence or a.progression_evidence):
        p.error('filter requires --field-evidence')
    if a.file_offset is not None and (not a.packed or a.section is not None):
        p.error('use --file-offset with --packed and without --section')
    if a.index is not None and a.index > 255:
        p.error('index is unsigned 8-bit')
    if any(n > 0xffff for n in a.opcode or ()):
        p.error('opcode is unsigned 16-bit')
    compress = a.output and a.output.suffix.lower() == '.gz'
    if compress and a.format != 'jsonl':
        p.error('use .gz with --format jsonl')
    if a.format == 'jsonl' and not a.output:
        p.error('streaming export needs -o FILE')
    try:
        if a.hud_stdin:
            a.readings = _observations()
        x = Inspection(a.start, packed=a.packed, evidence=a.field_evidence,
                       progression=a.progression_evidence, combat=a.combat_evidence, status=a.status_evidence,
                       transitions=a.transition_evidence, scores=a.score_evidence, events=a.event_evidence,
                       encounters=a.encounter_evidence, scales=a.scale_evidence, boundaries=a.boundary_evidence)
        if a.output:
            with _destination(x, a.output, compress) as file:
                for chunk in _chunks(x, a):
                    file.write(chunk.encode('utf-8'))
        else:
            result = next(_chunks(x, a))
            x.recheck()
            sys.stdout.write(result)
        return 0
    except PackedError as exc:
        print('packed inspection declined:', exc, 'omit --packed for structural review', file=sys.stderr)
    except (ReplayInputError, ReplayOutputError) as exc:
        print('inspection failed:', exc.code, file=sys.stderr)
    except (OSError, KeyError, IndexError, ValueError, OverflowError) as exc:
        # Do not print input paths or exception text from a third-party file.
        print('inspection failed:', type(exc).__name__, 'check the selection, clock and output', file=sys.stderr)
    return 2


if __name__ == '__main__':
    raise SystemExit(main())
