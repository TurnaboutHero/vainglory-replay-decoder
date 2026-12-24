"""A deliberately small view of one in-memory, audited recording."""
from collections import Counter
import struct
import unicodedata

from vg.analysis.final_screen_checks import end_request_timeline
from vg.core.native_inventory import PAYLOAD_LENGTHS, read_native_inventory
from vg.core.native_query import AuditedFrames, GameTime
from vg.core.native_roster import read_native_roster
from vg.core.native_stats import read_native_stats
from vg.core.recorded_mode import nominal_layout, recorded_game_mode
from vg.core.stat_evidence import end_match_requests
from vg.core.vgr_records import iter_records, VGRRecordError
from vg.decoder_v2.export_roster import framed_group
from vg.decoder_v2.player_state import checked_reader_results
from vg.decoder_v2.timeline_checks import MAX_GAP_SECONDS


MAX_FILES = 256
MAX_BYTES = 32 * 1024 * 1024
MAX_RECORDS = 1_000_000
MAX_ROSTERS = 4096
MAX_SPAWNS = 65_536
MAX_SECONDS = 59_999
_FIELDS = ('kills', 'deaths', 'assists', 'minion_kills')


class Refusal(ValueError):
    """Only a fixed, localizable reason may cross the worker boundary."""


def _preflight(parts):
    """Bound allocations *before* constructing the native reader's record tuples.

    This viewer requires a full, stable roster in each section. Matching file
    names or a continuous clock on their own cannot establish membership.
    """
    if not 1 <= len(parts) <= MAX_FILES or sum(map(len, parts)) > MAX_BYTES:
        raise Refusal('limit')
    if len(set(parts)) != len(parts):
        raise Refusal('duplicate')
    total = roster_rows = spawns = selections = ends = 0
    members = {}
    names = {}
    layouts = set()
    for index, data in enumerate(parts):
        if not data:
            raise Refusal('malformed')
        here = set()
        definitions = []
        anchors = []
        for rec in iter_records(data):
            total += 1
            if total > MAX_RECORDS:
                raise Refusal('complex')
            if rec.opcode == 0x046f:
                if anchors:
                    raise Refusal('clock')
                anchors.append(rec)
            elif rec.opcode == 0x03f1:
                ends += 1
                if ends > 1:
                    raise Refusal('ending')
            elif rec.opcode in (0x03f2, 0x03f3):
                spawns += 1
                if spawns > MAX_SPAWNS:
                    raise Refusal('complex')
                if len(rec.payload) not in PAYLOAD_LENGTHS[rec.opcode]:
                    raise Refusal('roster')
                definitions.append(struct.unpack_from('>I4xI', rec.payload))
            elif rec.opcode == 0x03e9:
                selections += 1
                if selections > MAX_ROSTERS:
                    raise Refusal('complex')
            elif rec.opcode == 0x03ee:
                roster_rows += 1
                if roster_rows > MAX_ROSTERS:
                    raise Refusal('complex')
                p = rec.payload
                if len(p) not in (216, 222):
                    raise Refusal('roster')
                actor, definition = struct.unpack_from('>II', p, 160)
                pair = (definition, p[210])
                if not 0 < actor < 0xffffffff:
                    raise Refusal('roster')
                if (index and actor not in members) or members.get(actor, pair) != pair:
                    raise Refusal('mixed')
                members[actor] = pair
                # Allow an initially blank display name. Never join on a name.
                label = bytes(p[:64]).split(b'\0', 1)[0]
                if label and names.setdefault(actor, label) != label:
                    raise Refusal('mixed')
                here.add(actor)
        if not here and not index:
            raise Refusal('no_roster')
        if here != members.keys():
            raise Refusal('mixed')
        # Spawns can precede their roster row. Check all source sections, but
        # only observations inside the query can populate the scoreboard.
        for definition, actor in definitions:
            if actor in members and members[actor][0] != definition:
                raise Refusal('mixed')
        if not anchors or len(anchors[0].payload) != 69:
            raise Refusal('clock')
        layouts.add(recorded_game_mode(anchors))
    if len(layouts) != 1:
        raise Refusal('mixed')
    size, _ = nominal_layout(layouts.pop())
    if size is None:
        raise Refusal('mode')
    if Counter(team for _, team in members.values()) != {1: size, 2: size}:
        raise Refusal('roster')
    return size, members


def _position(query):
    """Count section-local timestamp groups and find a safe restart after gaps."""
    tick = -1
    prior = restart = None
    for i, frame in enumerate(query.frames):
        for record in frame.records:
            if not query.includes(frame, record):
                # An as-of request cannot silently use a stale left edge of a gap.
                if prior is None or record.timestamp <= prior:
                    raise Refusal('ambiguous_time')
                projected_delta = frame.game_time(record.timestamp) - query.applied_game_time
                if (max(record.timestamp - prior, projected_delta) > MAX_GAP_SECONDS
                        and query.applied_game_time != query.cutoff.seconds):
                    raise Refusal('gap')
                return tick, prior, restart
            if prior is not None and record.timestamp - prior > MAX_GAP_SECONDS:
                # Only a whole subsequent section can supply another independent
                # baseline. Never start with a partial snapshot or relative add.
                restart = i if record.offset == 0 else i + 1
            if record.offset == 0 or record.timestamp != prior:
                tick += 1
            prior = record.timestamp
    return tick, prior, restart


def _values(frames, members):
    """Require one common boundary and corroboration in this exact prefix."""
    q = frames.query
    roster = read_native_roster(frames, q.cutoff)
    if roster.record_boundary != q.record_boundary or {p.entity_id for p in roster.players} != members.keys():
        raise Refusal('roster')
    rows = {}
    for p in roster.players:
        team = {'left': 1, 'right': 2}.get(framed_group(p))
        if not team or p.actor_identity_status != 'corroborated':
            raise Refusal('roster')
        rows[p.entity_id] = (team, p.name, p.hero_name)
    stats = read_native_stats(frames, rows, q.cutoff, allow_partial=True)
    accepted, _ = checked_reader_results(stats, rows, q.record_boundary)
    inventory = read_native_inventory(frames, rows, q.cutoff)
    held = {}
    if (inventory.record_boundary == q.record_boundary
            and len(inventory.players) == len(rows)
            and {p.entity_id for p in inventory.players} == rows.keys()):
        held = {p.entity_id: p.items for p in inventory.players if p.valid}
    values = {}
    for actor in rows:
        stat = accepted.get(actor)
        counts = [getattr(stat, field, None) for field in _FIELDS]
        # Include hidden slots, order, instance and quantity in any gap check.
        values[actor] = (*counts, held.get(actor))
    return rows, values


def _recheck(sections, cutoff, boundary, members, values):
    """Intersect a fresh suffix decode with the full-prefix observations."""
    check = {}
    if sections:
        suffix = AuditedFrames(sections, cutoff)
        if suffix.query.valid and suffix.query.record_boundary == boundary:
            try:
                _, check = _values(suffix, members)
            except Refusal:
                pass  # The main prefix still supplies identity, but no reliable values.
    for actor, fields in values.items():
        other = check.get(actor)
        values[actor] = tuple(v if other and other[i] == v else None for i, v in enumerate(fields))


def _label(name):
    if (name and name.strip() and
            all(not unicodedata.category(c).startswith('C') and c not in '\u2028\u2029' for c in name)):
        return name
    return None


def _teams(rows, values, names):
    teams = [dict(team=n, players=[]) for n in (1, 2)]
    for i, (actor, (team, name, hero)) in enumerate(rows.items(), 1):
        *counts, held = values[actor]
        # Keep each counter and even a five-player sum exact in JavaScript.
        k, d, a, cs = (v if type(v) is int and 0 <= v <= (2**53 - 1) // 5 else None
                       for v in counts)
        items = None if held is None else [
            dict(name=item.name, quantity=item.quantity) for item in held if not item.hud_hidden]
        teams[team - 1]['players'].append(dict(
            key=f'P{i}', name=_label(name) if names else None, hero=hero,
            kills=k, deaths=d, assists=a, cs=cs, items=items))
    for team in teams:
        kills = [p['kills'] for p in team['players']]
        team['kills'] = None if None in kills else sum(kills)
    return teams


def scoreboard(parts: list[bytes] | tuple[bytes, ...], *, seconds=None, names=False) -> dict:
    """Return only display fields. Caller supplies one numerically ordered family."""
    if seconds is not None and (type(seconds) is not int or not 0 <= seconds <= MAX_SECONDS):
        raise Refusal('time')
    if type(names) is not bool:
        raise Refusal('input')
    try:
        size, members = _preflight(parts)
    except VGRRecordError:
        raise Refusal('malformed') from None
    cutoff = None if seconds is None else GameTime(seconds)
    sections = tuple(enumerate(parts))
    frames = AuditedFrames(sections, cutoff)
    q = frames.query
    if not q.valid:
        raise Refusal({'mixed_segments': 'mixed', 'out_of_coverage': 'range',
                       'malformed_records': 'malformed', 'ambiguous_game_time': 'ambiguous_time'}
                      .get(q.status, 'clock'))
    request, end = end_request_timeline(q, end_match_requests(frames), None)
    if end['status'] != 'missing' and (
            request is None or request.frame_index != len(parts) - 1
            or end['boundary']['following_later_time']):
        raise Refusal('ending')
    tick, record_time, restart = _position(q)
    rows, values = _values(frames, members)
    position, projected = q.record_boundary, q.applied_game_time
    del frames, q  # Bound peak memory before an optional second native read.
    if restart is not None:
        _recheck(sections[restart:], cutoff, position, members, values)
    return dict(schema='vgr.scoreboard.v1', team_size=size, sections=len(parts),
                tick=tick, record_seconds=record_time, game_seconds=projected,
                requested_seconds=seconds, gap=restart is not None,
                ending='not_evaluated' if cutoff else 'request' if request else 'missing',
                teams=_teams(rows, values, names), winner=None, duration_seconds=None)
