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


def render_timeline(report: dict, *, include_flow: bool = False, include_growth: bool = False,
                    linked_player: bool = False, history_jump: bool = False) -> str:
    """Keep every replay-derived string inside an inert JSON data block."""
    template = Template(_asset('page.html'))
    style = _asset('style.css')
    heading, heading_en = '경기 타임라인', 'Match timeline'
    nav = panel = block = init = update = ''
    if include_flow or include_growth:
        from .match_flow import analyze_flow

        heading, heading_en = '경기 흐름 분석', 'Match flow'
        nav = '\n      <button type="button" data-focus="flow-title" data-en="Flow">분석</button>'
        panel = '\n' + _asset('flow.html').rstrip()
        block = '\n<script id="flow-data" type="application/json">' + _data(analyze_flow(report)) + '</script>'
        style += _asset('flow.css')
        init = _asset('flow.js')
        update = '    updateFlow(totals);\n'

    if include_growth:
        from .player_growth import analyze_growth

        heading, heading_en = '선수 성장 분석', 'Player growth'
        nav = ('\n      <button type="button" data-focus="g-title" data-en="Pair">비교</button>'
               '\n      <button type="button" data-focus="g-build-title" data-en="Items">빌드</button>' + nav)
        panel = '\n' + _asset('growth.html').rstrip() + panel
        block += '\n<script id="growth-data" type="application/json">' + _data(analyze_growth(report)) + '</script>'
        style += _asset('growth.css')
        init += _asset('growth_chart.js') + _asset('growth_journal.js') + _asset('growth.js')
        update += '    updateGrowth();\n'

    # Pack the optional panels inside the same private viewer scope. Empty
    # hooks leave ordinary timeline HTML (including its CSP hashes) unchanged.
    viewer = _asset('viewer.js')
    for marker, code in (('  // @flow:init\n', init), ('    // @flow:seek\n', update)):
        if viewer.count(marker) != 1:
            raise ValueError('missing or duplicate timeline extension point')
        viewer = viewer.replace(marker, code)
    if linked_player and history_jump:
        raise ValueError('choose one local navigation mode')
    if linked_player or history_jump:
        marker = '  render();\n})();'
        if not include_growth or viewer.count(marker) != 1:
            raise ValueError('linked players need the growth viewer')
        jump = 'history_jump.js' if history_jump else 'comparison_jump.js'
        viewer = viewer.replace(marker, '  render();\n' + _asset(jump) + '})();')
    return template.substitute(style=style, style_hash=_digest(style), viewer=viewer,
                               script_hash=_digest(viewer), data=_data(report), heading=heading,
                               heading_en=heading_en, flow_nav=nav, flow_panel=panel, flow_data=block)
