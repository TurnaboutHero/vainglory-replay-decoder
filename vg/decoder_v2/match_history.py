"""Search recording-local player labels and open offline history, flow and growth reports."""

import argparse
import json
from pathlib import Path
import sys

from vg.core.replay_input import ReplayInputError
from vg.core.replay_output import ReplayOutputError, ReportInputs, write_report_output

from .comparison_inputs import _unique
from .history_data import collect_history
from .history_export import HistoryExport, render_index


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('sources', nargs='*', type=Path, help='replay directories or .0.vgr files')
    parser.add_argument('--from-index', type=Path, help='render a v1 JSON file as a list and detail page only')
    parser.add_argument('--observations', type=Path, help='private vg.comparison-observations.v1 manifest')
    parser.add_argument('--screens', type=Path, help='nonrecursive directory of paired local images')
    parser.add_argument('--private-names', action='store_true',
                        help='include supported display names in a private output file (aliases by default)')
    parser.add_argument('--format', choices=('html', 'json', 'zip'), default='html')
    parser.add_argument('-o', '--output', type=Path, help='required for ZIP, HTML or private names')
    args = parser.parse_args(argv)
    if (args.private_names or args.format != 'json') and args.output is None:
        parser.error('specify -o for private names, HTML or ZIP')
    if (args.observations is None) != (args.screens is None):
        parser.error('supply --observations and --screens together')
    if args.from_index is not None:
        if args.sources or args.observations or args.format != 'html':
            parser.error('--from-index accepts only a local JSON index and HTML output')
    elif not args.sources:
        parser.error('supply replay sources or --from-index')
    try:
        if args.from_index is not None:
            guard = ReportInputs(files=(args.from_index,))
            index = json.loads(args.from_index.read_text(encoding='utf-8-sig'), object_pairs_hook=_unique)
            if isinstance(index, dict) and index.get('name_mode') == 'private' and not args.private_names:
                parser.error('specify --private-names for a private index')
            write_report_output(guard, args.output, render_index(index))
            return 0
        export = HistoryExport(args.format)
        data, guard = collect_history(args.sources, args.observations, args.screens,
                                      private_names=args.private_names,
                                      on_match=None if args.format == 'json' else export.add)
        result = export.finish(data)
        if args.output is None:
            guard.recheck()
            sys.stdout.write(result)
        else:
            write_report_output(guard, args.output, result)
    except (ReplayInputError, ReplayOutputError) as exc:
        parser.error(exc.code)
    except (ValueError, OSError, OverflowError, RecursionError):
        parser.error('check recording, paired observations, image directory and output')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
