"""Require adjacent, roster-bound references for the optional column checks."""
from .column_evidence import Channel, decode_columns
from .score_signals import WIDTHS, word


class ChannelBook:
    def __init__(self):
        self.section = self.request = None
        self.current = {}
        self.previous = {}

    def begin(self, section):
        if self.request:
            self.current[self.request[0]].block = 'orphan_request'
        adjacent = self.section is not None and section == self.section + 1
        self.previous, self.current = self.current if adjacent else {}, {}
        self.request, self.section = None, section

    def _seed(self, seq, payload, bindings):
        key = word(payload, 8)[0]
        actor = bindings.active.get(key)
        old = self.previous.pop(key, None)
        self.current.pop(key, None)
        if not actor or not actor.player or actor.origin.seq != seq:
            return dict(held='identity')
        words = decode_columns(payload)
        if words is None:
            return dict(held='snapshot')
        channel = self.current[key] = Channel(seq, actor.player, words)
        data = dict(player=actor.player, values=list(words))
        if old:
            data['check'] = old.compare(channel)
        return dict(anchor=data)

    def observe(self, seq, record, bindings):
        op, p, stamp = record.opcode, record.payload, record.timestamp
        paired = False
        issue = {}
        if self.request:
            actor, at = self.request
            self.request = None
            if op == 0x041c and len(p) == 22 and word(p)[0] == actor and p[12] == 39 and stamp == at:
                paired = True
            else:
                self.current[actor].block = 'orphan_request'
                issue['held'] = 'orphan_request'
        if op not in (0x03f2, 0x03f3, 0x040b, 0x041c, 0x0434):
            return issue
        if len(p) not in WIDTHS.get(op, (14,)):
            self.current.clear()
            self.previous.clear()
            return dict(held='width')
        if op == 0x03f3:
            return issue | self._seed(seq, p, bindings)
        key = word(p, 8 if op == 0x03f2 else 0)[0]
        if op in (0x03f2, 0x040b):
            self.previous.pop(key, None)
            self.current.pop(key, None)
            return issue
        track = self.current.get(key)
        if not track:
            # A write before an anchor breaks the preceding interval.
            self.previous.pop(key, None)
            return issue
        if op == 0x0434:
            if word(p, 4)[0] != 1:
                track.block = 'request'
                issue['held'] = 'request'
            else:
                self.request = key, stamp
        elif step := track.append(seq, stamp, p, paired=paired):
            issue['write'] = step
            if step.get('reason'):
                issue['held'] = step['reason']
        return issue

    def change(self, key, spawn, prior, stamp):
        track = self.current.get(key)
        if not track or track.seq != spawn:
            return dict(status='unsupported')
        return track.change(prior, stamp)
