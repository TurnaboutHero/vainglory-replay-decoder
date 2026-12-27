"""Back up stable replay families; snapshot stability does not prove match completion."""
import argparse
from dataclasses import asdict
from datetime import datetime
import hashlib
import json
import os
import math
import re
import struct
from pathlib import Path
import time
from typing import Literal, NotRequired, TypedDict

from vg.core.replay_archive import (
    ArchiveError, Entry, Inventory, _associated_manifest, exclusive_lock, inventory, snapshot, verify_snapshot,
)
from vg.core.replay_input import ReplayInputError, numbered_sections
from vg.core.replay_output import ReplayOutputError, ReportInputs, write_report_output


class ScanResult(TypedDict):
    replay: str
    status: Literal['success', 'unchanged', 'pending', 'error']
    path: str
    error_code: str
    error: str
    retry_section: NotRequired[int]
    source_check: NotRequired[Literal['review_required', 'ordered_bytes_match']]
    source_notice: NotRequired[str]


class _RetrySection(ArchiveError):
    def __init__(self, code: str, path: Path, index: int, reason: str):
        self.index = index
        super().__init__(code, path, reason)


def _flat_families(root: Path) -> list[Path]:
    """Select one actual numbered file per family without walking the TEMP tree."""
    first: dict[str, tuple[int, Path]] = {}
    with os.scandir(root) as entries:
        for entry in entries:
            match = re.fullmatch(r'(.*)\.([0-9]+)\.vgr', entry.name, re.DOTALL)
            if not match or entry.name.startswith('._') or entry.is_dir(follow_symlinks=False):
                continue
            # Numeric order puts .2 before .10. Paths break ties in favor of .0 over .00.
            candidate = (int(match[2]), Path(entry.path))
            first[match[1]] = min(candidate, first.get(match[1], candidate))
    return sorted(path for _, path in first.values())


def _first_gap(frame0: Path) -> int | None:
    # Other files can arrive between discovery and the failed backup.
    try:
        sections = numbered_sections(frame0)
    except (OSError, ReplayInputError):
        return None
    return next((i for i, (n, _) in enumerate(sections) if i != n), None)


def _fingerprint(details: Inventory) -> str:
    payload = {'source': str(details.frame0.resolve()), 'sections': [asdict(e) for e in details.entries]}
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def _checked_bytes(root: Path, entry: Entry) -> bytes:
    path = root / entry.name
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != entry.sha256:
        raise ArchiveError('source_changed', path, 'Section changed during the overlap check')
    return data


def _check_tail(details: Inventory) -> None:
    """A paused writer can leave a cut record unchanged for many polls."""
    from vg.core.native_stats import inspect_native_clock
    from vg.core.vgr_records import VGRRecordError, iter_records

    sections = [e for e in details.entries if e.name.endswith('.vgr')]
    last = len(sections) - 1
    data = _checked_bytes(details.frame0.parent, sections[last])
    try:
        for _ in iter_records(data):
            pass
    except VGRRecordError as error:
        # Keep the raw backup contract for unrecognized files. Only hold a
        # malformed tail when the records before it have a readable clock.
        if error.offset and inspect_native_clock([(last, data[:error.offset])]).valid:
            raise _RetrySection('replay_incomplete', details.frame0, last,
                                'Unreadable record after a valid clock. Wait for the write to finish.') from error


def _opening_roster(data: bytes) -> set[tuple[int, int, int]] | None:
    """Cheap filter for repeated 03ee headers. Never establishes provenance."""
    from vg.core.vgr_records import VGRRecordError, iter_records

    players = set()
    try:
        for record in iter_records(data):
            if record.opcode != 0x03ee:
                break
            payload = record.payload
            if len(payload) not in (216, 222):
                return None
            players.add((*struct.unpack_from('>II', payload, 160), payload[210] & 15))
    except VGRRecordError:
        return None
    return players or None


def _check_rosters(details: Inventory) -> None:
    """Only conflicting, independently readable rosters justify a hold."""
    from vg.core.native_roster import read_native_roster

    sections = [e for e in details.entries if e.name.endswith('.vgr')]
    if len(sections) < 2:
        return
    first = None
    for index, entry in enumerate(sections):
        data = _checked_bytes(details.frame0.parent, entry)
        # Inspect both ends in full. Inside, corroborate any changed or
        # unrecognized opening with the existing native reader before acting.
        if first and index < len(sections) - 1 and _opening_roster(data) == first:
            continue
        result = read_native_roster([(index, data)])
        if not result.valid:
            continue
        current = {(p.entity_id, p.definition_index, p.team_id) for p in result.players}
        if first is None:
            first, left = current, index
        elif current != first:
            raise _RetrySection('replay_overlap', details.frame0, index,
                                f'Recorded rosters differ in sections {left} and {index}. '
                                'Wait for the copy to finish or use a separate folder for one export.')


class VGRWatcher:
    def __init__(self, backup_dir: str, temp_path: str | None = None, *,
                 expected_source_scope: str | None = None):
        if expected_source_scope is not None and not re.fullmatch(r'sha256:[a-f0-9]{64}', expected_source_scope):
            raise ValueError('Expected an independent source_scope formatted as sha256:<64 lowercase hex digits>')
        self.expected_source_scope = expected_source_scope
        self._last_roster_scope: str | None = None
        self.temp_path = Path(temp_path) if temp_path else Path(os.environ.get('TEMP', os.environ.get('TMP', 'C:\\Temp')))
        self.backup_dir = Path(backup_dir).absolute()
        self.last_scan_report: list[ScanResult] = []
        self.known_replays: set[str] = set()
        self.last_backup_hash: str | None = None

    def _validate_roots(self) -> None:
        if self.temp_path.is_symlink() or self.backup_dir.is_symlink():
            raise ArchiveError('archive_overlap', self.backup_dir, 'Source and archive roots must not be symbolic links')
        source, target = self.temp_path.resolve(), self.backup_dir.resolve()
        if not self.temp_path.is_dir():
            raise ArchiveError('input_missing', self.temp_path, 'Select an existing local export/cache directory')
        if source.is_relative_to(target) or target.is_relative_to(source):
            raise ArchiveError('archive_overlap', self.backup_dir, 'Source and archive must be disjoint, non-symlink directories')

    def _validate_source(self, frame0: Path) -> None:
        self._validate_roots()
        if frame0.parent.resolve() != self.temp_path.resolve():
            raise ArchiveError('input_outside_root', frame0, 'Select a direct child of the configured source')
        family = frame0.name[:-6]
        if not family or not frame0.name.endswith('.0.vgr'):
            raise ArchiveError('replay_malformed', frame0, 'Expected a numbered replay start')
        pattern = re.compile(re.escape(family) + r'\.[0-9]+\.vgr\Z')
        files = [p for p in frame0.parent.iterdir() if pattern.fullmatch(p.name)]
        manifest = _associated_manifest(frame0)
        if manifest is not None:
            files.append(manifest)
        for path in files:
            if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
                raise ArchiveError('archive_overlap', path, 'Linked or non-regular replay input is not collected')

    def _validate_target(self, path: Path) -> None:
        # Do not follow an existing link below the selected archive root,
        # even if it points to another local directory. This is a guard for
        # ordinary filesystem configuration, not isolation from concurrent
        # malicious filesystem mutation.
        self._validate_roots()
        relative = path.relative_to(self.backup_dir)
        node = self.backup_dir
        for part in relative.parts:
            node /= part
            if node.is_symlink():
                raise ArchiveError('archive_overlap', node, 'Linked archive path is not collected')
        if not path.resolve().is_relative_to(self.backup_dir.resolve()):
            raise ArchiveError('archive_overlap', path, 'Archive target leaves backup root')

    def _paths(self, frame0: Path) -> tuple[Path, Path]:
        identity = hashlib.sha256(str(frame0.resolve()).encode()).hexdigest()
        receipts = self.backup_dir / '.watcher'
        return receipts / f'{identity}.json', receipts / f'{identity}.lock'

    def _check_previous(self, details: Inventory, destination: Path, acknowledged: str) -> None:
        """Hold a prefix or possible in-place handoff only against a verified checkpoint."""
        frame0 = details.frame0
        if (destination.name != acknowledged or '..' in destination.parts
                or not destination.is_relative_to(self.backup_dir)):
            return
        try:
            self._validate_target(destination)
            if any(p.is_symlink() or not p.is_file() or p.stat().st_nlink != 1 for p in destination.iterdir()):
                return
            saved = inventory(destination / frame0.name, manifest=True)
            if _fingerprint(Inventory(frame0, saved.entries, saved.scope)) != acknowledged:
                return
            verify_snapshot(destination, saved)
        except (OSError, ReplayInputError):
            # A missing or damaged older copy must never suppress a distinct input.
            return

        previous = [e for e in saved.entries if e.name.endswith('.vgr')]
        current = [e for e in details.entries if e.name.endswith('.vgr')]
        if len(current) < len(previous) and set(details.entries).issubset(saved.entries):
            raise _RetrySection('replay_shorter', frame0, len(current),
                                'All selected files match a longer verified backup. Kept its receipt.')

        # Both inventories are contiguous and numerically ordered. A writer can
        # replace section zero first or last. Manifests are not replay sections.
        retained = next((i for i, (old, new) in enumerate(zip(previous, current))
                         if old.sha256 == new.sha256), None)
        # An independent, exact pin can repair an equal-length mixed copy.
        # It must not promote a short prefix over a verified longer backup.
        if retained is None or (self.expected_source_scope is not None and len(current) == len(previous)):
            return
        for old, new in zip(previous, current):
            if old.sha256 == new.sha256:
                continue
            if new.size > old.size:
                data = _checked_bytes(frame0.parent, new)
                if hashlib.sha256(data[:old.size]).hexdigest() == old.sha256:
                    continue  # A growing section still contains all its earlier bytes.
            raise _RetrySection('replay_overlap', frame0, retained,
                                'Rewritten and retained sections may belong to different exports. '
                                'Wait for the copy to finish or use a separate folder for one export.')

    def _existing(self, receipt: Path, fingerprint: str, details: Inventory) -> Path | None:
        if not receipt.exists():
            return None
        try:
            data = json.loads(receipt.read_text(encoding='utf-8'))
            acknowledged, destination = data['fingerprint'], Path(data['snapshot'])
        except (OSError, UnicodeError, ValueError, KeyError, TypeError) as error:
            raise ArchiveError('recovery_required', receipt, f'Watcher receipt is unreadable: {error!r}') from error
        if acknowledged != fingerprint:
            self._check_previous(details, destination, acknowledged)
            return None
        if not destination.resolve().is_relative_to(self.backup_dir.resolve()) or destination.is_symlink():
            raise ArchiveError('recovery_required', receipt, 'Snapshot receipt leaves backup directory')
        verify_snapshot(destination, details)
        return destination

    def _backup(self, frame0: Path) -> ScanResult:
        self._validate_source(frame0)
        receipt, lock = self._paths(frame0)
        operation = receipt.parent / (receipt.stem + '.operation')
        for target in (receipt, lock, operation):
            self._validate_target(target)
        receipt.parent.mkdir(parents=True, exist_ok=True)
        with exclusive_lock(lock, operation, recover_dead=True):
            for attempt in range(2):
                try:
                    self._validate_source(frame0)
                    details = inventory(frame0, manifest=True)
                    if self.expected_source_scope is not None and details.scope != self.expected_source_scope:
                        raise ArchiveError('replay_source_mismatch', frame0,
                                           'Numbered files differ from the independent reference. '
                                           'Check the entire export before retrying.')
                    fingerprint = _fingerprint(details)
                    self._validate_target(receipt)
                    existing = self._existing(receipt, fingerprint, details)
                    if self._last_roster_scope != details.scope:
                        _check_rosters(details)
                        self._last_roster_scope = details.scope
                    if existing is not None:
                        return {'replay': str(frame0), 'status': 'unchanged', 'path': str(existing), 'error_code': '', 'error': ''}
                    _check_tail(details)
                    destination = self.backup_dir / datetime.now().strftime('%y.%m.%d') / 'cache' / frame0.name[:-6] / fingerprint
                    self._validate_target(destination)
                    self._validate_target(destination.parent / '.snapshot.lock')
                    source_inputs = ReportInputs(files=tuple(frame0.parent / e.name for e in details.entries), replays=(frame0,))
                    self._validate_source(frame0)
                    result = snapshot(frame0, destination, expected=details)
                    source_inputs.recheck()
                    self._validate_target(receipt)
                    write_report_output(source_inputs, receipt, json.dumps({'fingerprint': fingerprint, 'snapshot': result['path']}, indent=2))
                    self.known_replays.add(str(frame0.resolve()))
                    self.last_backup_hash = fingerprint
                    return {'replay': str(frame0), 'status': 'success', 'path': result['path'], 'error_code': '', 'error': ''}
                except (ArchiveError, ReplayOutputError) as error:
                    if error.code not in ('source_changed', 'input_changed') or attempt == 1:
                        raise
        raise ArchiveError('source_changed', frame0, 'No stable source after two attempts')

    def backup_replay(self, replay_name: str) -> Path | None:
        result = self._backup((self.temp_path / f'{replay_name}.0.vgr').absolute())
        return Path(result['path'])

    def scan_once(self) -> bool:
        self.last_scan_report = []
        try:
            self._validate_roots()
            families = _flat_families(self.temp_path)
        except (ReplayInputError, OSError) as error:
            self.last_scan_report.append({'replay': str(self.temp_path), 'status': 'error', 'path': '',
                                          'error_code': getattr(error, 'code', 'input_unreadable'), 'error': str(error)})
            return False
        for candidate in families:
            try:
                if not candidate.name.endswith('.0.vgr'):
                    raise _RetrySection('replay_missing_start', candidate, 0, 'Missing the original .0.vgr file.')
                result = self._backup(candidate.absolute())
                if self.expected_source_scope is None:
                    result['source_check'] = 'review_required'
                    result['source_notice'] = ('Raw backup only. Confirm the numbered files against an independent '
                                               'source before treating them as one recording.')
                else:
                    result['source_check'] = 'ordered_bytes_match'
            except (OSError, ValueError, KeyError, TypeError) as error:
                code = getattr(error, 'code', 'snapshot_failed')
                pending = isinstance(error, _RetrySection) or code in (
                    'source_changed', 'input_changed', 'slot_busy', 'replay_source_mismatch')
                result: ScanResult = {'replay': str(candidate), 'status': 'pending' if pending else 'error',
                                      'path': '', 'error_code': code, 'error': str(error)}
                retry = error.index if isinstance(error, _RetrySection) else None
                if code == 'replay_gap':
                    retry = _first_gap(candidate)
                if retry is not None:
                    result['retry_section'] = retry
                    result['error'] += f' Check section {retry} from the same export and rescan. Do not renumber files.'
            self.last_scan_report.append(result)
        return any(row['status'] == 'success' for row in self.last_scan_report)

    def watch(self, interval: float = 5) -> None:
        if not math.isfinite(interval) or interval <= 0:
            raise ValueError('interval must be finite and positive')
        try:
            while True:
                self.scan_once()
                print(json.dumps(self.last_scan_report, ensure_ascii=False), flush=True)
                time.sleep(interval)
        except KeyboardInterrupt:
            return


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('backup_dir', nargs='?', default='./vgr_backups')
    parser.add_argument('-t', '--temp')
    parser.add_argument('-i', '--interval', type=float, default=5, help='Seconds between completed scans; use 1 for a dedicated export folder')
    parser.add_argument('--expected-source-scope', metavar='sha256:HEX',
                        help='Require numbered bytes matching an independent snapshot.json source_scope')
    parser.add_argument('--once', action='store_true')
    args = parser.parse_args()
    if not math.isfinite(args.interval) or args.interval <= 0:
        parser.error('--interval must be finite and positive')
    try:
        watcher = VGRWatcher(args.backup_dir, args.temp, expected_source_scope=args.expected_source_scope)
    except ValueError as error:
        parser.error(str(error))
    if args.once:
        watcher.scan_once()
        print(json.dumps(watcher.last_scan_report, indent=2, ensure_ascii=False))
        return 1 if any(row['status'] in ('pending', 'error') for row in watcher.last_scan_report) else 0
    watcher.watch(args.interval)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
