"""Whole-second membership in wire order, separate from HUD support."""
from collections import defaultdict
from math import floor

from ..hud_clock import HudClock, validate_second
from ..timeline_checks import MAX_GAP_SECONDS


class Windows:
    """A reversal can cause disjoint runs in a single projected second."""

    def __init__(self, inspection):
        self.book = book = inspection.book
        self.hud = HudClock(inspection)
        self.groups = []
        self.bins = dict(record=defaultdict(list), projected=defaultdict(list))
        for tick in range(book.tick_count):
            start, stop = book.tick_bounds(tick)
            p = book.position(start)
            self.groups.append((start, p.section, p.record_time, p.projected_time))
            for axis, time in (('record', p.record_time), ('projected', p.projected_time)):
                if time is None:
                    continue
                ranges = self.bins[axis][floor(time)]
                if ranges and ranges[-1][1] == tick:
                    ranges[-1][1] = tick + 1
                    ranges[-1][3] = stop
                else:
                    ranges.append([tick, tick + 1, start, stop])

    def window(self, second, axis='projected'):
        """Never choose a row by its closeness to a label or a displayed value."""
        validate_second(second)
        if axis not in self.bins:
            raise ValueError('invalid time axis')
        runs = [r[:] for r in self.bins[axis].get(second, ())]
        ngroups = sum(b - a for a, b, _, _ in runs)
        nrows = sum(b - a for _, _, a, b in runs)
        out = dict(axis=axis, second=second, runs=runs, groups=ngroups, records=nrows,
                   carry=None, prefixes=None, can_score_capture=False)
        if axis == 'record':
            # A recorded bin only describes byte membership. Even an incomplete
            # stream can expose timestamps. Never use this as a HUD window.
            return dict(out, status='recorded_only', reasons=[] if runs else ['no_tick'])
        guard = self.hud.window(second)
        if guard['reasons']:
            return dict(out, status='withheld', reasons=guard['reasons'])
        if len(runs) != 1 or runs[0][3] != guard['following']['seq']:
            return dict(out, status='withheld', reasons=['ambiguous_order'])
        first, _, start, stop = runs[0]
        # Include a carried prefix only when the preceding group ends
        # strictly before the second and no stamp lies on its left edge.
        if self.groups[first][3] > second:
            out['carry'] = start - 1
        out['prefixes'] = nrows + int(out['carry'] is not None)
        return dict(out, status='conditional', reasons=[])

    def boundaries(self):
        """Keep each section transition visible even when times happen to agree."""
        previous = None
        for part in self.book.sections.values():
            edge = dict(section=part.number, start=part.start, stop=part.stop,
                        framed=part.framed, size=part.size, anchor=part.anchor, hazards=[])
            packed = self.hud.view.packed
            if packed:
                edge['file_start'] = packed.section_offsets[part.number]
            if part.start == part.stop:
                edge['hazards'].append('empty_prefix')
                previous = None
            else:
                at = self.book.position(part.start)
                if previous is not None:
                    delta = at.record_time - previous.record_time
                    edge['record_step'] = delta
                    if delta > MAX_GAP_SECONDS:
                        edge['hazards'].append('record_gap')
                    elif delta < 0:
                        edge['hazards'].append('record_reversal')
                    if at.projected_time is not None:
                        jump = at.projected_time - previous.projected_time
                        edge['projected_step'] = jump
                        old = self.book.sections[previous.section].anchor
                        shift = (part.anchor[1] - part.anchor[0]) - (old[1] - old[0])
                        edge['offset_step'] = shift
                        if shift:
                            edge['hazards'].append('offset_change')
                        if jump < 0:
                            edge['hazards'].append('projection_reversal')
                        elif jump > MAX_GAP_SECONDS:
                            edge['hazards'].append('projection_jump')
                previous = self.book.position(part.stop - 1)
            yield edge
