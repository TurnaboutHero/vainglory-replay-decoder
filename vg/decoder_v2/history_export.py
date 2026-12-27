"""Offline exports for a versioned index and its recording-local detail pages."""

import base64
import gzip
import hashlib
import io
import json
from pathlib import Path
import re
from string import Template
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from .history_contract import validate_index
from .timeline_view import _data, _digest, render_timeline


def _asset(name):
    return (Path(__file__).with_name('history_assets') / name).read_text(encoding='utf-8')


def _page(data, mode, packed=None, hashes=None, policy=None, *, heroes=None):
    style = _asset('style.css')
    script = 'const digests = ' + _data(hashes or {}) + ';\n' + _asset('history.js')
    title = '베인글로리 전적 검색 · VGR'
    section = navigation = overview = panel = extension = ''
    if heroes is not None:
        from .hero_view import assets

        navigation, overview, panel, css, extension = assets(heroes, mode)
        section = ' data-section="heroes"'
        style += css
        title = '영웅 분석 · VGR'
    marker = '  // @history:extension\n'
    if script.count(marker) != 1:
        raise ValueError('invalid history assets')
    script = script.replace(marker, extension)
    inner_script, inner_style = policy or ('', '')
    return Template(_asset('page.html')).substitute(
        title=title, section=section, navigation=navigation, overview=overview, panel=panel,
        art=_asset('arena.svg'), icons=_asset('icons.svg'), css=style, script=script, mode=mode,
        style_hash=_digest(style), script_hash=_digest(script), inner_script=inner_script, inner_style=inner_style,
        data=_data(data), packed=_data(packed or {}))


def render_index(data):
    """Render a replaceable data-only index. This API never loads a path or embeds code from JSON."""
    validate_index(data)
    return _page(data, 'index')


class HistoryExport:
    """Package only local renderer output. No executable pages enter the JSON contract."""

    def __init__(self, fmt):
        if fmt not in ('json', 'html', 'zip'):
            raise ValueError('unsupported format')
        self.fmt = fmt
        self.pages = {}
        self.hashes = {}
        self.policy = None
        self.shell = None

    def add(self, key, doc):
        if self.fmt == 'json' or not re.fullmatch(r'M[0-9]{3,}', key) or key in self.pages:
            raise ValueError('invalid page')
        page = render_timeline(doc, include_growth=True, history_jump=True)
        body = page.encode()
        if self.fmt == 'zip':
            self.pages[key] = body
            return
        # Blob frames also inherit the parent's CSP. Allow precisely the two
        # bundled hashes, in addition to the history viewer's own script/style.
        script, style = re.search(
            r"script-src 'sha256-([A-Za-z0-9+/=]+)'; style-src 'sha256-([A-Za-z0-9+/=]+)'", page).groups()
        policy = (f"'sha256-{script}'", f"'sha256-{style}'")
        if self.policy and self.policy != policy:
            raise ValueError('inconsistent viewer assets')
        self.policy = policy
        self.hashes[key] = hashlib.sha256(body).hexdigest()
        # The linked viewer has one immutable shell. Compress each recording's
        # inert payload separately so opening one match never expands the rest.
        first = page.index('<script id="timeline"')
        last = page.rindex('<script>')
        shell = [page[:first], page[last:]]
        if self.shell is not None and self.shell != shell:
            raise ValueError('inconsistent viewer layout')
        self.shell = shell
        packed = gzip.compress(page[first:last].encode(), compresslevel=9, mtime=0)
        self.pages[key] = base64.b64encode(packed).decode('ascii')

    def finish(self, data, *, heroes=None):
        ids = validate_index(data)

        def serialize(doc):
            return json.dumps(doc, ensure_ascii=False, allow_nan=False, separators=(',', ':')) + '\n'

        report = data if heroes is None else dict(heroes, history=data)
        if self.fmt == 'json':
            return serialize(report)
        if set(self.pages) != ids:
            raise ValueError('missing or unselected match page')
        if self.fmt == 'html':
            return _page(data, 'embedded', dict(shell=self.shell, pages=self.pages), self.hashes, self.policy,
                         heroes=heroes)
        output = io.BytesIO()
        with ZipFile(output, 'w') as z:
            manifest = []

            def put(name, body):
                z.writestr(ZipInfo(name), body, compress_type=ZIP_DEFLATED)
                manifest.append(hashlib.sha256(body).hexdigest() + '  ' + name + '\n')

            put('index.html', _page(data, 'linked', heroes=heroes).encode())
            put('history.json', serialize(data).encode())
            if heroes is not None:
                put('heroes.json', serialize(report).encode())
            for key, body in sorted(self.pages.items()):
                put('matches/' + key + '.html', body)
            put('SHA256SUMS.txt', ''.join(manifest).encode())
        return output.getvalue()
