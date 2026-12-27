"""Public API joining the wire index, typed projections and sparse state."""

from bisect import bisect_right
from collections import Counter
from dataclasses import asdict
import hashlib
from pathlib import Path
import struct

from vg.analysis.combat_evidence import CombatEvidence
from vg.analysis.event_evidence import EVENT_GROUPS, EventEvidence
from .encounter_index import ENCOUNTER_GROUPS, EncounterIndex
from vg.analysis.progression_evidence import ProgressionEvidence
from vg.analysis.record_progression import IntervalChecks
from vg.analysis.record_fields import REFERENCES, TYPES, layout, project, wire_fields
from vg.analysis.record_links import LinkIndex, WireTracker, TRACKED as LINK_OPS
from vg.analysis.boundary_evidence import BOUNDARY_GROUPS, BoundaryChecks
from vg.analysis.scale_evidence import SCALE_GROUPS, ScaleChecks
from vg.analysis.score_evidence import ScoreEvidence
from vg.analysis.score_context import ActorContext
from vg.analysis.score_amounts import Amounts
from vg.analysis.snapshot_vectors import VectorIndex
from vg.analysis.status_evidence import StatusEvidence
from vg.analysis.structure_trace import StructureTrace, TRACKED as MAP_OPS
from vg.core.native_query import AuditedFrames
from vg.core.replay_input import ReplayInputError, numbered_sections
from vg.core.replay_output import ReportInputs, ReplayOutputError
from .player_state import _read_player_state, _StateHistory
from .record_ledger import Ledger
from .record_state import LevelIndex, StateIndex
from .timeline_checks import MAX_GAP_SECONDS


SCHEMA = 'decoder_v2.record_inspection.v1'
EXTENDED_SCHEMA = 'decoder_v2.record_inspection.v2'
PROGRESSION_SCHEMA = 'decoder_v2.record_inspection.v3'
COMBAT_SCHEMA = 'decoder_v2.record_inspection.v4'
STATUS_SCHEMA = 'decoder_v2.record_inspection.v5'
TRANSITION_SCHEMA = 'decoder_v2.record_inspection.v6'
SCORE_SCHEMA = 'decoder_v2.record_inspection.v7'
EVENT_SCHEMA = 'decoder_v2.record_inspection.v8'
ENCOUNTER_SCHEMA = 'decoder_v2.record_inspection.v9'
SCALE_SCHEMA = 'decoder_v2.record_inspection.v10'
BOUNDARY_SCHEMA = 'decoder_v2.record_inspection.v11'
SCORE_GROUPS = ('score-source', 'score-change', 'assist-prediction', 'assist-check',
                'score-unit', 'score-pair', 'score-marker', 'score-cs', 'score-mismatch', 'score-held',
                'actor-prior', 'actor-check', 'actor-difference', 'actor-held',
                'amount-prior', 'amount-review')
TRANSITION_GROUPS = ('key-switch', 'timer-peer', 'transition-hurt', 'transition-held')
STATUS_GROUPS = (
    'status-anchor', 'status-edit', 'status-marker', 'status-check', 'status-renewal', 'status-quantity',
    'status-presence-miss', 'status-marker-repeat', 'status-mismatch', 'status-held', 'source-input', 'delayed-source', 'source-singleton', 'source-review',
)
COMBAT_GROUPS = {
    'hp-observed': 'observation', 'hp-step': 'step', 'hp-change': 'changed', 'hp-check': 'check',
    'zero-crossing': 'crossing', 'source-check': 'source_check', 'play': 'play',
    'projectile': 'projectile', 'impact-test': 'challenge', 'combat-review': 'review',
    'hp-timing': 'timing', 'timing-distinct': 'distinct', 'combat-mismatch': 'mismatch',
}
PROGRESSION_GROUPS = {
    'skills': 'skill', 'profile': 'checks', 'progression-review': 'review', 'unexplained': 'unexplained',
    'synchronous-xp': 'synchronous_xp',
}


class Inspection:
    """An immutable input snapshot plus local indexes. No client or network."""

    def __init__(self, start: Path | str, *, packed=False, evidence=False, progression=False, combat=False,
                 status=False, transitions=False, scores=False, events=False, encounters=False, scales=False,
                 boundaries=False):
        scales = scales or boundaries
        encounters = encounters or scales
        events = events or encounters
        scores = scores or events
        transitions = transitions or scores
        status = status or transitions
        combat = combat or status
        progression = progression or combat
        evidence = evidence or progression
        self.evidence = evidence
        self.schema = PROGRESSION_SCHEMA if progression else EXTENDED_SCHEMA if packed or evidence else SCHEMA
        self.path = Path(start)
        self.paths = numbered_sections(self.path)
        files = tuple(path for _, path in self.paths)
        for path in files:
            if path.is_symlink() or not path.is_file():
                raise ReplayInputError('input_unreadable', path, 'expected regular section files')
        self.inputs = ReportInputs(files=files, reserved_replays=(self.path,))
        history = _StateHistory()
        try:
            state = _read_player_state(self.path, history=history, packed=packed)
        except ReplayInputError as exc:
            if packed or exc.code not in ('replay_empty', 'replay_malformed'):
                raise
            # Normal product readers reject an empty section or malformed
            # start. Retain the admissible prefixes for structural inspection.
            state = None
            history.frames = AuditedFrames(tuple((i, path.read_bytes()) for i, path in self.paths))
            if history.frames.query.valid:
                raise
        frames = history.frames
        self.recheck()
        self.packed = history.packed
        if self.packed:
            digest = hashlib.sha256()
            for _, data in frames:
                digest.update(data)
            identity, = self.inputs.identities
            if identity is None or digest.hexdigest() != identity.digest:
                raise ReplayOutputError(self.path, 'source snapshot changed', 'input_changed')
        else:
            for (section, data), (n, path), identity in zip(frames, self.paths, self.inputs.identities, strict=True):
                if section != n or identity is None or hashlib.sha256(data).hexdigest() != identity.digest:
                    raise ReplayOutputError(path, 'source snapshot changed', 'input_changed')
        self.book = Ledger(frames)
        self.state = StateIndex(self.book, state, history)
        self.levels = LevelIndex(self.state.xp) if evidence else None
        self.turrets = StructureTrace(self.book.clock.valid) if evidence else None
        self.vectors = VectorIndex(self.state.labels, self.state.profiles) if evidence else None
        self.intervals = IntervalChecks(self.state.xp.players) if evidence else None
        self.training = self.combat = self.status = self.transitions = self.scores = None
        self.actor_context = self.amounts = self.events = None
        if progression:
            unavailable = None if self.book.clock.valid else 'invalid_record_order'
            identities = {}
            if self.book.clock.valid:
                for profile, player in zip(self.state.profiles, history.roster.players, strict=True):
                    identities[profile['key']] = (player.definition_index, profile['team'])
            self.training = ProgressionEvidence(self.state.xp.players, identities=identities,
                                                unavailable=unavailable)
            if combat:
                self.schema = COMBAT_SCHEMA
                self.combat = CombatEvidence(self.state.xp.players, identities=identities, unavailable=unavailable)
                if status:
                    self.schema = TRANSITION_SCHEMA if transitions else STATUS_SCHEMA
                    self.status = StatusEvidence(self.combat, transitions=transitions)
                    self.transitions = self.status.transitions
                    if scores:
                        self.schema = SCORE_SCHEMA
                        self.actor_context = ActorContext()
                        self.amounts = Amounts()
                        self.scores = ScoreEvidence(self.state.xp.players, identities=identities, unavailable=unavailable)
        if events:
            self.schema = EVENT_SCHEMA
            self.events = EventEvidence(self.scores)
        self.encounters = None
        if encounters:
            self.schema = ENCOUNTER_SCHEMA
            self.encounters = EncounterIndex(self)
        self.scales = None
        if scales:
            self.schema = SCALE_SCHEMA
            self.scales = ScaleChecks(self.book, self.encounters)
        self.boundaries = None
        if boundaries:
            self.schema = BOUNDARY_SCHEMA
            self.boundaries = BoundaryChecks(self.scales)
        self.links = None
        if evidence and self.book.clock.valid:
            self.links = LinkIndex(len(self.book))
            tracker = WireTracker()
            observer = self.status or self.combat
            gaps = set(self.book.gaps)
            for seq, (section, record) in enumerate(frames.query.records()):
                if self.boundaries and (section != self.boundaries.section or record.timestamp != self.boundaries.stamp):
                    self.boundaries.before(seq, section, record.timestamp)
                if record.offset == 0:
                    self.turrets.begin(seq, section)
                    self.vectors.begin()
                    tracker.clear(adjacent=seq > 0)
                if seq in gaps:
                    self.intervals.model.stop_all(seq, 'record_gap')
                    self.turrets.stop(seq, 'record_gap')
                    tracker.clear()
                if record.opcode in (0x03f2, 0x03f3, 0x040b):
                    self.vectors.observe(seq, record)
                if self.training:
                    self.training.observe(seq, section, record, self.state.xp.trace.get(seq, ()), gap=seq in gaps)
                if self.scores:
                    self.scores.observe(seq, section, record, gap=seq in gaps)
                    operands = self.scores.rows.get(seq, {})
                    self.actor_context.observe(seq, section, record, self.scores, operands, gap=seq in gaps)
                    self.amounts.observe(seq, section, self.scores, operands, gap=seq in gaps)
                if observer:
                    observer.observe(seq, section, record, gap=seq in gaps, training=self.training)
                if self.events:
                    self.events.observe(seq, section, record, self.scores, self.combat,
                                        self.actor_context.rows.get(seq, {}), gap=seq in gaps)
                if self.encounters:
                    self.encounters.observe(seq, section, record, self.scores, self.combat,
                                            self.actor_context.rows.get(seq, {}), self.turrets)
                if self.scales:
                    self.scales.observe(seq, section, record, self.scores, self.status, self.combat)
                if self.boundaries:
                    self.boundaries.observe(seq, record, self.scores, self.combat)
                if seq in self.state.xp.trace:
                    self.intervals.observe(seq, record)
                if record.opcode in LINK_OPS:
                    self.links.store(seq, tracker.observe(seq, record))
                if record.opcode in MAP_OPS or self.turrets.pending:
                    self.turrets.observe(seq, record)
        self._profile = dict(evidence=evidence, progression=progression, combat=combat, status=status,
                             transitions=transitions)
        self.layouts = [layout(*form, **self._profile) for form in self.book.forms]
        self.fields = [wire_fields(form, **self._profile) for form in self.book.forms]
        # First encounter in wire order gives deterministic, recording-local
        # aliases. A common number in different namespaces never links them.
        self._aliases = {k: {} for k in REFERENCES}
        refs = [[f for f in fields if f.encoding in REFERENCES] for fields in self.fields]
        prior = {}
        self.prefix_checks = {}
        self.buff = {'first_ref': Counter(), 'second_ref': Counter()}
        for seq, variant in enumerate(self.book.codes):
            if refs[variant]:
                wire = self.book.wire(seq)
                for field in refs[variant]:
                    value = struct.unpack_from(TYPES[field.encoding], wire, 10 + field.offset)[0]
                    if self.book.clock.valid and field.encoding == 'actor':
                        form = self.book.forms[variant]
                        if form[0] in (0x03f2, 0x03f3) and 0 < value < 0xffffffff:
                            prior.setdefault(value, seq)
                        if evidence and self.layouts[variant].get('projection') and field.name.endswith('_ref'):
                            counts = self.prefix_checks.setdefault(variant, {}).setdefault(field.name, Counter())
                            counts['reserved' if value in (0, 0xffffffff) else
                                   'prior_spawn' if value in prior else 'unresolved'] += 1
                        if form == (0x043f, 34):
                            reason = ('reserved' if value in (0, 0xffffffff) else
                                      'prior_spawn' if value in prior else 'unresolved')
                            self.buff[field.name][reason] += 1
                    group = self._aliases[field.encoding]
                    if value not in group:
                        group[value] = REFERENCES[field.encoding] + str(len(group) + 1)

        self.spawns = {self._aliases['actor'][a]: n for a, n in prior.items()}
        for actor, (_, key) in self.state.labels.items():
            if actor in prior:
                self.spawns[key] = prior[actor]

    def recheck(self):
        self.inputs.recheck()
        if self.paths != numbered_sections(self.path):
            raise ReplayOutputError(self.path, 'section set changed', 'input_changed')

    def locate_file(self, offset):
        """Locate an exact original file boundary in packed mode."""
        if self.packed is None:
            raise ValueError('file offset requires packed mode')
        starts = self.packed.section_offsets
        section = bisect_right(starts, offset) - 1
        if section < 0:
            raise KeyError('negative offset')
        return self.book.locate(section, offset - starts[section])

    def alias(self, seq, namespace, value):
        if namespace == 'tag':
            return 'sentinel' if value == 255 else self._aliases[namespace][value]
        if value in (0, 0xffffffff):
            return 'zero' if value == 0 else 'sentinel'
        if namespace == 'actor' and value in self.state.labels:
            first, key = self.state.labels[value]
            if seq >= first:
                return key
        return self._aliases[namespace][value]

    def values(self, seq):
        fields = self.fields[self.book.codes[seq]]
        if not fields:
            return []
        return project(self.book.record(seq), fields, lambda k, n: self.alias(seq, k, n), **self._profile)

    def summary(self, *, raw=False):
        book = self.book
        typed = typed_bytes = 0
        variants = []
        for form, desc in zip(book.forms, self.layouts):
            count = book.variants[form]
            n = sum(f['end'] - f['start'] for f in desc['fields'])
            typed += count if n else 0
            typed_bytes += count * n
            variants.append(dict(**desc, count=count))
        summary = dict(
            schema_version=self.schema, recording=book.scope if raw else 'R1', private_bytes=raw,
            producer_build=None, server_tick=None, winner=None, duration_seconds=None,
            coverage=dict(sections=len(book.sections), records=len(book), ticks=book.tick_count,
                          opcodes=len({op for op, width in book.forms}), variants=len(book.forms),
                          bytes=book.size, framed=book.framed_bytes, unframed=book.unframed,
                          header_and_opcode_bytes=10 * len(book), typed_records=typed,
                          opaque_records=len(book) - typed, typed_payload_bytes=typed_bytes,
                          unparsed_payload_bytes=book.framed_bytes - 10 * len(book) - typed_bytes,
                          state_records=len(self.state.fields.at), review_records=len(self.state.fields.notes),
                          state_fields=dict(self.state.fields.counts)),
            framing_issues=book.issues, missing_sections=book.missing,
            clock=dict(status=book.clock.status, detail=book.clock.reason, projected=book.mapped,
                       reversals=book.reversals, gaps_before=list(book.gaps), gap_limit_seconds=MAX_GAP_SECONDS),
            buff_references=self.buff if book.clock.valid else None,
            players=self.state.profiles, progression=self.state.xp.summary(), variants=variants,
            sections=[asdict(section) for section in book.sections.values()])

        if self.packed:
            summary['packed'] = dict(section_offsets=list(self.packed.section_offsets), mode=self.packed.mode,
                                     end_requests=self.packed.end_requests, match_complete=None)
        if self.turrets:
            summary['wire_checks'] = None if not self.links else dict(
                scope='earlier_numeric_matches_only', counts=dict(self.links.counts),
                references=[dict(variant=v, fields=fields) for v, fields in self.prefix_checks.items()])
            summary['turrets'] = self.turrets.summary()
            summary['hero_vectors'] = dict(scope='section_snapshot_only', position_verified=False,
                                           checks=dict(self.vectors.checks))
            summary['interval_checks'] = self.intervals.summary()
            summary['base_levels'] = dict(scope='progression_candidate', latest=self.levels.seek(len(book) - 1))
        if self.training:
            summary['progression_evidence'] = self.training.summary()
        if self.combat:
            summary['combat_evidence'] = self.combat.summary()
        if self.status:
            summary['status_evidence'] = self.status.summary()
        if self.transitions:
            summary['transition_evidence'] = self.transitions.summary()
        if self.scores:
            summary['score_evidence'] = dict(self.scores.summary(), actor_context=self.actor_context.summary(),
                                             amounts=self.amounts.summary())
        if self.events:
            summary['event_evidence'] = self.events.summary()
        if self.encounters:
            summary['encounter_evidence'] = self.encounters.summary()
        if self.scales:
            summary['scale_evidence'] = self.scales.summary()
        if self.boundaries:
            summary['boundary_evidence'] = self.boundaries.summary()
        return summary

    def row(self, seq: int, *, snapshot=False, raw=False):
        """JSON-friendly record with exact source position and optional two-sided state."""
        position = self.book.position(seq)
        variant = self.book.codes[seq]
        desc = self.layouts[variant]
        row = dict(type='record', recording=self.book.scope if raw else 'R1',
                   **asdict(position), variant=variant, kind=desc['kind'],
                   fields=[dict(f, value=v) for f, v in zip(desc['fields'], self.values(seq), strict=True)],
                   unparsed=desc['unparsed'], writes=self.state.fields.at.get(seq, []),
                   notes=self.state.fields.notes.get(seq, []), progression=self.state.xp.trace.get(seq, []))
        for field in row['fields']:
            if field['encoding'] == 'actor':
                prior = self.spawns.get(field['value'])
                if prior is not None and prior < seq:
                    field['prior_spawn'] = prior
        if self.packed:
            row['file_offset'] = self.packed.section_offsets[position.section] + position.offset
        if self.links and self.links.rows[seq]:
            row['link'] = self.links.get(seq)
        if self.turrets:
            if seq in self.intervals.rows:
                row['interval'] = self.intervals.rows[seq]
            if seq in self.turrets.actions:
                row['turret_action'] = self.turrets.actions[seq]
            if snapshot:
                start = self.book.sections[position.section].start
                row['vector_samples'] = self.vectors.seek(seq, start, self.book.gaps)
                row.update(level_before=self.levels.seek(seq, before=True), level_after=self.levels.seek(seq))
                row.update(turret_before=self.turrets.seek(seq, before=True), turret_after=self.turrets.seek(seq))
        if self.training:
            if seq in self.training.rows:
                row['advancement'] = self.training.rows[seq]
            if snapshot:
                row.update(advancement_before=self.training.seek(seq, before=True),
                           advancement_after=self.training.seek(seq))
        if self.combat:
            if seq in self.combat.rows:
                row['combat'] = self.combat.rows[seq]
            if seq in self.combat.timing.rows:
                row['pool_timing'] = self.combat.timing.rows[seq]
            if snapshot:
                row.update(combat_before=self.combat.seek(seq, before=True), combat_after=self.combat.seek(seq))
        if snapshot:
            row.update(before=self.state.fields.seek(seq, before=True), after=self.state.fields.seek(seq))
        if self.status and seq in self.status.rows:
            row['status_evidence'] = self.status.rows[seq]
        if self.transitions and seq in self.transitions.rows:
            row['transition_evidence'] = self.transitions.rows[seq]
        if self.scores and (comparison := self.score_row(seq)):
            row['score_evidence'] = comparison
        if self.events and seq in self.events.rows:
            row['event_evidence'] = self.events.rows[seq]
        if self.encounters and (encounter := self.encounters.row(seq)):
            row['encounter_evidence'] = encounter
        if self.scales and seq in self.scales.rows:
            row['scale_evidence'] = self.scales.rows[seq]
        if self.boundaries and seq in self.boundaries.rows:
            row['boundary_evidence'] = self.boundaries.rows[seq]
        if raw:
            row['wire_hex'] = self.book.wire(seq).hex()
        return row

    def score_row(self, seq):
        operands = self.scores.rows.get(seq)
        context = self.actor_context.rows.get(seq)
        amounts = self.amounts.rows.get(seq)
        if not (context or amounts):
            return operands
        result = dict(operands or {})
        if context:
            result['context'] = context
        if amounts:
            result['amounts'] = amounts
        return result

    def score_indices(self):
        return sorted(self.scores.rows.keys() | self.actor_context.rows.keys() | self.amounts.rows.keys())

    def score_groups(self, seq):
        row = self.score_row(seq)
        if not row:
            return set()
        groups = {tag for field, tag in (('score', 'score-unit'), ('companion', 'score-pair'),
                  ('marker', 'score-marker'), ('forecast', 'assist-prediction'), ('share', 'assist-check'))
                  if field in row}
        amounts = row.get('amounts', {})
        if 'amount' in amounts:
            groups.add('amount-prior')
        if (amounts.get('amount', {}).get('reason')
                or any(amounts.get(k, {}).get('equal') is False for k in ('weight_check', 'count_check'))):
            groups.add('amount-review')
        context = row.get('context', {})
        if 'prior' in context:
            groups.add('actor-prior')
        if 'hold' in context:
            groups.add('actor-held')
        if 'check' in context:
            groups.add('actor-check')
            if not context['check']['equal']:
                groups.add('actor-difference')
        route = row.get('route', {})
        if 'marker' in route:
            groups.add('score-source')
            if route['raw_equal'] != route['marker_equal']:
                groups.add('score-change')
        elif route:
            groups.add('score-cs')
        if any(k in row for k in ('pair_hold', 'route_hold', 'held', 'assist_hold')):
            groups.add('score-held')
        if (row.get('companion', {}).get('status', 'match') != 'match'
                or row.get('subject', {}).get('equal') is False
                or row.get('share', {}).get('equal') is False
                or row.get('share', {}).get('weights_complete') is False
                or route.get('marker_equal', route.get('raw_equal')) is False):
            groups.add('score-mismatch')
        return groups

    def status_groups(self, seq):
        evidence = self.status.rows.get(seq)
        if not evidence:
            return set()
        groups = set()
        if 'input' in evidence:
            groups.add('source-input')
        if 'source' in evidence:
            check = evidence['source']
            if check['delay'] > 0:
                groups.add('delayed-source')
            if check['status'] == 'singleton':
                groups.add('source-singleton')
            if not check['original_equal'] or check['candidate_equal'] is False:
                groups.add('source-review')
        if 'status' in evidence:
            word = evidence['status']
            if word['role'] in ('signal', 'header'):
                groups.add('status-anchor')
            elif word['role'] in ('marker_445', 'marker_446'):
                groups.add('status-marker')
            elif word['role'] != 'unknown':
                groups.add('status-edit')
            if word['reason']:
                groups.add('status-held')
        for check in evidence.get('window', ()):
            groups.add('status-check')
            if check['reason']:
                groups.add('status-held')
            timer = check.get('timer', {})
            if timer and timer['predict_repeat'] != (check['repeat'] is not None):
                groups.add('status-presence-miss')
            if check['repeat'] is not None and check['group'] not in ('plain', 'edited'):
                groups.add('status-marker-repeat')
            if timer.get('rule') == 'renewal':
                groups.add('status-renewal')
            if 'quantity' in check:
                groups.add('status-quantity')
            if timer.get('close') is False or check.get('quantity', {}).get('equal') is False:
                groups.add('status-mismatch')
        if self.transitions:
            for rec in self.transitions.rows.get(seq, ()):
                k, t = rec['key'], rec['timing']
                if not k['reason'] and k['proposal'] != k['v5']:
                    groups.add('key-switch')
                if t['candidate'] is not None:
                    groups.add('timer-peer')
                if (k['before'] and k['after'] is False) or (t['before'] and t['after'] is False):
                    groups.add('transition-hurt')
                if k['reason'] or t['reason'] not in (None, 'no_later_signal'):
                    groups.add('transition-held')
        return groups

    def combat_match(self, seq, group):
        row = self.combat.rows.get(seq, {})
        if group == 'hp-change':
            return row.get('step', {}).get('changed', False)
        if group == 'hp-timing':
            return seq in self.combat.timing.rows
        if group == 'timing-distinct':
            return any(v['distinct'] for v in self.combat.timing.rows.get(seq, ()))
        if group == 'combat-mismatch':
            return row.get('review') in ('snapshot_mismatch', 'source_mismatch')
        return COMBAT_GROUPS[group] in row

    def select(self, *, start=0, stop=None, section=None, tick=None, opcodes=(), payload_length=None,
               kind=None, group=None, reference=None, family=None, state_field=None, index=None):
        """Intersect filters without changing global row numbers or state context."""
        if stop is None:
            stop = len(self.book)
        if not 0 <= start <= stop <= len(self.book):
            raise IndexError('invalid range')
        if section is not None:
            part = self.book.sections[section]
            start, stop = max(start, part.start), min(stop, part.stop)
        if tick is not None:
            a, b = self.book.tick_bounds(tick)
            start, stop = max(start, a), min(stop, b)
        if group not in (None, 'opaque', 'typed', 'residual', 'state', 'xp', 'unchanged', 'review', 'turret', 'linked', 'drift',
                          *PROGRESSION_GROUPS, *COMBAT_GROUPS, *STATUS_GROUPS, *TRANSITION_GROUPS, *SCORE_GROUPS, *EVENT_GROUPS,
                          *ENCOUNTER_GROUPS, *SCALE_GROUPS, *BOUNDARY_GROUPS):
            raise ValueError('unknown group')
        if group in BOUNDARY_GROUPS and not self.boundaries:
            raise ValueError('filter needs boundary evidence')
        if group in SCALE_GROUPS and not self.scales:
            raise ValueError('filter needs scale evidence')
        if group in ENCOUNTER_GROUPS and not self.encounters:
            raise ValueError('filter needs encounter evidence')
        if group in EVENT_GROUPS and not self.events:
            raise ValueError('filter needs event evidence')
        if group in SCORE_GROUPS and not self.scores:
            raise ValueError('filter needs score evidence')
        if group in TRANSITION_GROUPS and not self.transitions:
            raise ValueError('filter needs transition evidence')
        if group in STATUS_GROUPS and not self.status:
            raise ValueError('filter needs status evidence')
        if group in COMBAT_GROUPS and not self.combat:
            raise ValueError('filter needs combat evidence')
        if group in PROGRESSION_GROUPS and not self.training:
            raise ValueError('filter needs progression evidence')
        if group in ('turret', 'linked', 'drift') and not self.evidence:
            raise ValueError('filter needs field evidence')
        valid = {i for i, desc in enumerate(self.layouts)
                 if (not opcodes or desc['opcode'] in opcodes)
                 and (payload_length is None or payload_length == desc['payload_length'])
                 and (kind is None or desc['kind'] == kind)
                 and (family is None or desc['reference_family'] == family)
                 and (group != 'opaque' or not desc['fields'])
                 and (group != 'typed' or desc['fields'])
                 and (group != 'residual' or desc['unparsed'])}
        indices = range(start, stop)
        if group in ENCOUNTER_GROUPS:
            indices = (seq for seq in self.encounters.indices() if start <= seq < stop)
        elif group in BOUNDARY_GROUPS:
            indices = (i for i in self.boundaries.rows if start <= i < stop and group in self.boundaries.groups(i))
        elif group in SCALE_GROUPS:
            indices = (seq for seq in self.scales.rows if start <= seq < stop and group in self.scales.groups(seq))
        for seq in indices:
            if group in ENCOUNTER_GROUPS and group not in self.encounters.groups(seq):
                continue
            if self.book.codes[seq] not in valid:
                continue
            if group in EVENT_GROUPS and group not in self.events.groups(seq):
                continue
            if group in SCORE_GROUPS and group not in self.score_groups(seq):
                continue
            if group in PROGRESSION_GROUPS and not self.training.rows.get(seq, {}).get(PROGRESSION_GROUPS[group]):
                continue
            if (group in STATUS_GROUPS or group in TRANSITION_GROUPS) and group not in self.status_groups(seq):
                continue
            if group in COMBAT_GROUPS and not self.combat_match(seq, group):
                continue
            if group == 'drift':
                window = self.intervals.rows.get(seq)
                if (not window or all(window['equal'])) and not any(
                        op == 'check' and not all(agreement)
                        for _, op, _, agreement in self.state.xp.trace.get(seq, ())):
                    continue
            if group == 'linked' and (not self.links or self.links.sources[seq] < 0):
                continue
            if group == 'turret' and seq not in self.turrets.actions:
                continue
            if group == 'state' and seq not in self.state.fields.at:
                continue
            if group == 'review' and seq not in self.state.fields.notes:
                continue
            if group == 'xp' and seq not in self.state.xp.trace:
                continue
            if group == 'unchanged' and not any(w[-1] == 'unchanged' for w in self.state.fields.at.get(seq, ())):
                continue
            if state_field:
                if group == 'review':
                    if not any(f == state_field for f, _ in self.state.fields.notes[seq]):
                        continue
                elif not any(w[1] == state_field and (group != 'unchanged' or w[-1] == 'unchanged')
                             and (not reference or w[0] == reference)
                             for w in self.state.fields.at.get(seq, ())):
                    continue
            if index is not None:
                desc = self.layouts[self.book.codes[seq]]
                if desc['kind'] not in ('attribute_operand', 'resource_operand', 'state_bits'):
                    continue
                field = next(f for f in desc['fields'] if f['name'] == 'index')
                if self.book.wire(seq)[10 + field['start']] != index:
                    continue
            if reference and reference not in self.values(seq):
                continue
            yield seq
