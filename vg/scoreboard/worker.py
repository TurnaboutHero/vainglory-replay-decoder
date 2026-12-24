"""Private stdio entry point. Never read user-supplied paths or write replays."""
import json
from pathlib import Path
import sys


def _limits():
    # Portable byte/record caps and wall-clock timeout apply on every OS.
    # Add a virtual-memory ceiling on Linux, where RLIMIT_AS is supported.
    if sys.platform == 'linux':
        import resource
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        soft, hard = resource.getrlimit(resource.RLIMIT_AS)
        cap = min(v for v in (soft, hard, 1024**3) if v != resource.RLIM_INFINITY)
        resource.setrlimit(resource.RLIMIT_AS, (cap, hard))


def main():
    _limits()
    # -I -S excludes the caller's directory and site configuration. Add only
    # the installed package root containing this file (also works in a checkout).
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from vg.scoreboard.summary import Refusal, scoreboard
    from vg.scoreboard.upload import MAX_BODY, unpack
    try:
        parts, seconds, names, numbered = unpack(sys.stdin.buffer.read(MAX_BODY + 1))
        result = scoreboard(parts, seconds=seconds, names=names)
        result['numbered'] = numbered
    except Refusal as exc:
        result = {'error': str(exc)}
    except MemoryError:
        result = {'error': 'complex'}
    sys.stdout.buffer.write(json.dumps(result, allow_nan=False).encode('ascii'))


if __name__ == '__main__':
    main()
