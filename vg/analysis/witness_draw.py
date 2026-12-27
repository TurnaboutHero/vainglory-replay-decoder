"""Freeze a private screen-review frame before reading any event outcomes.

Callers supply only structurally admitted recordings. Hashes are local
selection keys, never public IDs. One sorted roster family is one draw unit,
not proof of a unique match. A terminal request need not be a final screen.
"""
from collections import Counter, defaultdict
from dataclasses import dataclass
from hashlib import sha256


@dataclass(frozen=True, slots=True, repr=False)
class Candidate:
    digest: bytes
    family: bytes
    prefix: bytes
    players: int
    mode: str
    end_requests: int


@dataclass(frozen=True, slots=True, repr=False)
class Pick:
    code: str
    candidate: Candidate


@dataclass(slots=True, repr=False)
class Draw:
    picks: tuple[Pick, ...]
    counts: dict
    shortfall: dict

    def summary(self):
        return dict(counts=dict(self.counts), shortfall=dict(self.shortfall),
                    labels=[dict(code=p.code, players=p.candidate.players) for p in self.picks])


def _key(x):
    if type(x) is not bytes or len(x) != 32:
        raise ValueError('expected a 32-byte local key')
    return x


def _eligible(rows, guarded_families, guarded_prefixes):
    """One representative per permitted family, before selecting any screen."""
    blocked = {_key(v) for v in guarded_families}
    protected = {_key(v) for v in guarded_prefixes}
    unique = {}
    prefixes = defaultdict(list)
    stats = Counter()
    for row in rows:
        stats['input'] += 1
        key = _key(row.digest)
        if key in unique:
            if unique[key] != row:
                raise ValueError('conflicting metadata for identical bytes')
            stats['copies'] += 1
            continue
        unique[key] = row
        prefixes[_key(row.prefix)].append(_key(row.family))
    for key, families in prefixes.items():
        if key in protected or len(families) > 1:
            blocked.update(families)
    frame = {}
    for key in sorted(unique):
        r = unique[key]
        if r.family in blocked:
            stats['overlap'] += 1
        elif (r.end_requests != 1 or (r.players, r.mode) not in
              ((6, 'GameMode_HF_Ranked'), (10, 'GameMode_5v5_Ranked'))):
            stats['scope'] += 1
        elif r.family in frame:
            stats['family_siblings'] += 1
        else:
            frame[r.family] = r
            stats['eligible'] += 1
            stats['eligible' + str(r.players)] += 1
    return frame, stats


def draw(rows, *, seed, guarded_families=(), guarded_prefixes=()):
    """Final-screen sample first. Never top up from a different stratum."""
    _key(seed)
    frame, stats = _eligible(rows, guarded_families, guarded_prefixes)
    picks, shortfall = [], {}

    def take(domain, size, goal, label, code):
        prefix = b'vgr-witness-draw-v1\0' + domain + b'\0' + seed
        order = sorted((r for r in frame.values() if not size or r.players == size),
                       key=lambda r: (sha256(prefix + r.digest).digest(), r.digest))
        actual = order[:goal]
        shortfall[label] = goal - len(actual)
        for i, r in enumerate(actual, 1):
            picks.append(Pick(f'{code}{i:03}', frame.pop(r.family)))
            stats[label + '_selected'] += 1

    take(b'final', None, 60, 'final', 'F')
    take(b'deep', 6, 6, 'deep6', 'D3-')
    take(b'deep', 10, 6, 'deep10', 'D5-')
    return Draw(tuple(picks), dict(stats), shortfall)
