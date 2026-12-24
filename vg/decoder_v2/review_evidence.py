"""Compare local replay observations and manual visual cues without inferring events."""

import argparse
from pathlib import Path
import sys

from vg.core.cli_encoding import configure_cli_encoding
from vg.core.replay_input import ReplayInputError
from vg.core.replay_output import ReplayOutputError, write_report_output
from .evidence_export import render_review
from .screen_evidence import audit_screens


def main(argv=None):
    configure_cli_encoding()
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('sources', nargs='+', type=Path, help='directories or explicit .0.vgr files')
    parser.add_argument('--observations', required=True, type=Path,
                        help='private comparison observations with optional manual review blocks')
    parser.add_argument('--screens', required=True, type=Path, help='local PNG or JPEG directory, nonrecursive')
    parser.add_argument('--format', choices=('html', 'json', 'csv', 'zip'), default='html')
    parser.add_argument('-o', '--output', type=Path, help='required for ZIP')
    args = parser.parse_args(argv)
    if args.format == 'zip' and args.output is None:
        parser.error('specify -o for the ZIP archive')
    try:
        pages = {} if args.format == 'zip' else None
        data, guard = audit_screens(args.sources, args.observations, args.screens, pages=pages)
        payload = render_review(data, args.format, pages)
        if args.output is None:
            guard.recheck()
            sys.stdout.write(payload)
        else:
            write_report_output(guard, args.output, payload)
    except (ReplayInputError, ReplayOutputError) as exc:
        parser.error(exc.code)
    except (ValueError, OSError, OverflowError, RecursionError):
        parser.error('check inputs, paired observations, frame files and output')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
