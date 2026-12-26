"""Compare 041e magnitudes to four separately serialized 048d words.

These are arithmetic checks on a recording. Even a four-word match does not
establish an applied hit, a caster, or a particular mechanic in the game.
"""
import math
import struct
from collections import Counter

from vg.core.native_gold import _float32 as f32


class Withheld(ValueError):
    """A fixed diagnostic code. Never include input bytes or actor keys."""


def read_slots(payload, teams):
    """Require a bijection. The two trailing bytes are not interpreted."""
    if len(payload) != 1614:
        raise Withheld('snapshot_width')
    slots = {}
    for slot in range(16):
        actor, = struct.unpack_from('>I', payload, 4 * slot)
        team = payload[64 + slot]
        words = tuple(struct.unpack_from('>f', payload, base + 4 * slot)[0]
                      for base in (96, 160, 224, 288))
        if actor == 0xffffffff:
            if team != 0xff or any(words):
                raise Withheld('ambiguous_unused_slot')
            continue
        if actor in slots or team not in (1, 2) or teams.get(actor) != team:
            raise Withheld('slot_identity')
        if any(not 0 <= v < math.inf for v in words):
            raise Withheld('slot_value')
        slots[actor] = slot, words
    if slots.keys() != teams.keys():
        raise Withheld('slot_coverage')
    return slots


def _bits(words):
    return struct.pack('>4f', *words)


def _added(words, channel, magnitude):
    result = words.copy()
    try:
        for column in (0, channel + 1):
            result[column] = f32(words[column] + magnitude)
    except ValueError as exc:
        raise Withheld('overflow') from exc
    return result


def _replacement(transition, magnitude):
    """Intervene only on separated, positive-to-positive model steps."""
    (hp, a, b), (next_hp, next_a, next_b) = transition
    if (hp > 0 and next_hp > 0 and a - next_a + b - next_b >= 1
            and magnitude - (hp - next_hp) >= 1):
        return f32(hp - next_hp)
    return None


class Accumulator:
    """One source. Record order, including ties, is significant for binary32."""

    def __init__(self, *, contrast=False):
        self.words = [0.] * 4
        self.probe = self.words.copy() if contrast else None
        self.first = self.last = self.first_changed = None
        self.counts = Counter()
        self.changed = self.unmodeled = 0

    def add(self, seq, channel, magnitude, transition=None):
        if channel not in (0, 1, 2):
            raise Withheld('unsupported_channel')
        if not 0 < magnitude < math.inf:
            raise Withheld('unsupported_magnitude')
        if self.last is not None and self.last >= seq:
            raise Withheld('record_order')
        before = self.words
        after = _added(before, channel, magnitude)
        substitute = None
        if self.probe is not None:
            if transition is None:
                self.unmodeled += 1
            else:
                substitute = _replacement(transition, magnitude)
            self.probe = _added(self.probe, channel, magnitude if substitute is None else substitute)
            if substitute is not None:
                if not self.changed:
                    self.first_changed = seq
                self.changed += 1
        if self.first is None:
            self.first = seq
        self.last = seq
        self.words = after
        self.counts[channel] += 1
        return dict(before=before, after=after, substitute=substitute)

    def compare(self, observed):
        same = [struct.pack('>f', a) == struct.pack('>f', b)
                for a, b in zip(self.words, observed, strict=True)]
        contrast = None
        if self.probe is not None:
            contrast = dict(expected=self.probe, changed_inputs=self.changed,
                            unmodeled_inputs=self.unmodeled, first_changed=self.first_changed,
                            different=_bits(self.words) != _bits(self.probe),
                            exact=_bits(observed) == _bits(self.probe))
        return dict(first=self.first, last=self.last, inputs=self.counts.total(),
                    by_channel=[self.counts[i] for i in range(3)], expected=self.words,
                    observed=list(observed), equal=same, exact=all(same), contrast=contrast)
