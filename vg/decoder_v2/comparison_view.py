"""Offline, CSP-restricted comparison surface. Only packaged code can execute."""

from pathlib import Path
from string import Template

from .timeline_view import _data, _digest


def render_comparison(data, *, linked=False):
    def asset(name):
        return (Path(__file__).with_name('comparison_assets') / name).read_text(encoding='utf-8')

    css = asset('style.css')
    script = asset('viewer.js')
    return Template(asset('page.html')).substitute(
        css=css, script=script, style_hash=_digest(css), script_hash=_digest(script),
        data=_data(data), linked='yes' if linked else 'no')
