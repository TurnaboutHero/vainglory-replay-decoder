"""Maintain a local SQLite history collection using explicit offline imports only."""

import argparse
import os
from pathlib import Path
import sqlite3
import sys

from vg.core.replay_output import ReportInputs, stage_payload, validate_report_outputs

from .history_catalog import export, search, summary, verify
from .history_ingest import BatchError, ingest, installed_rules, stored_rules
from .history_sources import SourceError, stage_file, stage_recording, starts
from .history_storage import SCHEMA, connect, database_paths, encode


_RULES_NOTICE = (
    'The full decoder rule version is unknown from this report. See rules --db DB for stored '
    'K/D/A, CS and gold reader fingerprints. Updating, verifying or exporting '
    'does not recalculate saved K/D/A, CS or gold. To recheck, import the original files '
    'into a separate new database.')


def _parser():
    root = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    actions = root.add_subparsers(dest='action', required=True)

    def command(name, help_text):
        parser = actions.add_parser(name, help=help_text, allow_abbrev=False)
        parser.add_argument('--db', type=Path, required=True, help='owner-local .sqlite3, .sqlite or .db file')
        if name in ('summary', 'verify', 'ingest', 'export', 'heroes'):
            parser.epilog = _RULES_NOTICE
        return parser

    command('init', 'create or upgrade an existing history store')
    totals = command('summary', 'show aggregate coverage across selected recordings')
    totals.description = (
        'screen_paired counts selected final and mid recordings linked to supplied observations, '
        'including partial recordings. It does not establish OCR success, independent screen '
        'review or an official result.')
    command('verify', 'verify local integrity and projections')
    rules = actions.add_parser('rules', help='inspect saved or installed reader fingerprints', allow_abbrev=False)
    kind = rules.add_mutually_exclusive_group(required=True)
    kind.add_argument('--db', type=Path, help='read saved fingerprints only, by recording')
    kind.add_argument('--installed', action='store_true', help='inspect the installed reader code without a DB')
    rules.description = (
        'Inspect K/D/A, CS and gold reader fingerprints. Unknown means no usable pair. '
        'Neither mode decodes a replay or updates stored records.')
    find = command('search', 'look up a literal display label or an alias for unnamed rows')
    find.add_argument('query', nargs='?', help='omit to read one line from standard input')
    recover = command('recover', 'copy one local export, update the DB and write a new offline HTML report')
    recover.add_argument('source', type=Path, help='one .0.vgr file or one folder of numbered sections')
    recover.add_argument('--spool', required=True, type=Path, help='dedicated private folder for raw copies')
    recover.add_argument('-o', '--output', required=True, type=Path,
                         help='new local .html file outside the input and spool')
    origin = recover.add_mutually_exclusive_group()
    origin.add_argument('--expected-source-scope', metavar='sha256:HEX',
                        help='source_scope from an independently trusted snapshot.json for this recording')
    origin.add_argument('--reviewed-export', action='store_true',
                        help='only after comparing the files to one original export yourself (no hash confirmation)')
    recover.set_defaults(format='html', private_names=False)
    recover.epilog = ('Without either check, nothing is imported. Never derive a trusted reference from this '
                      'selection. If unsure, keep the originals separate and wait. Create the private parent '
                      'folders first. Open the new HTML locally. DB verification only checks local integrity. '
                      'Exit 3 means this input was excluded. Retry with the same DB and spool and a new -o file.')
    recover.epilog += ' ' + _RULES_NOTICE
    batch = command('ingest', 'import completed local families directly (use recover for checked copies and retries)')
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


def _new_output(args):
    output = args.output
    if output.suffix.lower() != '.' + args.format or output.exists() or output.is_symlink():
        raise ValueError('new_output_required')
    return output


def _publish(db, args):
    output = _new_output(args)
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
    temporary = stage_payload(output, payload, standalone=True)
    try:
        validate_report_outputs(guard, (output,))
        os.link(temporary, output)
    finally:
        temporary.unlink(missing_ok=True)
    return dict(exported=args.format, name_mode='private' if args.private_names else 'aliases')


def _recover(args):
    if args.expected_source_scope is None and not args.reviewed_export:
        raise SourceError('source_review_required')
    output = _new_output(args)
    database_paths(args.db)
    sources = starts([args.source])
    if len(sources) != 1:
        raise SourceError('single_export_required')
    start, _ = sources[0]
    if not all(p.parent.is_dir() for p in (args.db, output, args.spool)):
        raise SourceError('private_folder_required')
    if args.spool.is_symlink():
        raise SourceError('invalid_spool')
    try:
        input_dir = args.source if args.source.is_dir() else start.parent
        root, spool, store, target = (p.resolve() for p in (input_dir, args.spool, args.db, output))
    except RuntimeError as exc:  # Python 3.12 includes the path in a symlink loop error.
        raise SourceError('separate_locations') from exc
    if (root.is_relative_to(spool) or spool.is_relative_to(root)
            or any(p.is_relative_to(d) for p in (store, target) for d in (root, spool))):
        raise SourceError('separate_locations')
    scope, new_copy = stage_recording(args.spool, start, expected_scope=args.expected_source_scope)
    intake = ingest(args.db, spool=args.spool, spool_scope=scope)
    with connect(args.db) as db:
        check = verify(db, source_scope=scope)
        report = _publish(db, args)
    row = check['recording']
    step = 'Open the new -o HTML locally. Counts cover the DB. See recording for the selected input.'
    if row['status'] == 'excluded':
        step = ('This input is withheld. Review the reason in the HTML and compare the original before retrying.')
        if row['reason'] == 'missing_end':
            step = ('Open the HTML for exclusions. Wait for the rest of this same export. '
                    'Retry with the same DB and spool and a new -o file.')
    return dict(**intake, **report, new_copy=new_copy, db_verified=check['verified'], counts=check['counts'],
                recording=row, source_check='manual_review_only' if args.reviewed_export else 'ordered_bytes_match',
                next_step=step)


def _run(args):
    if args.action == 'rules' and args.installed:
        return installed_rules()
    if args.action == 'recover':
        return _recover(args)
    if args.action == 'stage':
        return dict(published=stage_file(args.spool, args.source))
    if args.action == 'ingest':
        return ingest(args.db, args.sources, spool=args.spool, observations=args.observations,
                      screens=args.screens, allow_partial=args.allow_partial, private_names=args.private_names)
    with connect(args.db, write=args.action == 'init') as db:
        if args.action == 'init':
            return dict(schema_version=SCHEMA)
        if args.action == 'rules':
            return stored_rules(db)
        if args.action == 'summary':
            return summary(db)
        if args.action == 'search':
            query = args.query if args.query is not None else sys.stdin.readline()
            return dict(hits=search(db, query))
        if args.action == 'verify':
            return verify(db)
        return _publish(db, args)


def _failure(args, error, **details):
    if args.action == 'recover':
        hints = {
            'source_review_required': 'Use --expected-source-scope from an independent trusted snapshot or '
                                      '--reviewed-export only after checking each file against one original export. '
                                      'Never use this selection as its own reference. If unsure, stop.',
            'invalid_source_scope': 'Use an independent source_scope (sha256, a colon, then 64 lowercase hex digits).',
            'source_scope_mismatch': 'Keep the trusted reference. Check all sections against the original export. '
                                     'Do not replace the reference or bypass the mismatch.',
            'new_output_required': 'Keep the previous report and retry with a new -o .html file.',
            'separate_locations': 'Keep the spool, DB and HTML outside the input folder. '
                                  'For a selected file this is its parent folder. Keep the DB and HTML outside the spool.',
            'private_folder_required': 'Create private parent folders for the DB, spool and HTML, then retry.',
            'single_export_required': 'Select one .0.vgr file or a dedicated folder for just one recording.',
            'invalid_spool': 'Select a dedicated private folder for the raw copies without symbolic links.',
            'invalid_seal': 'Keep the damaged copy separate and retry from the original in a fresh private spool.',
        }
        if error in ('missing_start', 'replay_gap', 'replay_empty', 'no_recordings'):
            step = 'Restore all numbered files from .0.vgr onward from the same export. Do not renumber. Then retry.'
        else:
            step = hints.get(error, 'Check the input, private folders and DB. A copy or DB update may already '
                             'exist. Keep them and retry with a new -o .html file.')
        details['next_step'] = step
    print(encode(dict(error=error, **details)), file=sys.stderr)
    return 2


def _needs_rule_notice(action, result):
    if action in ('summary', 'verify'):
        return result['counts']['included'] > 0
    if action == 'recover' and result['recording']['status'] == 'excluded':
        return False
    return action in ('export', 'heroes') or bool(result.get('reused'))


def main(argv=None):
    args = _parser().parse_args(argv)
    try:
        result = _run(args)
    except BatchError as exc:
        return _failure(args, 'batch_rolled_back', failed=exc.failed)
    except SourceError as exc:
        return _failure(args, str(exc))
    except (sqlite3.Error, ValueError, OSError, OverflowError, TypeError, KeyError,
            AttributeError, IndexError, RecursionError) as exc:
        # Parser, SQLite and filesystem exceptions may contain personal data.
        safe = {'wrong_database', 'migration_required', 'unsupported_schema', 'unrecognized_schema',
                'new_output_required', 'pair_observations_and_screens', 'review_conflict', 'empty_query',
                'database_extension_required', 'unsafe_database_path', 'invalid_review_sources',
                'snapshot_checksum', 'damaged_timeline', 'inconsistent_sections', 'inconsistent_projection',
                'invalid_manifest', 'invalid_patch_evidence', 'invalid_or_repeated_scope', 'duplicate_observation_key'}
        error = str(exc) if type(exc) is ValueError and str(exc) in safe else 'check_database_and_inputs'
        return _failure(args, error)
    # Preserve the JSON streams used by scripts and the original failure paths.
    if sys.stderr is not None and sys.stderr.isatty() and _needs_rule_notice(args.action, result):
        print(_RULES_NOTICE, file=sys.stderr)
    print(encode(result))
    return 3 if result.get('failed') or result.get('recording', {}).get('status') == 'excluded' else 0


if __name__ == '__main__':
    raise SystemExit(main())
