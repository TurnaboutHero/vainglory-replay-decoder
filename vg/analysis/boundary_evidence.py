"""Optional strict-prefix challenges for v10, independent of accepted player state.

Publish each prediction on its own row. The fixed checkpoint runs before
reading the first eligible timestamp. A reply can close a test, never open
a new one or change an earlier forecast.
"""
from collections import Counter, deque

from .boundary_pools import ActionWatch, WINDOW, compare_step, project
from .column_evidence import OFFSETS, adjust
from .column_ledger import ChannelBook
from .launch_evidence import _numeric
from .scale_evidence import _verdict
from .scale_signals import factor
from .score_signals import WIDTHS, word

DELAY, LATEST = .25, .35
BOUNDARY_GROUPS = (
    'boundary-pair', 'boundary-words', 'boundary-adjusted', 'boundary-check',
    'boundary-gain', 'boundary-loss', 'boundary-miss', 'boundary-held',
    'boundary-clock', 'boundary-clock-change', 'boundary-clock-gain', 'boundary-clock-loss',
    'boundary-residual', 'boundary-pool-gain', 'boundary-pool-loss',
    'boundary-alert', 'boundary-follow',
)


class BoundaryChecks:
    def __init__(self, scales):
        self.scales = scales
        self.unavailable = scales.unavailable
        self.columns = ChannelBook()
        self.watch = ActionWatch()
        self.rows = {}
        self.counts = Counter()
        self.waiting = deque()
        self.pending = {}
        self.section = self.stamp = None

    def summary(self):
        return dict(unavailable=self.unavailable, counts=dict(self.counts),
                    clock='record_seconds', checkpoint=[DELAY, LATEST], action_window=WINDOW,
                    pending_alerts=sum(map(len, self.watch.pending.values())),
                    offsets=list(OFFSETS), independent_screens=0, effect=None, shield=None,
                    applied_damage=None, applied_healing=None, kill_credit=None)

    def groups(self, seq):
        r = self.rows.get(seq, {})
        checks = r.get('anchor', {}).get('check', {})
        out = set()
        if r.get('write', {}).get('request') is not None:
            out.add('boundary-pair')
        if checks.get('pair') is not None or checks.get('lanes'):
            out.add('boundary-words')
        if ('held' in r or checks.get('status') in ('multiple', 'unsupported', 'unexplained_change')
                or checks.get('rate_test') == 'false' or any(not z['equal'] for z in checks.get('lanes', []))
                or not checks.get('companion_equal', True) or not checks.get('level_equal', True)):
            out.add('boundary-held')
        opening = r.get('opening', {})
        if opening.get('expected') is not None:
            out.add('boundary-adjusted')
        if (opening.get('pool') or {}).get('alert'):
            out.add('boundary-alert')
        if (opening.get('pool_hold') or
                (opening.get('columns') or {}).get('status') in ('unsupported', 'prior_tie', 'no_prior_step')):
            out.add('boundary-held')
        if 'follow' in r:
            out.add('boundary-follow')
        if 'checkpoints' in r:
            out.add('boundary-clock')
        if 'result' in r:
            check = r['result']
            out.add('boundary-check')
            if check['change'] in ('gain', 'loss', 'miss'):
                out.add('boundary-' + check['change'])
            if check['fixed_changed']:
                out.add('boundary-clock-change')
            clock = _verdict(check['baseline'], check['fixed_test'])
            if clock in ('gain', 'loss'):
                out.add('boundary-clock-' + clock)
            if 'withheld' in (check['input_test'], check['fixed_test']):
                out.add('boundary-held')
            pool = check['pool']
            if pool and pool['bucket'] != 'linear':
                out.add('boundary-residual')
            if pool and 'scalar' in pool and pool['scalar'] != pool['full']:
                out.add('boundary-pool-gain' if pool['full'] else 'boundary-pool-loss')
        return out

    def _follow(self, seq, entries):
        if entries:
            self.rows.setdefault(seq, {}).setdefault('follow', []).extend(entries)
            self.counts.update('follow.' + r['test'] for r in entries)
            if any(r['test'] == 'true' for r in entries):
                self.counts['distinct_actions'] += 1

    def before(self, seq, section, stamp):
        """At most once per timestamp, before consuming its first record."""
        if self.unavailable:
            return
        if section != self.section:
            if self.stamp is not None:
                self._follow(seq, self.watch.close(self.stamp))
            self.columns.begin(section)
            self.pending.clear()
            self.waiting.clear()
            self.section = section
        self.stamp = stamp
        self._follow(seq, self.watch.expire(stamp))
        while self.waiting and self.waiting[0][0] + DELAY <= stamp:
            t, n = self.waiting.popleft()
            if n not in self.pending or stamp - t > LATEST:
                continue
            origin = self.scales.launches[n]['launch']['source_spawn']
            current = self.scales.markers.before_next_tick(origin, stamp)
            old = self.scales.rows[n]['opening']
            a, b = factor(old['source']), factor(current)
            expected = old['expected'] * (b / a) if b else None
            row = dict(opening=n, marker=current['marker'], state=current['state'], reason=current['reason'],
                       expected=expected, changed=b is not None and a != b)
            self.rows.setdefault(seq, {}).setdefault('checkpoints', []).append(row)
            self.pending[n] = seq, stamp, row
            self.counts['issued'] += 1

    def _opening(self, n, stamp, proposal, reference, combat):
        magnitude = reference['expected']
        if magnitude is None:
            return
        self.counts['opened'] += 1
        book = self.scales.book
        spawn = proposal['receiver_spawn']
        target = word(book.record(spawn).payload, 8)[0]
        columns = expected = pool = None
        if proposal['receiver_player']:
            previous = book.position(reference['prior_input']).record_time
            columns = self.columns.change(target, spawn, previous, stamp)
            if columns['status'] == 'changed':
                expected = adjust(magnitude, proposal['scalar'], factor(reference['source']), columns['delta'])
                if expected is not None:
                    self.counts['adjusted'] += 1
        state = combat.current(target, spawn)
        hold = None
        if not state:
            hold = ('unsupported_snapshot' if combat.rows.get(spawn, {}).get('review') == 'hero_values'
                    else 'no_prior_pool')
        elif book.position(state[0]).record_time >= stamp:
            hold = 'time_tie'
        else:
            pool = project(*state, magnitude)
            if not pool:
                hold = 'arithmetic'
            if pool and pool['alert']:
                self.counts['alerts'] += 1
                self.watch.add(target, spawn, n, stamp)
        if hold:
            self.counts['pool_hold.' + hold] += 1
        self.rows.setdefault(n, {})['opening'] = dict(columns=columns, expected=expected,
                                                       pool=pool, pool_hold=hold)
        self.waiting.append((stamp, n))
        self.pending[n] = None

    def _reply(self, seq, stamp, original, response):
        n = original['opening']
        issued = self.pending.pop(n, None)
        proposed = self.rows.get(n, {}).get('opening', {})
        right, value = original['direction'], response['operand']
        baseline = original['test']
        amount = proposed.get('expected')
        adjusted = _numeric(amount, value, right) if amount is not None else 'unknown'
        change = _verdict(baseline, adjusted) if amount is not None else 'unknown'
        checkpoint, fixed, changed = None, 'unknown', False
        if issued:
            checkpoint, when, clock = issued
            changed = clock['changed']
            fixed = ('withheld' if when >= stamp or clock['expected'] is None
                     else _numeric(clock['expected'], value, right))
            self.counts['fixed.' + fixed] += 1
        pool = None
        if right == 'true':
            pool = compare_step(proposed.get('pool'), original['step'], value)
            if pool and baseline == 'true':
                self.counts['matched.' + pool['bucket']] += 1
        entry = dict(opening=n, baseline=baseline, input_test=adjusted, change=change,
                     checkpoint=checkpoint, fixed_test=fixed, fixed_changed=changed, pool=pool)
        self.rows.setdefault(seq, {})['result'] = entry
        self.counts['input.' + change] += 1

    def observe(self, seq, record, scores, combat):
        if self.unavailable:
            return
        op, p, stamp = record.opcode, record.payload, record.timestamp
        words = self.columns.observe(seq, record, scores.book)
        if words:
            self.rows.setdefault(seq, {}).update(words)
            check = words.get('anchor', {}).get('check', {})
            if check.get('pair') is not None:
                self.counts['paired.' + check['rate_test']] += 1
        if op in (0x03f2, 0x03f3, 0x040b, 0x0430, 0x0432):
            if len(p) not in WIDTHS[op]:
                self._follow(seq, self.watch.close(stamp))
            else:
                actor = word(p, 8 if op in (0x03f2, 0x03f3) else 0)[0]
                reason = 'action' if op == 0x0430 else 'end'
                self._follow(seq, self.watch.resolve(actor, stamp, reason))
        launch = self.scales.launches.get(seq)
        if not launch:
            return
        for stop in launch.get('launch_stops', ()):
            self.pending.pop(stop['opening'], None)
        if 'launch' in launch:
            self._opening(seq, stamp, launch['launch'], self.scales.rows[seq]['opening'], combat)
        if 'launch_check' in launch:
            self._reply(seq, stamp, self.scales.rows[seq]['check'], launch['launch_check'])
