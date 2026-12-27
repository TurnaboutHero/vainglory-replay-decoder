"""An optional, independently seeded 5v5 terminal stratum.

Ordinals can be preselected on a previously frozen count. Only resolve()
can bind them to recordings. A digest, ordinal or roster is not a game ID.
"""
from dataclasses import dataclass
from hashlib import sha256
from heapq import nsmallest
import json

from .witness_draw import Draw, Pick, _eligible, _key


@dataclass(frozen=True, slots=True, repr=False)
class Seal:
    metadata: str
    guards: str
    eligible: str
    draw: str
    remaining: int


def positions(remaining, *, seed):
    """One-based ranks into the digest-ordered remainder. Never top up."""
    _key(seed)
    if type(remaining) is not int or not 0 <= remaining < 2**32:
        raise ValueError('invalid remaining count')
    domain = b'vgr-5v5-supplement-v1\0' + seed

    def rank(n):
        return sha256(domain + n.to_bytes(4, 'big')).digest(), n

    return tuple(nsmallest(12, range(1, remaining + 1), key=rank))


def _commit(tag, data):
    if not isinstance(data, bytes):
        data = json.dumps(data, sort_keys=True, ensure_ascii=True, separators=(',', ':')).encode()
    return sha256(b'vgr-review-frozen-v1\0' + tag + b'\0' + data).hexdigest()


def _remainder(rows, prior, families, prefixes):
    """Match the original representative rule without running a second draw."""
    families = {_key(f) for f in families}
    prefixes = {_key(p) for p in prefixes}
    unique = {}
    for r in rows:
        if (type(r.players) is not int or type(r.end_requests) is not int
                or r.end_requests < 0 or not isinstance(r.mode, str)):
            raise ValueError('invalid recording metadata')
        if unique.setdefault(_key(r.digest), r) != r:
            raise ValueError('conflicting recording metadata')
    pool, _ = _eligible(unique.values(), families, prefixes)
    by_digest = {r.digest: r for r in pool.values()}
    used = {_key(v) for v in prior.values()}
    if len(used) != len(prior) or not used <= by_digest.keys():
        raise ValueError('prior draw does not match the eligible population')
    if not all(isinstance(label, str) and label for label in prior):
        raise ValueError('invalid prior labels')
    left = [by_digest[d] for d in sorted(by_digest.keys() - used) if by_digest[d].players == 10]
    metadata = [[d.hex(), r.family.hex(), r.prefix.hex(), r.players, r.mode, r.end_requests]
                for d, r in sorted(unique.items())]
    guards = [sorted(v.hex() for v in block) for block in (families, prefixes)]
    frozen = Seal(_commit(b'metadata', metadata), _commit(b'guards', guards),
                  _commit(b'eligible', b''.join(sorted(by_digest))),
                  _commit(b'picked', {k: v.hex() for k, v in prior.items()}), len(left))
    return frozen, left


def seal(rows, prior, *, guarded_families=(), guarded_prefixes=()):
    """Freeze private commitments once. Prior maps existing aliases to file digests."""
    return _remainder(rows, prior, guarded_families, guarded_prefixes)[0]


def resolve(rows, prior, *, expected, seed, guarded_families=(), guarded_prefixes=()):
    """Require the previously saved seal, never derive it from replacement input."""
    now, remaining = _remainder(rows, prior, guarded_families, guarded_prefixes)
    if now != expected:
        raise ValueError('supplement frame changed')
    selected = positions(now.remaining, seed=seed)
    picks = tuple(Pick(f'V{j:03}', remaining[i-1]) for j, i in enumerate(selected, 1))
    if any(pick.code in prior for pick in picks):
        raise ValueError('supplement alias already in use')
    return Draw(picks, dict(remaining=len(remaining), terminal5_selected=len(picks)),
                dict(terminal5=12 - len(picks)))
