"""Compare non-negative binary32 endpoint words without tolerances."""
from dataclasses import dataclass
import struct


_NAMES = {'health': ('hp', 'pool4', 'pool5'), 'credit': ('balance', 'total')}
_WORD = struct.Struct('>I')
_VALUE = struct.Struct('>f')


def differences(kind, predicted, observed):
    """Only the fields that differ. Count representable steps, never game points."""
    out = []
    for name, before, after in zip(_NAMES[kind], predicted, observed, strict=True):
        x = _WORD.unpack(_VALUE.pack(before))[0]
        y = _WORD.unpack(_VALUE.pack(after))[0]
        if x == y:
            continue
        steps = abs(y - x) if x < 0x80000000 and y < 0x80000000 else None
        direction = 'sign' if before == after else 'higher' if after > before else 'lower'
        out.append(dict(field=name, direction=direction, steps=steps))
    return out


@dataclass(slots=True)
class DirectWrites:
    first: int
    last: int
    count: int = 1

    def append(self, seq):
        self.last = seq
        self.count += 1

    def compare(self, index, before, predicted, after):
        key = _VALUE.pack
        return dict(index=index, first=self.first, last=self.last, count=self.count,
                    before=before, predicted=predicted, after=after,
                    equal=key(predicted) == key(after), unchanged=key(before) == key(after))


def direct_windows(old, new):
    """A disjoint test. No signed 041e can occur in one of these windows."""
    if not new or old.count or not old.start[0] or old.cap != new.cap:
        return []
    return [
        writes.compare(k, old.start[k - 3], old.expected[k - 3], new.start[k - 3])
        for k, writes in sorted(old.direct.items())
    ]
