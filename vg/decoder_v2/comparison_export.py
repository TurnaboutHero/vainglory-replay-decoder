"""Flat comparison tables and a deterministic, fully local report archive."""

import csv
import hashlib
import io
import json
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from .comparison_stats import METRICS


def _json(value):
    if value is not None:
        return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


def _cell(value):
    if isinstance(value, str) and (value.startswith(('\t', '\r', '\n')) or
                                   value.lstrip().startswith(('=', '+', '-', '@'))):
        return "'" + value
    return value


def _table(headings, rows):
    text = io.StringIO(newline='')
    text.write('\ufeff')
    writer = csv.writer(text, lineterminator='\r\n')
    writer.writerow(headings)
    for row in rows:
        writer.writerow(map(_cell, row))
    return text.getvalue()


def _stratum(source):
    return [source[k] for k in ('size', 'mode', 'stage', 'version')]


def _stamp(source):
    return [source[k] for k in ('tick', 'record_time', 'projected_game_time')]


def _groups(data):
    for c in data['cohorts']:
        for dim, groups in c['groups'].items():
            for g in groups:
                yield [*_stratum(c), dim, g['value'], g['n'], g['games']], g


def _summary(data):
    for head, g in _groups(data):
        w = g['results']
        for k, field in g['metrics'].items():
            yield [*head, k, field['n'], field['missing'], g['comparable'][k], field['mean'], field['median'],
                   w['known'], w['missing'], w['wins'] if w['known'] else None, w['rate']]


def _builds(data, items):
    for head, g in _groups(data):
        inv = g['inventory']
        prefix = [*head, inv['known'], inv['missing'], inv['unconfirmed_hold']]
        if items:
            for item in inv['items']:
                yield [*prefix, item['definition_id'], item['name'], item['holders'], item['slots']]
        else:
            for variant in inv['configurations']:
                yield [*prefix, variant['n'], _json(variant['items'])]


def _rows(data):
    for g in data['games']:
        for field in ('players', 'teams'):
            for row in g[field]:
                yield [*_stratum(g), g['id'], *_stamp(g['at']), g['requested_game_time'],
                       g['status'], g['clock'], g['gaps'], g['winner'], g['winner_basis'], row['team'],
                       row.get('key'), row.get('hero'), row.get('position'), row.get('role'),
                       *[row['metrics'][k] for k in METRICS], _json(row['screen_fields']),
                       _json(row['items']), row['unconfirmed_hold'] if row['items'] is not None else None,
                       _json(row.get('marks'))]


def _changes(data):
    for g in data['games']:
        for p in g['players']:
            points = {pt['tick']: pt for pt in p['points']}
            for change in p['changes']:
                yield [*_stratum(g), g['id'], p['team'], p['key'], p['hero'],
                       *_stamp(points[change['tick']]), *_stamp(points[change['held_tick']]),
                       _json(change['difference'])]


def csv_tables(data):
    """Blanks are unavailable. Arrays preserve multiplicity and quantities."""
    strata = ['size', 'mode', 'stage', 'version']
    group = [*strata, 'dimension', 'value', 'observations', 'recordings']
    inventory = [*group, 'inventory_known', 'inventory_missing', 'hold_unconfirmed']
    stamp = ['tick', 'record_seconds', 'projected_game_seconds']
    audit = ['id', 'status', 'reason', 'copy_of']
    return {
        'summary.csv': _table([*group, 'metric', 'n', 'missing', 'comparable', 'mean', 'median',
                               'results_known', 'results_missing', 'wins', 'win_rate'], _summary(data)),
        'items.csv': _table([*inventory, 'definition_id', 'item', 'holders', 'slots'], _builds(data, True)),
        'builds.csv': _table([*inventory, 'count', 'configuration_json'], _builds(data, False)),
        'observations.csv': _table([*strata, 'id', *stamp, 'requested_game_seconds', 'status', 'clock',
                                    'long_gaps', 'winning_side', 'winner_basis', 'team', 'player', 'hero',
                                    'position', 'role', *METRICS, 'screen_fields_json', 'inventory_json',
                                    'hold_unconfirmed', 'marks_json'], _rows(data)),
        'changes.csv': _table([*strata, 'id', 'team', 'player', 'hero', *stamp, *['held_' + k for k in stamp],
                               'observed_difference_json'], _changes(data)),
        'inputs.csv': _table(audit, ([r.get(k) for k in audit] for r in data['inputs'])),
    }


def render_export(data, pages, fmt):
    from .comparison_view import render_comparison

    if fmt == 'html':
        return render_comparison(data)
    if fmt == 'json':
        return _json(data) + '\n'
    if fmt == 'csv':
        return csv_tables(data)['summary.csv']
    if fmt != 'zip' or set(pages) != {g['id'] for g in data['games']}:
        raise ValueError('incomplete comparison archive')
    body = io.BytesIO()
    with ZipFile(body, 'w') as archive:
        sums = []

        def add(name, value):
            raw = value.encode('utf-8')
            archive.writestr(ZipInfo(name), raw, compress_type=ZIP_DEFLATED)
            sums.append(hashlib.sha256(raw).hexdigest() + '  ' + name + '\n')

        add('index.html', render_comparison(data, linked=True))
        add('data.json', render_export(data, {}, 'json'))
        for path, csv_data in csv_tables(data).items():
            add(path, csv_data)
        for key, page in pages.items():
            add('matches/' + key + '.html', page)
        add('SHA256SUMS.txt', ''.join(sums))
    return body.getvalue()
