"""Back up stable replay families; snapshot stability does not prove match completion."""
import argparse
from dataclasses import asdict
from datetime import datetime
import hashlib
import json
import os
import math
import re
from pathlib import Path
import time
from typing import Literal, TypedDict

from vg.core.replay_archive import ArchiveError, Inventory, exclusive_lock, inventory, snapshot, verify_snapshot, _associated_manifest
from vg.core.replay_input import ReplayInputError
from vg.core.replay_output import ReplayOutputError, ReportInputs, write_report_output


class ScanResult(TypedDict):
    replay: str
    status: Literal['success', 'unchanged', 'pending', 'error']
    path: str
    error_code: str
    error: str


def _fingerprint(details: Inventory) -> str:
    payload = {'source': str(details.frame0.resolve()), 'sections': [asdict(e) for e in details.entries]}
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


class VGRWatcher:
    def __init__(self, backup_dir: str, temp_path: str | None = None):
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

    def _existing(self, receipt: Path, fingerprint: str, details: Inventory) -> Path | None:
        if not receipt.exists():
            return None
        try:
            data = json.loads(receipt.read_text(encoding='utf-8'))
            acknowledged, destination = data['fingerprint'], Path(data['snapshot'])
        except (OSError, UnicodeError, ValueError, KeyError, TypeError) as error:
            raise ArchiveError('recovery_required', receipt, f'Watcher receipt is unreadable: {error!r}') from error
        if acknowledged != fingerprint:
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
                    fingerprint = _fingerprint(details)
                    self._validate_target(receipt)
                    existing = self._existing(receipt, fingerprint, details)
                    if existing is not None:
                        return {'replay': str(frame0), 'status': 'unchanged', 'path': str(existing), 'error_code': '', 'error': ''}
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
            # Cache/export directories are intentionally flat. Do not traverse
            # unrelated nested folders (especially the Windows TEMP tree).
            families = tuple(sorted(p for p in self.temp_path.iterdir()
                                    if p.name.endswith('.0.vgr') and not p.name.startswith('._')))
        except (ReplayInputError, OSError) as error:
            self.last_scan_report.append({'replay': str(self.temp_path), 'status': 'error', 'path': '',
                                          'error_code': getattr(error, 'code', 'input_unreadable'), 'error': str(error)})
            return False
        for frame0 in families:
            try:
                result = self._backup(frame0.absolute())
            except (OSError, ValueError, KeyError, TypeError) as error:
                code = getattr(error, 'code', 'snapshot_failed')
                result: ScanResult = {'replay': str(frame0), 'status': 'pending' if code in ('source_changed', 'input_changed', 'slot_busy') else 'error',
                                      'path': '', 'error_code': code, 'error': str(error)}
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
    parser.add_argument('--once', action='store_true')
    args = parser.parse_args()
    if not math.isfinite(args.interval) or args.interval <= 0:
        parser.error('--interval must be finite and positive')
    watcher = VGRWatcher(args.backup_dir, args.temp)
    if args.once:
        watcher.scan_once()
        print(json.dumps(watcher.last_scan_report, indent=2, ensure_ascii=False))
        return 1 if any(row['status'] in ('pending', 'error') for row in watcher.last_scan_report) else 0
    watcher.watch(args.interval)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
