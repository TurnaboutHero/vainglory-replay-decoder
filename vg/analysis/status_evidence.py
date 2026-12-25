"""Optional status and reference diagnostics layered on the v4 reader."""
from dataclasses import dataclass
import struct

from .delayed_sources import DelayedSources
from .status_spans import STATUS_OPS
from .status_windows import Windows
from .status_transitions import Transitions


@dataclass(frozen=True, slots=True)
class _Birth:
    seq: int
    stamp: float
    identity: tuple
    repeatable: bool


class _Lifetime:
    """Only an earlier, unambiguous spawn in this section may bind a word."""

    def __init__(self):
        self.births = {}
        self.closed = set()
        self.invalid = False

    def get(self, word):
        if not self.invalid and word not in self.closed:
            return self.births.get(word)

    def before(self, word, stamp):
        anchor = self.get(word)
        return anchor if anchor and anchor.stamp < stamp else None

    def update(self, seq, record, actors):
        op, p = record.opcode, record.payload
        if op in (0x03f2, 0x03f3):
            if len(p) < 12:
                self.invalid = True
                return
            word = struct.unpack_from('>I', p, 8)[0]
            actor = actors.get(word)
            if not actor or not actor.live or actor.spawn != seq or word in self.births:
                self.closed.add(word)
            else:
                self.births[word] = _Birth(
                    seq, record.timestamp, (op, actor.identity), len(p) in (122, 746))
        elif len(p) < 4:
            self.invalid = True
        else:
            self.closed.add(struct.unpack_from('>I', p)[0])


class StatusEvidence:
    """Feed audited records once. The wrapped combat path runs unmodified."""

    def __init__(self, combat, *, transitions=False):
        self.combat = combat
        self.rows = {}
        self.delayed = DelayedSources(self.rows, combat.retain)
        self.life = _Lifetime()
        self.transitions = Transitions(combat.retain, combat.unavailable) if transitions else None
        self.windows = Windows(self.rows, combat.retain, self.transitions)
        self.section = self.stamp = None

    def summary(self):
        return dict(scope='ordered_words_only', unavailable=self.combat.unavailable,
                    windows=self.windows.summary(), delayed=dict(self.delayed.counts),
                    pending_source_ticks=len(self.delayed.pending),
                    effect=None, expiry=None, kill_credit=None, applied_damage=None, applied_healing=None)

    def observe(self, seq, section, record, *, gap=False, training=None):
        if self.combat.unavailable:
            return
        stamp = record.timestamp
        cut = gap or self.section != section
        if cut or stamp != self.stamp:
            self.delayed.close(self.combat._actors, cut=cut)
            if cut:
                self.life = _Lifetime()
            self.windows.boundary(seq, section, stamp, self.life, self.stamp, gap)
        self.section, self.stamp = section, stamp
        actors = self.combat._actors
        op = record.opcode
        if not cut and op in (0x041e, 0x0430):
            self.delayed.observe(seq, record, actors, self.life)
        self.combat.observe(seq, section, record, gap=gap, training=training)
        if op in (0x03f2, 0x03f3, 0x040b, 0x0430, 0x0432):
            self.life.update(seq, record, self.combat._actors)
        elif op in STATUS_OPS:
            self.windows.observe(seq, record)
