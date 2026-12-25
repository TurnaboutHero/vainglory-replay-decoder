"""Sparse encounter windows on the inspector's immutable recording.

Closing a comparison publishes a new row, never a back-link into an
opening. Source positions are retained separately from projected clocks.
"""
from collections import Counter

from vg.analysis.encounter_windows import EncounterWindows, test
from vg.analysis.launch_evidence import LaunchChecks

ENCOUNTER_GROUPS = (
    'encounter-baseline', 'encounter-unresolved', 'encounter-open', 'encounter-multi', 'encounter-result', 'encounter-held',
    'encounter-review', 'encounter-friendly', 'encounter-unit', 'encounter-unbound',
    'launch-open', 'launch-check', 'launch-scale', 'launch-held', 'launch-review',
)
_COUNTER = {'K': 'kills', 'D': 'deaths', 'A': 'assists'}
_FIELDS = (*_COUNTER.values(), 'items')


def _roles(o):
    keys = {o['subject']}
    keys.update(i['player'] for i in o['inputs'] if i['player'])
    if o['action']['player']:
        keys.add(o['action']['player'])
    return keys


def _state(state, training, seq, players, *, before):
    stats = state.fields.seek(seq, before=before)
    skills = training.seek(seq, before=before)
    rows = {}
    for key in sorted(players):
        data = stats.get(key, {})
        row = {name: data.get(name) for name in _FIELDS}
        row.update(skills=skills['skills'].get(key), skill_profile=skills['rank_profile'],
                   ready=None, used=None)
        rows[key] = row
    return rows


def _marker(book, seq):
    p = book.position(seq)
    return dict(seq=seq, section=p.section, offset=p.offset, tick=p.tick, tie=p.tie,
                record_time=p.record_time, projected_time=p.projected_time)


def _write(book, fields, counter):
    n, player, kind = counter['seq'], counter['player'], counter['kind']
    name = _COUNTER[kind]
    before = fields.seek(n, before=True).get(player, {}).get(name)
    after = fields.seek(n).get(player, {}).get(name)
    delta = None
    if before and after and after['source'] == n and after['visible'] == n:
        delta = after['value'] - before['value']
    return dict(**_marker(book, n), player=player, kind=kind, before=before, after=after,
                write_test=test(1, delta))


def _classes(opening):
    yield 'encounter-open'
    if opening['multiple']:
        yield 'encounter-multi'
    if opening['reasons']:
        yield 'encounter-held'
    if opening['action_test'] == 'false':
        yield 'encounter-review'
    relations = {v['relation'] for v in opening['inputs']}
    relations.add(opening['action']['relation'])
    if relations & {'self', 'ally'}:
        yield 'encounter-friendly'
    if relations & {'unit', 'structure_candidate'}:
        yield 'encounter-unit'
    if relations - {'unit', 'structure_candidate', 'self', 'ally', 'opponent'}:
        yield 'encounter-unbound'


def _baseline(check, events, windows, scores):
    """Reconcile the narrower earlier recipient check only at its own closing row."""
    start = check['opening']
    contact = events[start]['contact']
    opened = windows.get(start, {}).get('opening', {})
    zero = contact['zero']
    source = next((p for i, p in contact['rows'] if i == zero), None)
    relation = next((u['relation'] for u in opened.get('inputs', ()) if u['seq'] == zero), None)
    reference = scores.get(start, {}).get('action', {}).get('source')
    status = 'bound' if source else 'outside_tied' if zero is not None else 'no_usable_boundary'
    return dict(opening=start, status=status, boundary=zero, boundary_relation=relation,
                reasons=opened.get('reasons', []), candidate=source,
                action_test=test(source, reference, blocked=not source),
                k_test=test(source, check['recipients'][0][0], blocked=not source),
                screen_test='unknown', kill_credit=None)


class EncounterIndex:
    def __init__(self, x):
        self.book, self.state, self.training = x.book, x.state, x.training
        self.windows = EncounterWindows(x.scores)
        self.launches = LaunchChecks(x.scores)
        self.events = x.events.rows
        self.baseline = {}
        self.unavailable = self.windows.unavailable
        if self.book.missing or self.book.issues:
            self.unavailable = 'incomplete_framing'
        elif self.book.gaps:
            self.unavailable = 'record_gap'

    def summary(self):
        return dict(unavailable=self.unavailable, windows=self.windows.summary(),
                    baseline=dict(Counter(r['status'] for r in self.baseline.values())),
                    launches=self.launches.summary(), independent_screens=0,
                    clock='record_seconds', server_tick=None, replay_display_seconds=None)

    def observe(self, seq, section, record, scores, combat, context, structures):
        if not self.unavailable:
            for observer in (self.windows, self.launches):
                observer.observe(seq, section, record, scores, combat, context, structures=structures)
            check = self.events.get(seq, {}).get('contact_check')
            if check and check['group'] == 'multi':
                self.baseline[seq] = _baseline(check, self.events, self.windows.rows, scores.rows)

    def indices(self):
        return sorted(self.windows.rows.keys() | self.launches.rows.keys() | self.baseline.keys())

    def groups(self, seq):
        result = set()
        if seq in self.baseline:
            result.add('encounter-baseline')
            if self.baseline[seq]['status'] != 'bound':
                result.add('encounter-unresolved')
        windows = self.windows.rows.get(seq, {})
        if 'opening' in windows:
            result.update(_classes(windows['opening']))
        if 'result' in windows:
            result.add('encounter-result')
            row = windows['result']
            if row['k_test'] == 'false':
                result.add('encounter-review')
            if row['k_test'] == 'withheld' or row['assist_status'] == 'withheld':
                result.add('encounter-held')
        launches = self.launches.rows.get(seq, {})
        if 'launch' in launches:
            result.add('launch-open')
        if 'launch_stops' in launches:
            result.add('launch-held')
        if 'launch_check' in launches:
            result.add('launch-check')
            check = launches['launch_check']
            if check['scale_test'] in ('true', 'false'):
                result.add('launch-scale')
            if check['receiver_test'] == 'withheld':
                result.add('launch-held')
            if 'false' in (check['receiver_test'], check['scale_test']):
                result.add('launch-review')
        return result

    def row(self, seq):
        """Join only prefix state. The requested capture span is not proof of footage."""
        row = dict(self.launches.rows.get(seq, {}))
        if seq in self.baseline:
            row['baseline'] = self.baseline[seq]
        event = self.windows.rows.get(seq, {})
        if 'opening' in event:
            opened = event['opening']
            start = min([seq, *opened['direct'], *(v['seq'] for v in opened['inputs'])])
            t = self.book.position(seq).record_time
            sources = [dict(v, **_marker(self.book, v['seq'])) for v in opened['inputs']]
            row['opening'] = dict(opened, inputs=sources, start=_marker(self.book, start),
                                  before=_state(self.state, self.training, start, _roles(opened), before=True),
                                  capture_record_seconds=[max(0, t - 6), t + 6],
                                  replay_display_seconds=None, applied_damage=None, healing=None,
                                  absorption=None, attack_kind=None, cast=None, coordinates=None)
        if 'result' in event:
            closed = event['result']
            first = closed['opening']
            opened = self.windows.rows[first]['opening']
            writes = [_write(self.book, self.state.fields, c) for c in closed['counters']]
            roles = _roles(opened) | {w['player'] for w in writes}
            through = writes[-1]['seq'] if writes else first
            row['result'] = dict(closed, through=_marker(self.book, through), counters=writes,
                                 after=_state(self.state, self.training, through, roles, before=False))
        return row
