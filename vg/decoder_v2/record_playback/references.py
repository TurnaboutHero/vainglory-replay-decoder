"""Section-local numeric observations from the same scan as spawn_links."""
import math
import struct

from vg.analysis.combat_pools import observed
from vg.analysis.impact_accounting import Withheld
from vg.analysis.score_signals import word
from vg.analysis.spawn_comparisons import RESERVED
from vg.analysis.status_spans import ANCHORS
from ..spawn_links import _scan
from .compact_refs import Compact


def _primary(payload):
    """One direct observation, using the combat reader's capacity gate."""
    try:
        vector, cap = observed(payload)
    except (ValueError, OverflowError):
        return None
    if not all(map(math.isfinite, (*vector, cap))):
        return None
    return [vector[0], cap]


def _origin(active, actor):
    binding = active.get(actor)
    return binding.origin.seq if binding else None


class References:
    """Only local row numbers escape the scan. Never carry across a section."""

    def __init__(self, view, *, compact):
        self.rows = {}
        self.headers = {}
        self.held = None
        self.compact = Compact() if compact else None
        try:
            _scan(view, None, None, visit=self._before, additional=(0x0430, 0x048c) if compact else (0x0430,))
        except Withheld as exc:
            self.held = str(exc)
            self.rows.clear()
            self.headers.clear()
            if self.compact:
                self.compact.quarantine(view.book)
        else:
            if self.compact:
                self.compact.finish(view.book, self.rows)

    def _before(self, section, at, record):
        seq, op, p = at.seq, record.opcode, record.payload
        active = section.life.active
        if self.compact:
            self.compact.read(section, at, record)
        if op in (0x03f2, 0x03f3):
            actor, = word(p, 8)
            if actor in RESERVED:
                self.rows[seq] = 'reserved', None, None
            elif actor in section.life.seen:
                self.rows[seq] = 'reused', _origin(active, actor), None
            else:
                peer = None
                if op == 0x03f2:
                    peer = _origin(active, word(p, 112)[0])
                else:
                    # The scanner still has to validate this header. A missing
                    # declaration must reach its usual Withheld path.
                    player = section.life.players.get(actor)
                    if player:
                        self.headers[seq] = player, _primary(p)
                self.rows[seq] = 'register', seq, peer
        elif op == 0x040b:
            self.rows[seq] = 'remove_request', _origin(active, word(p)[0]), None
        elif op in ANCHORS or op in (0x0415, 0x041e) or (op, len(p)) == (0x0430, 14):
            a, b = struct.unpack_from('>II', p)
            kind = 'signal' if op in ANCHORS else 'pair'
            self.rows[seq] = kind, _origin(active, a), _origin(active, b)
