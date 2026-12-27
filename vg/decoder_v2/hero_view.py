"""Package optional local assets in the existing search viewer and its CSP."""

import base64
import gzip
from pathlib import Path

from .timeline_view import _data


def assets(heroes, mode):
    def read(file):
        return (Path(__file__).with_name('hero_assets') / file).read_text(encoding='utf-8')

    payload = _data(heroes)
    # The standalone viewer already needs DecompressionStream. Keep the
    # extracted ZIP index uncompressed so it also works without that API.
    if mode == 'embedded':
        payload = _data(base64.b64encode(gzip.compress(payload.encode(), mtime=0)).decode('ascii'))
    panel = read('panel.html') + '<script type="application/json" id="hero-data">' + payload + '</script>\n'
    scripts = ''.join(read(name) for name in ('controls.js', 'metrics.js', 'item_track.js', 'evidence.js'))
    return read('navigation.html'), read('overview.html'), panel, read('heroes.css'), '{\n' + scripts + '}\n'
