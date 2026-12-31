"""Explicit, completed local sources and an optional checksum-sealed, replayable spool."""

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
from typing import Iterable

from vg.core.replay_input import ReplayInputError, discover_replay_files, replay_sections
from vg.core.stat_evidence import frame_scope

MAX_BYTES = 256 * 1024 * 1024
MAX_SECTIONS = 65536
_SEAL = '.history-seal.json'
_START = 'part.0.vgr'


class SourceError(ValueError):
    """A single family can be fixed and retried. Do not expose its path."""


@dataclass(frozen=True)
class Snapshot:
    scope: str
    sections: tuple[tuple[int, int, str], ...]

    def seal(self):
        data = dict(schema='vg.completed-source.v1', scope=self.scope, sections=self.sections)
        return (json.dumps(data, separators=(',', ':')) + '\n').encode()


def _snapshot(frames):
    return Snapshot(frame_scope(frames), tuple(
        (n, len(data), hashlib.sha256(data).hexdigest()) for n, data in frames))


def _family(start):
    if not start.name.endswith('.0.vgr'):
        raise SourceError('missing_start')
    if start.parent.is_symlink() or start.parent.name.startswith('.pending-'):
        raise SourceError('unsafe_family')
    # Check before replay_sections reads any numeric sibling, including a FIFO.
    pattern = re.compile(re.escape(start.name[:-6]) + r'\.[0-9]+\.vgr')
    total = count = 0
    for path in start.parent.iterdir():
        # The decoder also reserves nonnumeric siblings in its output guard.
        if path.name.startswith(start.name[:-5]) and path.name.endswith('.vgr'):
            if path.is_symlink() or not path.is_file():
                raise SourceError('unsafe_section')
        if pattern.fullmatch(path.name):
            total += path.stat().st_size
            count += 1
            if total > MAX_BYTES or count > MAX_SECTIONS:
                raise SourceError('family_too_large')
    parts = replay_sections(start, require_contiguous=True)
    return tuple((n, p.read_bytes()) for n, p in parts)


def snapshot(start, *, sealed=False):
    """Snapshot exact numbered bytes. Spool metadata never supplies file paths."""
    start = Path(start)
    try:
        frames = _family(start)
        info = _snapshot(frames)
        seal = start.parent / _SEAL
        if sealed or seal.is_symlink() or seal.exists():
            expected = info.seal()
            names = {_SEAL} | {f'part.{n}.vgr' for n, _ in frames}
            if (start.name != _START or start.parent.name != info.scope[7:]
                    or seal.is_symlink() or not seal.is_file()
                    or {p.name for p in start.parent.iterdir()} != names
                    or seal.stat().st_size != len(expected) or seal.read_bytes() != expected):
                raise SourceError('invalid_seal')
        return info
    except ReplayInputError as exc:
        raise SourceError(exc.code) from exc
    except OSError as exc:
        raise SourceError('input_unreadable') from exc


def _published(root):
    if root.is_symlink() or not root.is_dir():
        raise SourceError('invalid_spool')
    for entry in sorted(root.iterdir()):
        if entry.name.startswith('.pending-'):
            continue
        if not re.fullmatch('[a-f0-9]{64}', entry.name) or entry.is_symlink() or not entry.is_dir():
            raise SourceError('invalid_spool_entry')
        yield entry


def starts(paths, spool=None):
    result = []
    for path in map(Path, paths):
        if path.is_symlink():
            raise SourceError('unsafe_source')
        if path.is_dir():
            result.extend((p, False) for p in discover_replay_files(path, include_orphans=True))
        else:
            result.append((path, False))
    if spool is not None:
        result.extend((entry / _START, True) for entry in _published(Path(spool)))
    if not result:
        raise SourceError('no_recordings')
    return result


def _sync(path):
    if os.name != 'nt':
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def _write(path, data):
    with path.open('xb') as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())


def stage_sections(spool, sections: Iterable[tuple[int, bytes]], *, expected_scope: str):
    """Adapter boundary. Supply a completed, ordered series with its numbered-series checksum.

    Return True for a publication, False for a reverified existing entry. No
    acknowledgement ever deletes a source. A private, dedicated directory is required.
    """
    if not isinstance(expected_scope, str) or not re.fullmatch('sha256:[a-f0-9]{64}', expected_scope):
        raise SourceError('invalid_checksum')
    frames, total = [], 0
    for i, (n, data) in enumerate(sections):
        if type(n) is not int or i != n or not isinstance(data, bytes) or not data:
            raise SourceError('invalid_section')
        total += len(data)
        if total > MAX_BYTES or i >= MAX_SECTIONS:
            raise SourceError('family_too_large')
        frames.append((n, data))
    info = _snapshot(frames)
    if not frames or info.scope != expected_scope:
        raise SourceError('checksum_mismatch')
    root = Path(spool)
    root.mkdir(mode=0o700, exist_ok=True)
    # Refuse to publish under a tree of unrelated files.
    entries = set(_published(root))
    target = root / info.scope[7:]

    def existing():
        if snapshot(target / _START, sealed=True) != info:
            raise SourceError('invalid_seal')
        return False

    if target in entries or target.is_symlink() or target.exists():
        return existing()
    tmp = Path(tempfile.mkdtemp(prefix='.pending-', dir=root))
    try:
        for n, data in frames:
            _write(tmp / f'part.{n}.vgr', data)
        _write(tmp / _SEAL, info.seal())
        _sync(tmp)
        try:
            tmp.rename(target)
        except OSError:
            if not target.exists():
                raise
            return existing()
        _sync(root)
        return True
    finally:
        if tmp.exists():
            shutil.rmtree(tmp)


def stage_recording(spool, start, *, expected_scope=None):
    """Seal this exact selection. The local copy checksum alone does not establish its origin."""
    start = Path(start)
    if expected_scope is not None and not re.fullmatch('sha256:[a-f0-9]{64}', expected_scope):
        raise SourceError('invalid_source_scope')
    info = snapshot(start)
    if expected_scope is not None and info.scope != expected_scope:
        raise SourceError('source_scope_mismatch')
    # Without a pin this only guards against changes between the two reads.
    copy_scope = expected_scope if expected_scope is not None else info.scope
    published = stage_sections(spool, _family(start), expected_scope=copy_scope)
    return info.scope, published


def stage_file(spool, start):
    return stage_recording(spool, start)[1]
