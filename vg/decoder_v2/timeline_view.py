"""Self-contained timeline viewer. The only executable script is the packaged viewer."""

import base64
import hashlib
import json
from pathlib import Path
from string import Template


ASSETS = Path(__file__).with_name('timeline_assets')


def _digest(text: str) -> str:
    return base64.b64encode(hashlib.sha256(text.encode('utf-8')).digest()).decode('ascii')


def render_timeline(report: dict) -> str:
    """Keep every replay-derived string inside an inert JSON data block."""
    data = json.dumps(report, allow_nan=False, separators=(',', ':')).replace('<', r'\u003c')
    template = Template((ASSETS / 'page.html').read_text(encoding='utf-8'))
    style = (ASSETS / 'style.css').read_text(encoding='utf-8')
    viewer = (ASSETS / 'viewer.js').read_text(encoding='utf-8')
    return template.substitute(style=style, style_hash=_digest(style),
                               viewer=viewer, script_hash=_digest(viewer), data=data)
