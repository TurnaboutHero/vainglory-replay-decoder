"""Conservative, forward-only comparisons of compact wire operands.

The returned positions are earlier rows to inspect, not semantic event
edges. In particular a numerical match does not identify an attacker,
beneficiary, actual displacement or an active effect.
"""

from array import array
from collections import Counter
import math
import struct


_TAGS = {(0x03f2, 122): 116, (0x03f2, 126): 116, (0x03f3, 746): 745, (0x03f3, 750): 745}
_STATUS = {(0x043e, 22), (0x043f, 34), (0x043f, 38)}
_PAIR_WIDTHS = {0x040d: 22, 0x040e: 30, 0x040f: 46, 0x0410: 22}
_UPDATES = {0x0441, 0x0443, 0x0445}
_MOTION = {(0x03f8, 9), (0x03f8, 14), (0x03f9, 14)}
TRACKED = frozenset((0x03f2, 0x03f3, 0x040b, 0x03f8, 0x03f9, 0x03fa,
                     0x03fb, 0x043e, 0x043f, *_UPDATES, *_PAIR_WIDTHS))
_RESERVED = (0, 0xffffffff)


def _word(p, offset=0):
    return struct.unpack_from('>I', p, offset)[0]


class WireTracker:
    """One object per recording. Reset on any gap or unsupported tracked width."""

    def __init__(self):
        self.clear()

    def clear(self, *, adjacent=False):
        # Only a pair fingerprint can bridge one adjacent section. A fresh
        # local snapshot must re-establish the same actor, definition and tag.
        self.previous = self.pairs if adjacent else {}
        self.pairs = {}
        self.latest = None
        self.spawn = {}
        self.bindings = {}
        self.tags = {}
        self.triples = {}
        self.statuses = {}
        self.keys = {}

    def observe(self, seq, r):
        """Return (comparison status, supporting row, optional second row)."""
        op, p, t = r.opcode, r.payload, r.timestamp
        form = op, len(p)
        if form in _TAGS:
            self._spawn(seq, t, p, _TAGS[form])
        elif form == (0x040b, 6):
            actor = _word(p)
            self.spawn.pop(actor, None)
            self.triples.pop(actor, None)
            tag = self.tags.pop(actor, None)
            if tag is not None and self.bindings.get(tag) == actor:
                self.bindings.pop(tag)
                self.pairs.pop(tag, None)
                self.previous.pop(tag, None)
        elif form in _MOTION:
            return self._motion(seq, t, op, p)
        elif op in (0x03fa, 0x03fb) and len(p) == 22:
            return self._triple(seq, t, op, p)
        elif op in _PAIR_WIDTHS and len(p) == _PAIR_WIDTHS[op]:
            return self._paired(seq, op, p)
        elif form in _STATUS:
            self._remember(seq, p)
        elif op in _UPDATES and len(p) == 14:
            return self._update(op, p)
        elif op in TRACKED:
            self.clear()
            return 'unsupported_layout', None, None
        return None

    def _paired(self, seq, op, p):
        # These first words recur across the four exact variants. Compare
        # once, locally. Never identify a unit, effect or credit from a key.
        key = _word(p)
        if key in _RESERVED:
            return 'reserved_key', None, None
        if key in self.keys:
            source = self.keys[key]
            self.keys[key] = None
            if source is not None and op == 0x0410:
                return 'paired_key', source, None
            return 'conflicting_key', None, None
        if op == 0x0410:
            self.keys[key] = None
            return 'unbound_key', None, None
        self.keys[key] = seq
        return None

    def _spawn(self, seq, time, p, offset):
        actor, tag = _word(p, 8), p[offset]
        self.latest = time, actor, tag
        self.triples.pop(actor, None)
        self.spawn[actor] = seq, _word(p)
        old = self.tags.get(actor)
        if old is not None:
            self.bindings[old] = None
            self.pairs.pop(old, None)
        self.tags[actor] = tag
        if old is not None or actor in _RESERVED or tag in self.bindings or tag == 255:
            self.bindings[tag] = None
            self.pairs.pop(tag, None)
        else:
            self.bindings[tag] = actor
        if len(p) in (126, 750):
            self.previous.pop(tag, None)

    def _motion(self, seq, t, op, p):
        tag = p[0]
        if tag == 255 or tag not in self.bindings:
            return 'unbound_tag', None, None
        actor = self.bindings[tag]
        if actor is None:
            return 'ambiguous_tag', None, None
        source, definition = self.spawn[actor]
        fmt = '>fff' if op == 0x03f9 else '>ff'
        if not all(map(math.isfinite, struct.unpack_from(fmt, p, 1))):
            self.pairs.pop(tag, None)
            return 'invalid_component', None, None
        if len(p) == 9:
            earlier = self.previous.pop(tag, None)
            if self.latest != (t, actor, tag):
                return 'unmatched_snapshot', None, None
            if earlier and earlier[:2] == (actor, definition):
                if earlier[2] == p[1:9]:
                    return 'echo_pair', source, earlier[3]
                return 'different_pair', source, None
            return 'same_time_tag', source, None
        if op == 0x03f8:
            self.pairs[tag] = actor, definition, bytes(p[1:9]), seq
        return 'unique_tag', source, None

    def _triple(self, seq, time, op, p):
        actor = _word(p)
        earlier = self.triples.pop(actor, None)
        at = 8 if op == 0x03fa else 4
        values = struct.unpack_from('>fff', p, at)
        if actor in _RESERVED or actor not in self.spawn:
            return 'unresolved_word', None, None
        if not all(map(math.isfinite, values)) or not any(values):
            return 'invalid_component', None, None
        if op == 0x03fa:
            self.triples[actor] = time, bytes(p[8:20]), seq
            return None
        if earlier is None or earlier[0] != time:
            return 'no_same_time_pair', None, None
        if earlier[1] != p[4:16]:
            return 'different_triple', None, None
        return 'echo_triple', earlier[2], None

    def _remember(self, seq, p):
        first, second = struct.unpack_from('>II', p)
        key = _word(p, 10)
        if key in _RESERVED:
            return
        signature = first, second, bytes(p[14:16]), self.spawn.get(first)
        if (first in _RESERVED or first not in self.spawn
                or key in self.statuses and self.statuses[key][0] != signature):
            # Quarantine conflicting keys until the next section.
            self.statuses[key] = None, None
        else:
            self.statuses[key] = signature, seq

    def _update(self, op, p):
        first, key = struct.unpack_from('>II', p)
        if key not in self.statuses:
            return 'unbound_status', None, None
        signature, source = self.statuses[key]
        if not signature or signature[0] != first or signature[-1] != self.spawn.get(first):
            self.statuses[key] = None, None
            return 'conflicting_status', None, None
        if op == 0x0445:
            del self.statuses[key]
        return 'status_prefix', source, None


class LinkIndex:
    """Compact random access without dense per-record Python objects."""

    def __init__(self, size):
        self.kinds = {'': 0}
        self.names = ['']
        self.rows = bytearray(size)
        self.sources = array('q', [-1]) * size
        self.comparisons = {}
        self.counts = Counter()

    def store(self, seq, result):
        if result is None:
            return
        name, source, other = result
        if name not in self.kinds:
            self.kinds[name] = len(self.names)
            self.names.append(name)
        self.rows[seq] = self.kinds[name]
        if source is not None:
            self.sources[seq] = source
        if other is not None:
            self.comparisons[seq] = other
        self.counts[name] += 1

    def get(self, seq):
        code = self.rows[seq]
        if not code:
            return None
        source = self.sources[seq]
        return dict(status=self.names[code], source=source if source >= 0 else None,
                    comparison=self.comparisons.get(seq))
