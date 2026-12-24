"""Deterministic local exports. Inputs, digests and free-form notes stay private."""

import hashlib
import io
from pathlib import Path
from string import Template
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from .comparison_export import _json, _table
from .comparison_stats import _prefix
from .timeline_view import _data, _digest, render_timeline


def _asset(name):
    return (Path(__file__).with_name('evidence_assets') / name).read_text(encoding='utf-8')


def _page(data, linked):
    css, script = _asset('style.css'), _asset('viewer.js')
    return Template(_asset('page.html')).substitute(
        css=css, script=script, style_hash=_digest(css), script_hash=_digest(script),
        data=_data(data), linked='yes' if linked else 'no')


def label_page():
    """A blank transcription aid with no report data, storage or network access."""
    css, script = _asset('style.css') + _asset('label.css'), _asset('label.js')
    return Template(_asset('label.html')).substitute(
        css=css, script=script, style_hash=_digest(css), script_hash=_digest(script))


def detail_page(doc, obs):
    """Link to the reviewed tick without exposing changes beyond a mid-game observation."""
    prefix = _prefix(doc, obs)
    if obs['stage'] == 'mid':
        ticks = prefix['clock']['ticks']
        prefix['clock']['projection_reversals'] = sum(a[2] > b[2] for a, b in zip(ticks, ticks[1:]))
        prefix['changes'] = [r for r in prefix['changes'] if r['kind'] != 'end_request']
        prefix['end_request'] = dict(status='unavailable', boundary=None)
        prefix['coverage'] = dict(doc['coverage'], last_game_time=ticks[-1][2],
                                  last_section=ticks[-1][0], section_count=ticks[-1][0] + 1)
    return render_timeline(prefix, include_growth=True, linked_player=True)


def _screens(data):
    for g in data['games']:
        h, t = g['screen'], g['at']
        end, display, scenario = g['request'] or {}, g['display'] or {}, g['conditional'] or {}
        yield [g['id'], g['size'], g['stage'], g['recording'], g['clock'], g['gaps'],
               t['tick'], t['record_time'], t['projected_game_time'], h['banner'], h['playback'],
               h['display_seconds'], _json(h['team_kills']), _json(h['outer_icons']),
               g['team_by_side']['blue'], g['team_by_side']['orange'], g['documented_team'],
               end.get('team'), g['side_check'], end.get('reason_code'), end.get('record_time'),
               end.get('following_same_time'), end.get('following_later_time'),
               display.get('seconds'), display.get('delta'), display.get('status'), h['assumed_speed'],
               scenario.get('seconds'), scenario.get('status'), len(g['windows']),
               *(g['status'][k] for k in _FIELDS)]


_FIELDS = ('kill', 'objective', 'ending', 'winner_side', 'end_cue', 'exact_end', 'server_result')


def _csv(data):
    return _table(['match', 'team_size', 'stage', 'recording', 'clock', 'gaps', 'tick', 'record_seconds',
                   'projected_game_seconds', 'banner', 'playback', 'display_seconds', 'team_kills_blue_orange',
                   'outer_icons_blue_orange', 'blue_team', 'orange_team', 'documented_team',
                   'request_team', 'side_check', 'reason_code', 'request_record_seconds',
                   'following_same_time', 'following_later_time', 'eof_whole_seconds', 'display_minus_eof',
                   'clock_check', 'assumed_speed', 'conditional_seconds', 'conditional_check',
                   'counter_windows', *_FIELDS], _screens(data))


def _windows(data):
    for g in data['games']:
        for w in g['windows']:
            for c in w['changes']:
                yield [g['id'], w['tick'], w['record_time'], w['projected_game_time'], w['pattern'],
                       c['player'], c['team'], c['field'], c['before'], c['after'], c['status']]


def _labels(data):
    for g in data['games']:
        for e in g['events']:
            yield [g['id'], e['kind'], e['status'], e.get('reason'), _json(e.get('seconds')),
                   _json(e.get('ticks')), e.get('alignment'), e.get('counter_check'),
                   e.get('killer'), e.get('victim'), _json(e.get('before')), _json(e.get('after')),
                   e.get('target'), e.get('transition'), e.get('credited_team'), e.get('cue')]


def render_review(data, fmt, pages=None):
    if fmt == 'html':
        return _page(data, False)
    if fmt == 'json':
        return _json(data) + '\n'
    if fmt == 'csv':
        return _csv(data)
    if fmt != 'zip' or pages is None or set(pages) != {g['id'] for g in data['games']}:
        raise ValueError('incomplete_review')
    buf = io.BytesIO()
    with ZipFile(buf, 'w') as archive:
        sums = []

        def add(name, content):
            raw = content.encode('utf-8')
            archive.writestr(ZipInfo(name), raw, compress_type=ZIP_DEFLATED)
            sums.append(hashlib.sha256(raw).hexdigest() + '  ' + name + '\n')

        add('index.html', _page(data, True))
        add('labels.html', label_page())
        add('evidence.json', render_review(data, 'json'))
        add('screens.csv', _csv(data))
        add('counters.csv', _table(['match', 'tick', 'record_seconds', 'projected_game_seconds',
                                    'pattern', 'player', 'team', 'field', 'before', 'after', 'status'],
                                   _windows(data)))
        add('labels.csv', _table(['match', 'kind', 'status', 'reason', 'display_seconds', 'ticks',
                                  'alignment', 'counter_check', 'killer', 'victim', 'before', 'after',
                                  'target', 'transition', 'credited_team', 'ending_cue'], _labels(data)))
        fields = ('id', 'status', 'reason', 'copy_of')
        add('inputs.csv', _table(fields, ([r.get(k) for k in fields] for r in data['inputs'])))
        for key in sorted(pages):
            add('matches/' + key + '.html', pages[key])
        add('SHA256SUMS.txt', ''.join(sums))
    return buf.getvalue()
