"""Typed wire projections for the record inspector, never gameplay attribution.

Field offsets are payload-relative. Content length includes two opcode bytes.
Only allowlisted fields from exact layouts leave the reader. In particular
replay names, network identifiers, opaque trailers and unconsumed bytes never
become part of a default projection.
"""

from functools import lru_cache
import json
import math
from pathlib import Path
import struct
from typing import NamedTuple

from vg.analysis.native_event_fields import EXPECTED_CONTENT_LENGTH, decode_fields
from vg.core.native_inventory import PAYLOAD_LENGTHS
from vg.core.vgr_records import VGRRecord


REFERENCE = Path(__file__).parents[1] / 'docs' / 'event_semantics_2026-10-04.json'
TYPES = {'f32': '>f', 'u32': '>I', 'u16': '>H', 'u8': '>B',
         'actor': '>I', 'item': '>I', 'lookup': '>I', 'tag': '>B', 'status': '>I', 'pair_key': '>I', 'projectile': '>I'}
REFERENCES = {'actor': 'A', 'item': 'I', 'lookup': 'K', 'tag': 'T', 'status': 'B', 'pair_key': 'E', 'projectile': 'J'}


class Field(NamedTuple):
    name: str
    offset: int
    encoding: str
    native_key: str = ''

    @property
    def end(self):
        return self.offset + struct.calcsize(TYPES[self.encoding])


_ACTOR = Field('actor', 0, 'actor', 'ref0')
_INSTANCE = Field('instance', 4, 'item', 'native_item_instance_id')
_VALUE = Field('operand', 8, 'f32', 'value')
_KEY = Field('lookup', 4, 'lookup', 'native_lookup_key')
_SPAWN = (Field('definition', 0, 'u32'), Field('actor', 8, 'actor'))

# Native-event projections share decode_fields and its length gates. For
# unresolved mode-dependent arguments only the unconditional prefix is exposed.
_NATIVE = {
    0x03f1: ('end_request', (Field('requested_team', 0, 'u32', 'native_requested_team_raw'),
                             Field('reason', 4, 'u8', 'native_end_reason'))),
    0x040b: ('destroy_request', (_ACTOR,)),
    0x041c: ('attribute_operand', (_ACTOR, _VALUE, Field('index', 12, 'u8', 'native_index'),
                                    Field('layer', 13, 'u8', 'native_layer'), Field('mode', 14, 'u8'))),
    0x041d: ('resource_operand', (_ACTOR, Field('operand', 4, 'f32', 'value'),
                                  Field('index', 8, 'u8', 'native_index'), Field('mode', 9, 'u8'))),
    0x041e: ('impact_operand', (_ACTOR, Field('source_ref', 4, 'actor', 'ref1'), _VALUE,
                                Field('code', 12, 'u16', 'native_code_raw'))),
    0x0428: ('cooldown_operand', (_ACTOR, _KEY, _VALUE, Field('mode', 12, 'u8', 'native_mode_raw'))),
    0x0429: ('charge_operand', (_ACTOR, Field('slot', 4, 'u32', 'native_ability_slot_index'),
                                Field('unsigned_operand', 8, 'u32', 'native_operand_raw'),
                                Field('mode', 12, 'u8', 'native_mode_raw'))),
    0x042b: ('state_bits', (_ACTOR, Field('index', 4, 'u8', 'native_index'),
                            Field('bits', 5, 'u8', 'native_state_bits'), Field('mask_a', 6, 'u8', 'native_mask_a'),
                            Field('mask_b', 7, 'u8', 'native_mask_b'))),
    0x0430: ('death_action', (Field('victim_ref', 0, 'actor', 'native_victim_id'),
                              Field('source_ref', 4, 'actor', 'native_source_raw'))),
    0x0431: ('conditional_state_request', (_ACTOR,)),
    0x0448: ('activation_request', (Field('instance', 0, 'item', 'native_item_instance_id'),)),
    0x044c: ('activation_message', (_ACTOR, _INSTANCE, Field('mode', 20, 'u8', 'native_activation_mode'))),
    0x044d: ('sell_request', (_ACTOR, _INSTANCE)),
    0x048a: ('cooldown_sync_operand', (_ACTOR, _KEY, _VALUE,
                                       Field('config', 12, 'f32', 'native_config_value'),
                                       Field('charge_input', 16, 'u8', 'native_charge_setter_input'),
                                       Field('creation_input', 17, 'u8', 'native_base_charge_creation_input'))),
}
_LAYOUTS = {(op, EXPECTED_CONTENT_LENGTH[op] - 2): (name, fields, 'native_event_fields')
            for op, (name, fields) in _NATIVE.items()}
_LAYOUTS[0x046f, 69] = 'clock_anchor', (Field('game_clock', 64, 'f32'),), 'native_query'
for _width in (216, 222):
    _LAYOUTS[0x03ee, _width] = ('roster', (Field('actor', 160, 'actor'), Field('definition', 164, 'u32'),
                                           Field('team_byte', 210, 'u8')), 'native_roster')

# XP_BASELINE_DELTA and XP_HERO_LEVELS describe this bounded model only.
_LAYOUTS[0x0434, 14] = ('level_request', (Field('actor', 0, 'actor'), Field('requested_delta', 4, 'u32')),
                         'XP_HERO_LEVELS')
# buff_status/README.md documents an actor-reference prefix. Compare
# the two words to earlier actor numbers without choosing a direction or
# asserting application, duration or lifetime. 043e/22 and 043f/38 stay opaque by default.
_LAYOUTS[0x043f, 34] = ('buff_reference_words', (Field('first_ref', 0, 'actor'),
                                                Field('second_ref', 4, 'actor')),
                         'buff_status / numeric references')
_HERO = _SPAWN + tuple(Field(name, offset, 'f32') for offset, name in (
    (286, 'gold_balance'), (290, 'net_worth'), (294, 'base_level'),
    (298, 'kills'), (302, 'deaths'), (306, 'assists'), (310, 'minion_kills'),
    (318, 'xp_progress'), (322, 'base_required'))) + (
        Field('gate', 326, 'u32'), Field('item_count', 350, 'u32'), Field('loop', 705, 'u32'))
for _code, (_kind, _fields) in {
    0x03f2: ('spawn', _SPAWN),
    0x03f3: ('hero_snapshot', _HERO),
    0x043d: ('grant_operand', (_ACTOR, Field('definition', 4, 'u32'), Field('instance', 8, 'item'))),
    0x0444: ('stack_operand', (_ACTOR, _INSTANCE, Field('quantity_word', 8, 'u32'))),
    0x044b: ('consume_operand', (_ACTOR, _INSTANCE)),
}.items():
    for _width in PAYLOAD_LENGTHS[_code]:
        _LAYOUTS[_code, _width] = (_kind, _fields, 'player_state + XP_BASELINE_DELTA'
                                   if _code == 0x03f3 else 'native_inventory')


# The evidence profile is opt-in. Every row is a byte projection rather
# than a success, credit, trajectory, buff lifetime or target assignment.
_PAIR = (Field('first_ref', 0, 'actor'), Field('second_ref', 4, 'actor'))
_TAG = Field('motion_key', 0, 'tag')


def _vector(at, count=3):
    return tuple(Field(f'component_{i + 1}', at + i * 4, 'f32') for i in range(count))


_EVIDENCE = {
    (0x03f8, 9): ('motion_pair', (_TAG, *_vector(1, 2)), 'same-time snapshot byte + pair recurrence'),
    (0x03f8, 14): ('motion_pair', (_TAG, *_vector(1, 2)), 'compact byte + pair recurrence'),
    (0x03f9, 14): ('motion_triple', (_TAG, *_vector(1)), 'compact byte + finite component probes'),
    (0x03fa, 22): ('reference_triple', (*_PAIR, *_vector(8)), 'same-tick triple comparison'),
    (0x03fb, 22): ('stop_triple', (_PAIR[0], *_vector(4)), 'same-tick triple comparison'),
    (0x0415, 14): ('ability_words', _PAIR, 'earlier spawn numbers'),
    (0x0419, 30): ('reference_word', (_PAIR[1],), 'earlier spawn numbers at +4'),
}
for _form in ((0x040d, 22), (0x040e, 30), (0x040f, 46), (0x0410, 22)):
    _EVIDENCE[_form] = ('paired_word', (Field('pair_key', 0, 'pair_key'),),
                        'ordered same-section key comparison')
for _width in (122, 126):
    _EVIDENCE[0x03f2, _width] = (
        'spawn', (*_SPAWN, *_vector(12), Field('snapshot_operand', 36, 'f32'),
                  Field('motion_key', 116, 'tag'), Field('snapshot_flag', 118, 'u8'),
                  Field('side_byte', 121, 'u8')), 'spawn + motion and map checks')
for _width in (746, 750):
    _EVIDENCE[0x03f3, _width] = (
        'hero_snapshot', (*_SPAWN, Field('side_byte', 15, 'u8'), *_vector(18), *_HERO[len(_SPAWN):],
                          Field('motion_key', 745, 'tag')), 'player_state + XP + component comparison')
for _form in ((0x043e, 22), (0x043f, 34), (0x043f, 38)):
    _EVIDENCE[_form] = ('status_words', (*_PAIR, Field('status_key', 10, 'status')),
                        'earlier spawn numbers + status-key comparison')
for _opcode in (0x0441, 0x0443, 0x0445):
    _EVIDENCE[_opcode, 14] = ('status_update_words', (_PAIR[0], Field('status_key', 4, 'status')),
                              'same-section reference and status key')
for _form in ((0x0403, 22), (0x0409, 22), (0x0416, 22), (0x0424, 6), (0x042c, 6), (0x0432, 22),
              (0x041a, 14), (0x041b, 14), (0x043c, 14)):
    _EVIDENCE[_form] = ('reference_word', (_PAIR[0],), 'earlier spawn numbers')


# Separate profile. The three ordered selector words are critical: an
# observed selector of e.g. 8 may index the third counter, never slot 8
# in a three-element array. Bytes after the two grant operands stay opaque.
_PROGRESSION = {
    (0x043a, 14): ('skill_grant', (_ACTOR, Field('selector', 4, 'u32')),
                   'progression_rewards / ordered counter checks'),
}
for _width in (746, 750):
    _kind, _fields, _source = _EVIDENCE[0x03f3, _width]
    _extra = tuple(Field(f'{name}_{i}', start + i * 4, 'u32')
                   for name, start in (('selector', 554), ('rank_word', 566)) for i in range(3))
    _PROGRESSION[0x03f3, _width] = (
        _kind, tuple(sorted(_fields + _extra, key=lambda f: f.offset)),
        _source + ' + selector and rank checks')


# Combat is also opt-in. Keep every older prefix unchanged. The extra
# health words are observations, not a promise that the action applied.
_COMBAT = {
    (0x0425, 6): ('target_word', (Field('target_ref', 0, 'actor'),), 'combat / target word'),
}


def _extend(form, extra, source):
    name, fields, _ = _PROGRESSION.get(form) or _EVIDENCE.get(form) or _LAYOUTS[form]
    _COMBAT[form] = name, tuple(sorted(fields + extra, key=lambda f: f.offset)), source


for _width in (746, 750):
    _extend((0x03f3, _width), tuple(Field(key, offset, 'f32') for offset, key in (
        (42, 'health_word'), (46, 'capacity_base'), (50, 'capacity_bonus'),
        (54, 'capacity_scale'), (58, 'alternate_pool'), (338, 'pool_4'),
        (342, 'pool_4_mirror'), (346, 'pool_5'))), 'hero observation / resource and capacity checks')
for _width in (122, 126):
    _extend((0x03f2, _width), (Field('entity_control_word', 40, 'f32'),),
            'entity +36 scalar vs adjacent +40 control')
_extend((0x041d, 14), (Field('presentation_a', 10, 'u8'), Field('presentation_b', 11, 'u8')),
        'resource_wire / raw flags')
_extend((0x041e, 22), (Field('presentation_a', 14, 'u8', 'native_byte14_raw'),
                       Field('presentation_b', 15, 'u8', 'native_byte15_raw')), 'impact_wire / raw flags')
_extend((0x0415, 14), (Field('ability_index', 8, 'u8'),), 'play / target prefix')
_extend((0x0416, 22), (*_vector(4), Field('ability_index', 16, 'u8')), 'play / vector prefix')
_extend((0x041a, 14), (Field('original_slot', 4, 'u32'), Field('replacement_slot', 8, 'u32'),
                       Field('override_control', 12, 'u8')), 'combat / override proposal')
_extend((0x041b, 14), (Field('original_slot', 4, 'u32'),), 'combat / override clear proposal')
_extend((0x0424, 6), (Field('request_flag', 4, 'u8'),), 'combat / target request')
_extend((0x0432, 22), _vector(4), 'respawn_recall / vector prefix')

for (_op, _width, _components, _tags) in ((0x040d, 22, 1, 3), (0x040e, 30, 4, 2),
                                              (0x040f, 46, 8, 2)):
    _at = 8 + _components * 4
    _extend((_op, _width), (
        Field('effect_key', 4, 'projectile'), *_vector(8, _components),
        Field('short_word', _at, 'u16'),
        *(Field(f'compact_tag_{i+1}', _at + 2 + i, 'tag') for i in range(_tags))),
        'projectile prefix / earlier section-local tags')
_extend((0x0410, 22), (*_vector(4), Field('control_byte', 16, 'u8')),
        'detonation prefix / final byte unresolved')


# v5 fields are width-gated independently of older dictionary variants.
# Preserve the exact half bits even when no finite numeric value exists.
_STATUS = {}
for _form in ((0x043e, 22), (0x043f, 34), (0x043f, 38)):
    _extra = (Field('timer_bits', 8, 'u16'), Field('type_word', 14, 'u16'))
    if _form[1] != 22:
        _extra += (Field('quantity_word', 16, 'u16'),)
    _kind, _fields, _ = _EVIDENCE[_form]
    _STATUS[_form] = (_kind, tuple(sorted(_fields + _extra, key=lambda f: f.offset)),
                      'status / repeated header comparison')
for _opcode, _name, _encoding in ((0x0441, 'timer_operand', 'f32'), (0x0443, 'quantity_word', 'u32'),
                                  (0x0445, 'marker_word', 'u32'), (0x0446, 'marker_word', 'u32'),
                                  (0x0447, 'subtract_word', 'u32')):
    _STATUS[_opcode, 14] = ('status_update_words', (_PAIR[0], Field('status_key', 4, 'status'),
                                                    Field(_name, 8, _encoding)),
                            'status / same-section edit comparison')


_TRANSITIONS = {}
for _width in (34, 38):
    _form = 0x043f, _width
    _kind, _fields, _ = _STATUS[_form]
    _TRANSITIONS[_form] = (_kind, _fields + (Field('operand_18', 18, 'f32'), Field('operand_22', 22, 'f32')),
                           'adjacent status words / unnamed binary32 candidates')


def _shape(form, evidence, progression, combat, status, transitions):
    if transitions and form in _TRANSITIONS:
        return _TRANSITIONS[form]
    status = status or transitions
    if status and form in _STATUS:
        return _STATUS[form]
    combat = combat or status
    if combat and form in _COMBAT:
        return _COMBAT[form]
    if (progression or combat) and form in _PROGRESSION:
        return _PROGRESSION[form]
    if (evidence or progression or combat) and form in _EVIDENCE:
        return _EVIDENCE[form]
    return _LAYOUTS.get(form, (None, (), None))


@lru_cache(maxsize=1)
def _reference():
    atlas = json.loads(REFERENCE.read_bytes())
    return {int(e['opcode'], 16): (e['name']['value'], e['semantic_status'], e['family'],
                                   {v['payload_bytes'] for v in e['variants'] if v['domain'] == 'recorded'})
            for e in atlas['events']}


def layout(opcode, width, *, evidence=False, progression=False, combat=False, status=False, transitions=False):
    status = status or transitions
    kind, fields, source = _shape((opcode, width), evidence, progression, combat, status, transitions)
    name, ref_status, family, lengths = _reference().get(opcode, (None, 'outside_reference', None, set()))
    unparsed = []
    offset = 0
    for field in fields:
        if offset < field.offset:
            unparsed.append([offset, field.offset])
        offset = field.end
    if offset < width:
        unparsed.append([offset, width])
    result = dict(opcode=opcode, payload_length=width, kind=kind, source=source,
                reference_name=name, reference_family=family, reference_status=ref_status, historical_length=width in lengths,
                fields=[dict(name=f.name, start=f.offset, end=f.end, encoding=f.encoding) for f in fields],
                unparsed=unparsed)
    combat = combat or status
    if ((status and (opcode, width) in _STATUS)
            or (combat and (opcode, width) in _COMBAT)
            or ((progression or combat) and (opcode, width) in _PROGRESSION)
            or ((evidence or progression or combat) and (opcode, width) in _EVIDENCE)):
        result['projection'] = 'wire_candidate'
    return result


def wire_fields(form, *, evidence=False, progression=False, combat=False, status=False, transitions=False):
    return _shape(form, evidence, progression, combat, status, transitions)[1]


def project(record: VGRRecord, fields, alias, *, evidence=False, progression=False, combat=False, status=False, transitions=False):
    """Return wire values aligned to a variant's fields, omitting raw identifiers."""
    if (record.content_length != 2 + len(record.payload)
            or fields != wire_fields((record.opcode, len(record.payload)), evidence=evidence,
                                     progression=progression, combat=combat, status=status,
                                     transitions=transitions)):
        raise ValueError('fields require an exact wire layout')
    native = decode_fields(record) if record.opcode in _NATIVE else {}
    values = []
    for field in fields:
        if field.native_key and native:
            value = native[field.native_key]
        else:
            value = struct.unpack_from(TYPES[field.encoding], record.payload, field.offset)[0]
        if field.encoding in REFERENCES:
            value = alias(field.encoding, value)
        if isinstance(value, float) and not math.isfinite(value):
            value = None
        values.append(value)
    return values
