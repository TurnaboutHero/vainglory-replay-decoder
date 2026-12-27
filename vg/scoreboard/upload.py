"""Length-prefixed browser uploads. Filenames are never resolved or opened."""
import json
from pathlib import Path
import re
import struct
import subprocess
import sys
import unicodedata

from .summary import MAX_BYTES, MAX_FILES, MAX_SECONDS, Refusal


MIME = 'application/vnd.vgr.scoreboard'
MAX_MANIFEST = 128 * 1024
MAX_BODY = 4 + MAX_MANIFEST + MAX_BYTES
WORKER_SECONDS = 120
_REASONS = frozenset({
    'input', 'time', 'mixed', 'malformed', 'filename', 'sequence', 'duplicate',
    'limit', 'complex', 'mode', 'roster', 'no_roster', 'ending', 'ambiguous_time',
    'clock', 'range', 'gap', 'worker',
})


def _part(name):
    if not isinstance(name, str):
        raise Refusal('input')
    if len(name) > 255 or any(unicodedata.category(c).startswith('C') for c in name):
        raise Refusal('filename')
    clean = unicodedata.normalize('NFKC', name)
    if (not clean or clean.startswith('.') or clean != clean.strip()
            or any(c in '<>:"/\\|?*\u2028\u2029' or unicodedata.category(c).startswith('C')
                   for c in clean)
            or len(name.encode('utf-8')) > 255 or name[-4:].lower() != '.vgr' or '..' in clean
            or re.fullmatch(r'CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9]', clean.split('.')[0].rstrip(), re.I)):
        raise Refusal('filename')
    base = name[:-4]
    stem, dot, suffix = base.rpartition('.')
    index = None
    if dot and unicodedata.normalize('NFKC', suffix).isdecimal():
        if not re.fullmatch(r'0|[1-9][0-9]{0,2}', suffix):
            raise Refusal('filename')
        base, index = stem, int(suffix)
    if not base or base.endswith(('.', ' ')):
        raise Refusal('filename')
    return base, index


def unpack(body: bytes):
    """Read [seconds|null, reveal_names, [[basename, byte_count], ...]] and blobs."""
    if len(body) < 4:
        raise Refusal('input')
    size, = struct.unpack_from('>I', body)
    pos = 4 + size
    if not 0 < size <= MAX_MANIFEST or pos > len(body):
        raise Refusal('input')
    try:
        manifest = json.loads(body[4:pos].decode('utf-8'))
    except (ValueError, RecursionError):
        raise Refusal('input') from None
    if not isinstance(manifest, list) or len(manifest) != 3:
        raise Refusal('input')
    seconds, names, files = manifest
    if type(names) is not bool or not isinstance(files, list):
        raise Refusal('input')
    if seconds is not None and (type(seconds) is not int or not 0 <= seconds <= MAX_SECONDS):
        raise Refusal('time')
    if not 1 <= len(files) <= MAX_FILES:
        raise Refusal('limit')
    parts = {}
    total = 0
    family = None
    for entry in files:
        if not isinstance(entry, list) or len(entry) != 2:
            raise Refusal('input')
        name, length = entry
        if type(length) is not int or length < 0:
            raise Refusal('input')
        if not length:
            raise Refusal('malformed')
        total += length
        if total > MAX_BYTES:
            raise Refusal('limit')
        base, index = _part(name)
        if family is None:
            family = base
        if base != family or (index is None and len(files) != 1):
            raise Refusal('mixed')
        if index in parts:
            raise Refusal('duplicate')
        if pos + length > len(body):
            raise Refusal('input')
        parts[index] = body[pos:pos + length]
        pos += length
    if pos != len(body):
        raise Refusal('input')
    if None in parts:
        return [parts[None]], seconds, names, False
    if parts.keys() != set(range(len(files))):
        raise Refusal('sequence')
    return [parts[i] for i in range(len(files))], seconds, names, True


def decode(body: bytes) -> dict:
    """One fresh interpreter per analysis. Only a fixed entry point and two pipes."""
    if len(body) > MAX_BODY:
        raise Refusal('limit')
    worker = str(Path(__file__).resolve().with_name('worker.py'))
    try:
        result = subprocess.run(
            [sys.executable, '-I', '-S', '-B', worker], input=body,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=WORKER_SECONDS,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except subprocess.TimeoutExpired:
        raise Refusal('timeout') from None
    except OSError:
        raise Refusal('worker') from None
    if result.returncode or not 0 < len(result.stdout) <= 128 * 1024:
        raise Refusal('worker')
    try:
        response = json.loads(result.stdout)
    except (ValueError, RecursionError):
        raise Refusal('worker') from None
    if isinstance(response, dict):
        reason = response.get('error')
        if isinstance(reason, str) and reason in _REASONS:
            raise Refusal(reason)
        if response.get('schema') == 'vgr.scoreboard.v1':
            return response
    raise Refusal('worker')
