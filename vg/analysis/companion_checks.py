"""Keep paired denominators and source-slot shadows separate from model state."""
from collections import Counter, defaultdict

from vg.analysis.companion_windows import MODELS
from vg.analysis.impact_accounting import Accumulator, Withheld
from vg.core.native_gold import _float32 as f32


def _empty_group():
    return dict(sample=0, cut=0, missing=0, opposing=0, separated=0, residual_exact=0,
                contrasts={name: dict(both=0, residual_only=0, rival_only=0, neither=0, different=0)
                           for name in MODELS if name != 'residual4'})


def _outcome(left, right, a, b):
    if left:
        return 'both' if right else a
    return b if right else 'neither'


class Comparisons:
    """A window and a withdrawal are distinct units with different right edges."""

    def __init__(self, details):
        self.groups = {name: _empty_group() for name in ('exposed', 'control', 'other')}
        self.direct = {n: dict(status=Counter(), partial=Counter(), untouched=Counter(), zero=Counter())
                       for n in ('4', '5')}
        self.windows = [] if details else None

    def add(self, result):
        if self.windows is not None:
            self.windows.append(result)
        group = self.groups[result['group']]
        group[result['gate']] += 1
        group['opposing'] += result['opposing']
        group['separated'] += result['separated']
        for entry in result['openings']:
            lane = self.direct[str(entry['lane'])]
            lane['status'][entry['status']] += 1
            if entry['status'] == 'withdrawal':
                outcome = _outcome(entry['ordered_equal'], entry['head_equal'], 'ordered_only', 'head_only')
                lane[entry['band']][outcome] += 1
        if result['gate'] != 'sample':
            return
        left = 'residual4' in result['exact']
        group['residual_exact'] += left
        for name, counts in group['contrasts'].items():
            right = name in result['exact']
            counts[_outcome(left, right, 'residual_only', 'rival_only')] += 1
            counts['different'] += name in result['differs']


class SourceControls:
    """Leave every untestable contribution intact in both counterfactual sums."""

    def __init__(self, details):
        self.counts = Counter()
        self.pairs = [] if details else None
        self.accounts = {name: defaultdict(Accumulator) for name in ('net_pair', 'omit_flat')}
        self.changed = defaultdict(Counter)

    def finish_group(self, inputs, writes, cut, censored):
        # Process in global record order, even when sources are interleaved or
        # a later row is needed to reject an apparent two-write pair.
        for seq, src, dst, ch, mag, flat in inputs:
            net = mag
            rows = writes[dst]
            if flat is None:
                status = 'unmodeled'
            elif censored or dst in cut:
                status = 'censored'
            elif len(rows) == 1:
                status = 'alone'
            elif len(rows) == 2 and rows[0][0] == seq and rows[1][1] == src and rows[1][2] > 0:
                status = 'paired'
                net = max(0., f32(mag - rows[1][2]))
                if self.pairs is not None:
                    self.pairs.append(dict(negative=seq, positive=rows[1][0], receiver=dst, source=src))
            else:
                status = 'ambiguous'
            self.counts[status] += 1
            for name, value in (('omit_flat', 0. if flat else mag), ('net_pair', net)):
                account = self.accounts[name][src]
                self.changed[src][name] += value != mag
                if value:
                    account.add(seq, ch, value)

    def summaries(self, source):
        if self.counts.total() != source['counts']['included']:
            raise Withheld('source_coverage')
        for row in source['players']:
            if row['inputs']:
                key = row['player']
                out = dict(player=key, inputs=row['inputs'], original_exact=row['exact'])
                for name, accounts in self.accounts.items():
                    other = accounts[key].compare(row['observed'])
                    out[name] = dict(changed=self.changed[key][name], exact=other['exact'],
                                     different=other['expected'] != row['expected'])
                yield out
