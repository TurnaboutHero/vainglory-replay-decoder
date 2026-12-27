"""A forward-only scan over one section of the replay ledger."""

import struct

from .combat_projectiles import FORMS
from .impact_accounting import Withheld
from .score_signals import Bindings, WIDTHS, word
from .spawn_comparisons import Observation, RESERVED
from .spawn_tags import MOTION, Tags
from .status_spans import ANCHORS


# Words are payload-relative, network order. Only 03f2 +112 is tested.
SIZES = {op: WIDTHS[op] for op in (0x03f2, 0x03f3, 0x040b, 0x041e)}
SIZES.update({0x03ee: (216, 222), 0x0415: (14,), 0x046f: (69,), **ANCHORS, **MOTION})
SIZES.update({op: (v[0],) for op, v in FORMS.items()})


class SpawnSection:
    def __init__(self, study, number, stamp, players, sides, identities):
        self.study = study
        self.number = number
        self.stamp = stamp
        self.sides = sides
        self.identities = identities
        self.life = Bindings(players, {})
        self.declared = set()
        self.heroes = set()
        self.contested_header = set()
        self.tags = Tags(study.counts)
        self.by_actor = {}
        self.rows = []
        self.dependents = {}

    def _declare(self, p):
        actor, definition, skin = struct.unpack_from('>III', p, 160)
        key = (actor, len(p))
        identity = definition, skin
        if (key in self.declared or self.sides.get(actor) != p[210]
                or self.identities.setdefault(actor, identity) != identity):
            raise Withheld('roster_conflict')
        self.declared.add(key)
        self.life.identities[self.life.players[actor]] = definition, p[210]

    def _retire(self, key, at, reason):
        obs = self.by_actor.get(key)
        # A destroy after an ambiguous reuse cannot be assigned to the
        # original row. Preserve a marker actually observed before reuse.
        if obs and not obs.repeated:
            if reason == 'destroy':
                if obs.destroy is None:
                    obs.destroy = at.seq
            else:
                obs.repeated = True
            obs.stop(at.seq, reason)
            self.tags.end(obs.signature[-1], key, at, explicit=reason == 'destroy')
        for dep in self.dependents.pop(key, ()):
            dep.stop(at.seq, 'peer_' + reason)
        self.life.forget(key)

    def _predict(self, obs):
        key = obs.peer
        if obs.actor == key:
            obs.binding = 'self'
        elif key in RESERVED:
            obs.binding = 'zero' if not key else 'sentinel'
        elif key not in self.life.active:
            obs.binding = 'closed' if key in self.life.seen else 'missing'
        else:
            peer = self.life.active[key]
            obs.binding = 'roster' if peer.player else 'other'
            obs.peer_at = peer.origin.seq
            obs.same_side = peer.team == obs.signature[2]
            self.dependents.setdefault(key, []).append(obs)
            if peer.player:
                # Dict insertion order is prior spawn order, never numeric ID order.
                team = [k for k, b in self.life.active.items() if b.player and b.team == peer.team]
                if len(team) > 1:
                    obs.controls = (team[0], team[(team.index(key) + 1) % len(team)])

    def _spawn(self, at, op, p):
        definition, skin, key = struct.unpack_from('>III', p)
        hero = op == 0x03f3
        if hero:
            if ((key, 216) not in self.declared or self.identities[key] != (definition, skin)
                    or len(p) != (746 if self.number else 750)
                    or (self.number and at.stamp != self.stamp)):
                raise Withheld('uncorroborated_hero')
            self.heroes.add(key)
        elif key in self.life.players:
            raise Withheld('actor_conflict')
        elif len(p) == 122 and at.stamp != self.stamp:
            raise Withheld('misplaced_short_spawn')
        _, reason = self.life.spawn(at, op, p)
        if hero and reason:
            raise Withheld('ambiguous_hero')
        if reason:
            self._retire(key, at, 'repeated_actor')
            if at.stamp == self.stamp:
                self.contested_header.add(key)
        tag = p[745 if hero else 116]
        compact = self.tags.bind(tag, key, at, reason is None)
        if hero:
            return
        kind = 'short' if len(p) == 122 else 'long'
        obs = Observation(at, kind, key, word(p, 112)[0], (definition, skin, p[121], tag),
                          compact, 'ambiguous')
        self.rows.append(obs)
        if reason:
            obs.repeated = True
            obs.stop(at.seq, 'invalid_actor')
            return
        self.by_actor[key] = obs
        self._predict(obs)

    def read(self, at, op, p):
        if op == 0x03ee:
            self._declare(p)
        elif op in (0x03f2, 0x03f3):
            self._spawn(at, op, p)
        elif op == 0x040b:
            key = word(p)[0]
            if key in self.life.players:
                raise Withheld('removed_hero')
            self._retire(key, at, 'destroy')
        elif op in MOTION or op in FORMS:
            self.tags.observe(at.seq, op, p)
        elif op in ANCHORS or op in (0x0415, 0x041e):
            subject, actual = struct.unpack_from('>II', p)
            obs = self.by_actor.get(subject)
            if obs:
                obs.observe(at, op, len(p), actual, self.stamp)

    def finish(self, following):
        for obs in self.rows:
            if following is None:
                obs.checkpoint('open_end')
            else:
                candidate = following.by_actor.get(obs.actor)
                if (candidate is None or candidate.kind != 'short'
                        or candidate.at.stamp != following.stamp):
                    obs.checkpoint('not_observed')
                elif obs.destroy is not None:
                    obs.checkpoint('after_destroy', candidate.at.seq)
                elif obs.repeated or obs.actor in following.contested_header or obs.closed_by:
                    obs.checkpoint('cut', candidate.at.seq)
                elif candidate.signature != obs.signature:
                    obs.checkpoint('identity_change', candidate.at.seq)
                else:
                    obs.checkpoint('equal' if obs.peer == candidate.peer else 'different', candidate.at.seq)
            self.study.finish(obs)
