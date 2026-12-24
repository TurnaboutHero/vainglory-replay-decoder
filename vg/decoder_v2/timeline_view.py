"""Self-contained timeline viewer. The only executable script is the packaged viewer."""

import base64
import hashlib
import json
from pathlib import Path
from string import Template


ASSETS = Path(__file__).with_name('timeline_assets')


def _digest(text: str) -> str:
    return base64.b64encode(hashlib.sha256(text.encode('utf-8')).digest()).decode('ascii')


def _asset(name):
    return (ASSETS / name).read_text(encoding='utf-8')


def _data(obj):
    return json.dumps(obj, allow_nan=False, separators=(',', ':')).replace('<', r'\u003c')


def render_timeline(report: dict, *, include_flow: bool = False) -> str:
    """Keep every replay-derived string inside an inert JSON data block."""
    template = Template(_asset('page.html'))
    style = _asset('style.css')
    heading, heading_en = '경기 타임라인', 'Match timeline'
    nav = panel = block = init = update = ''
    if include_flow:
        from .match_flow import analyze_flow

        heading, heading_en = '경기 흐름 분석', 'Match flow'
        nav = '\n      <button type="button" data-focus="flow-title" data-en="Flow">분석</button>'
        panel = '\n' + _asset('flow.html').rstrip()
        block = '\n<script id="flow-data" type="application/json">' + _data(analyze_flow(report)) + '</script>'
        style += _asset('flow.css')
        init = _asset('flow.js')
        update = '    updateFlow(totals);\n'

    # Pack the optional panel inside the same private viewer scope. Empty
    # hooks leave ordinary timeline HTML (including its CSP hashes) unchanged.
    viewer = _asset('viewer.js')
    for marker, code in (('  // @flow:init\n', init), ('    // @flow:seek\n', update)):
        if viewer.count(marker) != 1:
            raise ValueError('missing or duplicate timeline extension point')
        viewer = viewer.replace(marker, code)
    return template.substitute(style=style, style_hash=_digest(style), viewer=viewer,
                               script_hash=_digest(viewer), data=_data(report), heading=heading,
                               heading_en=heading_en, flow_nav=nav, flow_panel=panel, flow_data=block)
