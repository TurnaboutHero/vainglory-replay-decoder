"""Optional, sparse event comparisons. A witness is not a confirmed game event."""
from .event_contacts import Contacts
from .event_endpoints import Endpoints
from .event_relay import Relays
from .event_returns import Returns
from .event_sides import SideCounters


EVENT_GROUPS = (
    'contact-multi', 'contact-check', 'contact-change', 'relay-root', 'relay-chain',
    'relay-check', 'relay-control', 'same-side', 'return-pair', 'return-vector', 'return-health',
    'health-window', 'credit-window', 'pool-window', 'side-check', 'event-review', 'event-held',
)


def groups(row):
    """One definition for CLI selection and the offline HTML directory."""
    result = set()
    if row.get('contact', {}).get('multiple'):
        result.add('contact-multi')
    if 'contact_check' in row:
        result.add('contact-check')
        tested = row['contact_check']['equal']
        if tested['through'] is None:
            result.add('event-held')
        elif tested['all'] != tested['through']:
            result.add('contact-change')
        if not tested['all'] or tested['through'] is False:
            result.add('event-review')
    if 'contact_hold' in row or 'relay_stops' in row:
        result.add('event-held')
    if 'relay' in row:
        relay = row['relay']
        result.add({'relay': 'relay-chain', 'direct': 'relay-root', 'control': 'relay-control'}[relay['kind']])
        if relay['previous'] and not relay['previous']['equal']:
            result.add('event-review')
    for check in row.get('relay_checks', ()):
        if check['kind'] == 'control':
            result.add('relay-control')
        else:
            result.add('relay-check')
            if not check['equal']:
                result.add('event-review')
    if any(item['kind'] == 'control' for item in row.get('relay_stops', ())):
        result.add('relay-control')
    if 'same_side' in row:
        result.add('same-side')
    if 'side_stops' in row or 'side_blocked' in row:
        result.add('event-held')
    if 'side_checks' in row:
        result.add('side-check')
        if any(test['same'] or test['code'] == 10 for test in row['side_checks']):
            result.add('event-review')
    if 'pool_windows' in row:
        result.add('pool-window')
        if any(not test['equal'] or test['unchanged'] for test in row['pool_windows']):
            result.add('event-review')
    if 'return_vector' in row:
        result.add('return-vector')
        vector = row['return_vector']
        if vector['equal'] is not None:
            result.add('return-pair')
            if not vector['equal']:
                result.add('event-review')
        elif vector['status'] == 'held' or vector['code'] == '0432':
            result.add('event-held')
    if 'return_check' in row:
        result.add('return-health')
    for name in ('health_window', 'credit_window'):
        if name in row:
            result.add(name.replace('_', '-'))
            if not row[name]['equal'] or row[name]['omitted_equal']:
                result.add('event-review')
    return result


class EventEvidence:
    """Read the v4 and v7 observers without changing any of their outputs."""

    def __init__(self, scores):
        self.unavailable = scores.unavailable or ('unsupported_roster' if scores.book.limit is None else None)
        self.rows = {}
        self.sides = SideCounters()
        self.parts = dict(contacts=Contacts(), relays=Relays(), returns=Returns(), endpoints=Endpoints())

    def observe(self, seq, section, record, scores, combat, context, *, gap):
        if self.unavailable:
            return
        for observer in self.parts.values():
            observer.observe(seq, section, record, scores, combat, context, gap=gap)
            fragment = observer.rows.pop(seq, None)
            if fragment:
                self.rows.setdefault(seq, {}).update(fragment)
        row = self.rows.get(seq, {})
        self.sides.observe(seq, section, record, scores, row, gap=gap)
        if row:
            self.rows[seq] = row

    def summary(self):
        return dict(scope='ordered_local_evidence', unavailable=self.unavailable,
                    records=len(self.rows), confirmed_events=None, applied_damage=None,
                    healing=None, kill_credit=None, awarded_gold=None, position=None,
                    sides=self.sides.summary(), **{key: value.summary() for key, value in self.parts.items()})

    def groups(self, seq):
        return groups(self.rows[seq]) if seq in self.rows else set()
