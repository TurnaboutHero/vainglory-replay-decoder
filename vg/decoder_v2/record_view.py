"""Self-contained, paged inspection. Only a small directory is decoded eagerly."""

import base64
import gzip
from pathlib import Path
from string import Template
import struct

from .timeline_view import _data, _digest


ASSETS = Path(__file__).with_name('inspector_assets')
PAGE = 1024
_DIRECTORY = struct.Struct('<IIII')


def _encode(data):
    if not isinstance(data, bytes):
        data = _data(data).encode('utf-8')
    return base64.b64encode(gzip.compress(data, compresslevel=4, mtime=0)).decode('ascii')


def package(x, *, raw=False):
    """Fixed-width search directory, sparse columns and lazy wire-value pages."""
    book = x.book
    meta = x.summary(raw=raw)
    # uint64 section numbers can exceed a browser's exact integer range.
    for part in meta['sections']:
        part['number'] = str(part['number'])
    meta['missing_sections'] = [[str(lo), str(hi)] for lo, hi in book.missing]
    meta['framing_issues'] = [dict(issue, section=str(issue['section'])) for issue in book.issues]
    directory = bytearray(_DIRECTORY.size * len(book))
    names = {'': 0}
    pages = []
    for base in range(0, len(book), PAGE):
        values = []
        for n in range(base, min(base + PAGE, len(book))):
            wire = book.wire(n)
            row = x.values(n)
            refs = [names.setdefault(v, len(names)) for v in row if isinstance(v, str)]
            if len(refs) > 2:
                raise ValueError('reference directory needs a new schema')
            bits = struct.unpack_from('>I', wire)[0]
            _DIRECTORY.pack_into(directory, n * _DIRECTORY.size, book.codes[n], bits,
                                 refs[0] if refs else 0, refs[1] if len(refs) > 1 else 0)
            values.append([row, wire.hex()] if raw else row)
        pages.append(_encode(values))
    return dict(meta=meta, page_size=PAGE, refs=list(names), directory=_encode(bytes(directory)),
                notes=_encode(list(x.state.fields.notes.items())),
                spawns=_encode(x.spawns), columns=_encode(x.state.fields.columns), xp=_encode(list(x.state.xp.trace.items())),
                pages=pages, tails={str(i['section']): _encode(book.tail(i['section']).hex())
                                    for i in book.issues if raw and i['length']})


def render(x, *, raw=False):
    def asset(filename):
        return (ASSETS / filename).read_text(encoding='utf-8')

    style = asset('inspector.css')
    script = "(() => {\n'use strict';\n" + '\n'.join(
        asset(f) for f in ('index.js', 'detail.js', 'inspector.js')) + '\n})();'
    return Template(asset('page.html')).substitute(style=style, css_hash=_digest(style),
                                                   script=script, js_hash=_digest(script),
                                                   data=_data(package(x, raw=raw)))
