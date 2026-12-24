"""Maintain a local SQLite history collection using explicit offline imports only."""

import argparse
import os
from pathlib import Path
import sqlite3
import sys

from vg.core.replay_output import ReportInputs, stage_payload, validate_report_outputs

from .history_catalog import export, search, summary, verify
from .history_ingest import BatchError, ingest
from .history_sources import SourceError, stage_file
from .history_storage import SCHEMA, connect, database_paths, encode


def _parser():
    root = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    actions = root.add_subparsers(dest='action', required=True)

    def command(name, help_text):
        parser = actions.add_parser(name, help=help_text, allow_abbrev=False)
        parser.add_argument('--db', type=Path, required=True, help='owner-local .sqlite3, .sqlite or .db file')
        return parser

    command('init', 'create or upgrade an existing history store')
    command('summary', 'show aggregate coverage across selected recordings')
    command('verify', 'verify local integrity and projections')
    find = command('search', 'look up a literal display label or an alias for unnamed rows')
    find.add_argument('query', nargs='?', help='omit to read one line from standard input')
    batch = command('ingest', 'atomically import completed local families')
    batch.add_argument('sources', nargs='*', type=Path, help='directories or .0.vgr files')
    batch.add_argument('--spool', type=Path, help='also ingest previously sealed families')
    batch.add_argument('--observations', type=Path, help='vg.comparison-observations.v1 manifest')
    batch.add_argument('--screens', type=Path, help='paired local screen directory')
    batch.add_argument('--allow-partial', action='store_true', help='skip invalid sources and return exit code 3')
    batch.add_argument('--private-names', action='store_true', help='store supported owner-only display labels')
    heroes = command('heroes', 'compare hero observations within one cohort at a time')
    heroes.add_argument('--patch-evidence', type=Path, help='optional reviewed vg.history-patches.v1 file')
    out = command('export', 'create a new match history file, with aliases by default')
    for report in (heroes, out):
        report.add_argument('--format', choices=('json', 'html', 'zip'), default='html')
        report.add_argument('--private-names', action='store_true', help='include locally retained display labels')
        report.add_argument('-o', '--output', required=True, type=Path, help='a new file matching --format')
    stage = actions.add_parser('stage', help='seal a private copy of one completed family', allow_abbrev=False)
    stage.add_argument('source', type=Path, help='one explicit .0.vgr start')
    stage.add_argument('--spool', type=Path, required=True)
    stage.add_argument('--complete', action='store_true', required=True, help='confirm the file export is complete')
    return root


def _publish(db, args):
    output = args.output
    if output.suffix.lower() != '.' + args.format or output.exists() or output.is_symlink():
        raise ValueError('new_output_required')
    path, *reserved = database_paths(args.db)
    proof = getattr(args, 'patch_evidence', None)
    files = [path]
    if proof:
        if proof.is_symlink() or proof.suffix.lower() != '.json' or not proof.is_file():
            raise ValueError('invalid_patch_evidence')
        files.append(proof)
    guard = ReportInputs(files=files, reserved_files=reserved)
    validate_report_outputs(guard, (output,))
    if args.action == 'heroes':
        from .hero_store import analyze, patch_evidence
        from .history_export import HistoryExport

        patches = patch_evidence(proof) if proof else None
        writer = HistoryExport(args.format)
        report = analyze(db, patches=patches, private_names=args.private_names,
                         on_match=None if args.format == 'json' else writer.add)
        history = report.pop('history')
        payload = writer.finish(history, heroes=report)
    else:
        payload = export(db, args.format, private_names=args.private_names)
    temporary = stage_payload(output, payload)
    try:
        validate_report_outputs(guard, (output,))
        os.link(temporary, output)
    finally:
        temporary.unlink(missing_ok=True)
    return dict(exported=args.format, name_mode='private' if args.private_names else 'aliases')


def _run(args):
    if args.action == 'stage':
        return dict(published=stage_file(args.spool, args.source))
    if args.action == 'ingest':
        return ingest(args.db, args.sources, spool=args.spool, observations=args.observations,
                      screens=args.screens, allow_partial=args.allow_partial, private_names=args.private_names)
    with connect(args.db, write=args.action == 'init') as db:
        if args.action == 'init':
            return dict(schema_version=SCHEMA)
        if args.action == 'summary':
            return summary(db)
        if args.action == 'search':
            query = args.query if args.query is not None else sys.stdin.readline()
            return dict(hits=search(db, query))
        if args.action == 'verify':
            return verify(db)
        return _publish(db, args)


def main(argv=None):
    args = _parser().parse_args(argv)
    try:
        result = _run(args)
    except BatchError as exc:
        print(encode(dict(error='batch_rolled_back', failed=exc.failed)), file=sys.stderr)
        return 2
    except SourceError as exc:
        print(encode(dict(error=str(exc))), file=sys.stderr)
        return 2
    except (sqlite3.Error, ValueError, OSError, OverflowError, TypeError, KeyError,
            AttributeError, IndexError, RecursionError) as exc:
        # Parser, SQLite and filesystem exceptions may contain personal data.
        safe = {'wrong_database', 'migration_required', 'unsupported_schema', 'unrecognized_schema',
                'new_output_required', 'pair_observations_and_screens', 'review_conflict', 'empty_query',
                'database_extension_required', 'unsafe_database_path', 'invalid_review_sources',
                'snapshot_checksum', 'damaged_timeline', 'inconsistent_sections', 'inconsistent_projection',
                'invalid_manifest', 'invalid_patch_evidence', 'invalid_or_repeated_scope', 'duplicate_observation_key'}
        error = str(exc) if type(exc) is ValueError and str(exc) in safe else 'check_database_and_inputs'
        print(encode(dict(error=error)), file=sys.stderr)
        return 2
    print(encode(result))
    return 3 if result.get('failed') else 0


if __name__ == '__main__':
    raise SystemExit(main())
