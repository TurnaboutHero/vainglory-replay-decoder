"""Resolve the complete local collection before displaying, searching or counting any subset."""

from collections import Counter, defaultdict
from dataclasses import dataclass
import json

from .comparison_inputs import _Candidate, _resolved
from .history_contract import VERSION, validate_index
from .history_export import HistoryExport
from .history_storage import SCHEMA, check_snapshot, normalized, projection, unpack, validate_game


@dataclass
class Catalog:
    inputs: list
    counts: dict
    selected: dict  # internal recording row -> current export alias


def _only_unfinished_prefixes(db, group, candidates):
    """An excluded prefix supplies no fields and cannot certify the longer recording."""
    eligible = [key for key in group if key in candidates]
    if len(eligible) != 1:
        return False
    selected, = eligible
    if candidates[selected].game['stage'] != 'recorded':
        return False

    def sections(key):
        check_snapshot(db, key)
        rows = db.execute('SELECT number,bytes,sha256 FROM sections WHERE recording_id=? ORDER BY number',
                          (key,)).fetchall()
        if not rows or any(row[0] != i for i, row in enumerate(rows)):
            raise ValueError('inconsistent_sections')
        return rows

    longer = sections(selected)
    for key in group:
        if key == selected:
            continue
        state = db.execute('SELECT reason,annotation FROM recordings WHERE id=?', (key,)).fetchone()
        if state != ('missing_end', None):
            return False
        earlier = sections(key)
        if len(earlier) >= len(longer) or earlier != longer[:len(earlier)]:
            return False
    return True


def _unresolved(db, candidates):
    # A continued family can have a new tail, name and observation signature.
    # A shared first section or reused location is a review flag, not a match ID.
    # Never drop an independently paired endpoint solely for an unreviewed copy.
    groups = defaultdict(list)
    for key, digest in db.execute('SELECT recording_id,sha256 FROM sections WHERE number=0'):
        groups['first', digest].append(key)
    for key, digest in db.execute('SELECT recording_id,locator_sha256 FROM sightings'):
        groups['location', digest].append(key)
    pending = set()
    for (kind, _), group in groups.items():
        if len(group) < 2:
            continue
        # Immutable watcher snapshots can accumulate while a copy finishes.
        # A reused location still requires review, even for identical prefixes.
        if kind == 'first' and _only_unfinished_prefixes(db, group, candidates):
            continue
        reviewed = []
        for key in group:
            if key in candidates:
                if candidates[key].annotation.get('screen_sha256'):
                    reviewed.append(key)
                else:
                    pending.add(key)
        if len(reviewed) > 1:
            keys = [{pair for pair in candidates[k].keys() if pair[0] != 'observations'} for k in reviewed]
            if not set.intersection(*keys):
                pending.update(reviewed)
    return pending


def catalog(db, *, stable_ties=False):
    audit, candidates = [], {}
    disputed = {r[0] for r in db.execute(
        'SELECT screen FROM annotations GROUP BY screen HAVING count(DISTINCT side)>1')}
    for n, (key, reason, raw) in enumerate(db.execute(
            'SELECT id,reason,descriptor FROM recordings ORDER BY id'), 1):
        row = dict(id=f'M{n:03d}', status='excluded', reason=reason)
        audit.append(row)
        if reason is None:
            data = json.loads(raw)
            evidence = data['evidence']
            game = dict(id=row['id'], **data['values'])
            candidates[key] = _Candidate(row, game, bytes.fromhex(data['signature']), evidence, None,
                                         evidence.get('screen_sha256') in disputed)
    if stable_ties:
        # The analytics view must not change its representative with import
        # order. Keep the original history numbering for navigation.
        order = db.execute('SELECT id FROM recordings ORDER BY scope')
        candidates = {k: candidates[k] for k, in order if k in candidates}
    pending = _unresolved(db, candidates)
    # Apply the same transitive deduplication and conflict gate as comparison.
    # Run it before filtering, so even a pending row can withhold a disputed side.
    chosen = list(_resolved(list(candidates.values())))
    if pending:
        # Re-elect among the remaining eligible copies. A duplicate must never
        # point at a representative which the overlap check has just withheld.
        eligible = []
        for key, candidate in candidates.items():
            if candidate.audit['reason'] == 'conflicting_observations':
                continue
            candidate.audit.pop('copy_of', None)
            if key in pending:
                candidate.audit.update(status='excluded', reason='unresolved_overlap')
            else:
                eligible.append(candidate)
        chosen = list(_resolved(eligible))
    selected_ids = {c.game['id'] for c in chosen}
    selected = {key: c.game['id'] for key, c in candidates.items() if c.game['id'] in selected_ids}
    if stable_ties:
        selected = dict(sorted(selected.items()))
    statuses = Counter(row['status'] for row in audit)
    unused = db.execute('SELECT count(*) FROM annotations a WHERE NOT EXISTS '
                        '(SELECT 1 FROM recordings r WHERE r.scope=a.scope)').fetchone()[0]
    counts = dict(total=len(audit), included=len(selected), partial=statuses['partial'],
                  duplicate=statuses['duplicate'], excluded=statuses['excluded'], unselected_annotations=unused)
    return Catalog(audit, counts, selected)


def _endpoint(db, key, alias, private):
    raw, stored_private = db.execute('SELECT endpoint,private_names FROM recordings WHERE id=?', (key,)).fetchone()
    endpoint = json.loads(raw)
    endpoint.pop('id', None)
    game = dict(id=alias, **endpoint)
    validate_game(game, stored_private)
    if not private:
        for player in game['players']:
            player['display_name'] = None
    return game


def _view(db, key, game):
    row = db.execute('SELECT sha256,size,compressed FROM timelines WHERE recording_id=?', (key,)).fetchone()
    if row is None:
        raise ValueError('missing_timeline')
    doc = unpack(*row)
    ticks = doc['clock']['ticks']
    at = game['at']

    def profiles(obj):
        return [(p['key'], p['team'], p['hero']) for p in obj['players']]

    if (doc['schema_version'] != 'decoder_v2.match_timeline.v1' or profiles(doc) != profiles(game)
            or len(ticks) != at['tick'] + 1 or ticks[-1][1:] != [at['record_time'], at['projected_game_time']]
            or doc['winner'] is not None or doc['duration_seconds'] is not None
            or any(not 0 <= c['tick'] < len(ticks) for rows in ('changes', 'team_series') for c in doc[rows])):
        raise ValueError('inconsistent_timeline')
    for player in game['players']:
        for mark in player['moments']:
            if ticks[mark['tick']][1:] != [mark['record_time'], mark['projected_game_time']]:
                raise ValueError('inconsistent_moment')
    return doc


def index(db, *, private_names=False, on_match=None):
    for key, in db.execute('SELECT id FROM recordings'):
        check_snapshot(db, key)
    result = catalog(db)
    games = []
    for key, alias in result.selected.items():
        game = _endpoint(db, key, alias, private_names)
        if on_match is not None:
            on_match(alias, _view(db, key, game))
        games.append(game)
    data = dict(schema_version=VERSION, name_mode='private' if private_names else 'aliases',
                counts=result.counts, inputs=result.inputs, games=games)
    validate_index(data)
    return data


def export(db, fmt, *, private_names=False):
    writer = HistoryExport(fmt)
    return writer.finish(index(db, private_names=private_names, on_match=None if fmt == 'json' else writer.add))


def search(db, query):
    """Bound, literal Unicode search. Return only the currently eligible recording slots."""
    term = normalized(query)
    if not term:
        raise ValueError('empty_query')
    selected = catalog(db).selected
    output = []
    for key, i, team, tick in db.execute(
            "SELECT p.recording_id,p.roster_ordinal,p.team,o.tick FROM participants p "
            "JOIN observations o ON o.recording_id=p.recording_id AND o.subject='game' AND o.field='at' "
            "WHERE instr(CASE WHEN p.display_name IS NULL THEN 'p'||p.roster_ordinal ELSE p.normalized END,?)>0 "
            "ORDER BY p.recording_id,p.roster_ordinal", (term,)):
        if key in selected:
            output.append(dict(id=selected[key], player=f'P{i}', team=team, tick=tick))
    return output


def summary(db):
    result = catalog(db)
    coverage, stages, sizes = defaultdict(Counter), Counter(), Counter()
    for key in result.selected:
        game = _endpoint(db, key, result.selected[key], False)
        stages[game['stage']] += 1
        sizes[f"{game['size']}v{game['size']}"] += 1
        for subject, field, grade in db.execute(
                'SELECT subject,field,grade FROM observations WHERE recording_id=?', (key,)):
            metric = coverage[f'{subject}.{field}']
            metric.setdefault('missing', 0)
            metric['total'] += 1
            metric[grade] += 1
            metric['available'] += int(grade != 'missing')
    return dict(schema_version=SCHEMA, unit='recording', counts=result.counts, unique_match_count=None,
                screen_paired=stages['final'] + stages['mid'], decoder_only=stages['recorded'],
                sightings=db.execute('SELECT count(*) FROM sightings').fetchone()[0],
                sections=db.execute('SELECT count(*) FROM sections').fetchone()[0],
                reasons=Counter(r['reason'] for r in result.inputs if r['reason']),
                selected_by_stage=stages, selected_by_size=sizes, coverage=dict(sorted(coverage.items())))


def verify(db, *, source_scope=None):
    """Check local consistency. No score or result is certified by a successful check."""
    if db.execute('PRAGMA quick_check').fetchall() != [('ok',)] or db.execute('PRAGMA foreign_key_check').fetchone():
        raise ValueError('integrity_failure')
    for key, reason, descriptor in db.execute('SELECT id,reason,descriptor FROM recordings'):
        n, lo, hi = db.execute('SELECT count(*),min(number),max(number) FROM sections WHERE recording_id=?',
                               (key,)).fetchone()
        if not n or lo != 0 or hi != n - 1:
            raise ValueError('inconsistent_sections')
        expected = ([], [])
        if reason is None:
            game = _endpoint(db, key, 'M001', True)
            _view(db, key, game)
            expected = projection(key, game, json.loads(descriptor))
        elif db.execute('SELECT 1 FROM timelines WHERE recording_id=?', (key,)).fetchone():
            raise ValueError('unexpected_timeline')
        for table, rows in zip(('participants', 'observations'), expected, strict=True):
            actual = db.execute(f'SELECT * FROM {table} WHERE recording_id=?', (key,)).fetchall()
            if sorted(rows) != sorted(actual):
                raise ValueError('inconsistent_projection')
    report = index(db)
    result = dict(verified=True, counts=report['counts'])
    if source_scope is not None:
        # Use the same order and snapshot as catalog(), including withheld inputs.
        scopes = db.execute('SELECT scope FROM recordings ORDER BY id')
        row, = [r for (s,), r in zip(scopes, report['inputs'], strict=True) if s == source_scope]
        result['recording'] = row
    return result
