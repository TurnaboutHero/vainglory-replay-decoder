"""Build a local multi-recording comparison with optional paired observations."""

import argparse
from pathlib import Path
import sys

from vg.core.cli_encoding import configure_cli_encoding
from vg.core.replay_input import ReplayInputError
from vg.core.replay_output import ReplayOutputError, write_report_output
from .comparison_export import render_export
from .comparison_inputs import collect


def main(argv=None):
    configure_cli_encoding()
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('sources', nargs='+', type=Path, help='directories or explicit .0.vgr files')
    parser.add_argument('--observations', type=Path, help='local vg.comparison-observations.v1 JSON')
    parser.add_argument('--screens', type=Path, help='local directory of paired images (nonrecursive)')
    parser.add_argument('--format', choices=('html', 'json', 'csv', 'zip'), default='html')
    parser.add_argument('-o', '--output', type=Path, help='required for ZIP archives')
    args = parser.parse_args(argv)
    if args.format == 'zip' and args.output is None:
        parser.error('specify -o for the ZIP archive')
    if (args.observations is None) != (args.screens is None):
        parser.error('supply --observations and --screens together')
    try:
        data, pages, guard = collect(args.sources, args.observations, args.screens, linked=args.format == 'zip')
        payload = render_export(data, pages, args.format)
        if args.output is None:
            guard.recheck()
            sys.stdout.write(payload)
        else:
            write_report_output(guard, args.output, payload)
    except (ReplayInputError, ReplayOutputError) as error:
        parser.error(error.code)
    except (OSError, ValueError, OverflowError):
        parser.error('check recording, observation manifest, image directory and output')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
