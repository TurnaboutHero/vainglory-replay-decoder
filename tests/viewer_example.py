"""Synthetic public test input only. No game files, external data or client."""

from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from tests.test_native_inventory import anchor, consume, grant, packet, stack
from tests.test_native_roster import roster
from tests.test_native_stats import attribute, resource
from tests.test_player_state_service import state_snapshot


def example():
    """Deliberately distinct clocks, equal stamps and a per-field conflict."""
    a, b = 70123, 70567
    return b''.join((
        anchor(120, 35),
        roster(a, b'SYNTHETIC-A', time=120),
        roster(b, b'SYNTHETIC-B', definition=242, team=2, time=120),
        state_snapshot(120.25, a, ((458, 41, 1), (458, 42, 1)), (3, 1, 7, 42), (350, 1150)),
        state_snapshot(120.5, b, (), (0, 2, 5, 0), (0, 700), 242),
        attribute(121.5, 4, mode=1, entity=a),
        attribute(121.5, 5, mode=1, entity=a),
        attribute(121.5, 0, mode=1, entity=b),
        resource(122.5, 75.25, index=6, entity=a),
        resource(123.5, 1, index=14, entity=a),
        grant(124.5, actor=b),
        stack(125.5, quantity=0, actor=b),
        consume(126.5, actor=b),
        packet(127.5, 0xffff, b'UNEXPOSED'),
        state_snapshot(128.5, b, (), (0, 2, 5, 9), (0, 700), 242),
        packet(129.5, 0xffff),
    ))


if __name__ == '__main__':
    if len(sys.argv) != 2:
        raise SystemExit('python -m tests.viewer_example NEW.html')
    with TemporaryDirectory() as tmp:
        recording = Path(tmp) / 'demo.0.vgr'
        recording.write_bytes(example())
        subprocess.run([sys.executable, '-B', '-m', 'vg.decoder_v2.record_playback.viewer',
                        recording, '--synthetic', '--record', '4', '--verify', '-o', sys.argv[1]],
                       check=True)
