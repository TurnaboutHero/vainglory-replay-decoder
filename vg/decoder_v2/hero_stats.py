"""Descriptive observations within one roster size, mode, stage and version stratum."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from itertools import combinations

from vg.core.vgr_catalog import KOREAN_NAMES

from .comparison_stats import FIELDS, _metric
from .hero_windows import CHECKPOINTS, GAME_TARGETS, RATES


@dataclass(frozen=True)
class Entry:
    recording: int  # private relational key inside a single, already resolved SQLite read transaction
    game: dict
    mode: str | None
    version: str | None
    patch: str | None
    windows: list
    mapped: list


def _summary(values, checked=0):
    observed = [v for v in values if v is not None]
    return dict(**_metric(values), checked=checked, minimum=min(observed, default=None),
                maximum=max(observed, default=None))


def holdings(rows):
    """One incidence per player and definition. Preserve individual slot quantities in bags."""
    labels = defaultdict(set)
    singles, pairs, slots, bags = Counter(), Counter(), Counter(), Counter()
    missing = unstable = 0
    for p in rows:
        if p['items'] is None:
            missing += 1
            continue
        if p['item_state'] not in ('baseline', 'change', 'resumed', 'return'):
            unstable += 1
            continue
        bag = defaultdict(list)
        for item in p['items']:
            k = item['definition_id']
            if item['name']:
                labels[k].add(item['name'].strip())
            bag[k].extend(item['quantities'])
        keys = sorted(bag)
        singles.update(keys)
        pairs.update(combinations(keys, 2))
        slots.update({k: len(bag[k]) for k in keys})
        bags[tuple((k, tuple(sorted(bag[k]))) for k in keys)] += 1

    def ordered(counts):
        return sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))

    def name(k):
        return next(iter(labels[k])) if len(labels[k]) == 1 else None

    return dict(n=sum(bags.values()), missing=missing, unstable=unstable, empty=bags[()],
                items=[dict(definition_id=k, name=name(k), slots=slots[k], holders=n)
                       for k, n in ordered(singles)],
                pairs=[dict(ids=list(ids), holders=n) for ids, n in ordered(pairs)],
                bags=[dict(holders=n, items=[dict(definition_id=k, name=name(k), quantities=list(q))
                                             for k, q in bag]) for bag, n in ordered(bags)])


def _window(members, pos, target):
    people, teams = [], {}
    for entry, p in members:
        sample = entry.windows[pos]
        if sample['target'] != target:
            raise ValueError('inconsistent_checkpoints')
        # No slot at this time is still an expected observation.
        if sample['at'] is None:
            person = team = {}
        else:
            person = next(x for x in sample['players'] if x['key'] == p['key'])
            team = next(x for x in sample['teams'] if x['team'] == p['team'])
        people.append(person)
        teams[entry.recording, p['team']] = team
    fields = {k: _summary([p.get(k) for p in people]) for k in (*RATES, *RATES.values())}
    margins = {k: _summary([t.get(k) for t in teams.values()]) for k in ('gold_gap', 'kill_gap')}
    return dict(target=target, **fields, **margins)


def _mapped(members, pos, target):
    rows, known = [], set()
    unavailable = Counter()
    for entry, p in members:
        sample = entry.mapped[pos]
        if sample['target'] != target:
            raise ValueError('inconsistent_checkpoints')
        if sample['at'] is None:
            unavailable[sample['reason']] += 1
        else:
            known.add(entry.recording)
            rows.append(next(x for x in sample['players'] if x['key'] == p['key']))
    return dict(target=target, mapped_rows=len(rows), mapped_recordings=len(known),
                unavailable=dict(sorted(unavailable.items())), inventory=holdings(rows))


def _hero(hero, members, total, incomplete):
    teams = defaultdict(set)
    for entry, player in members:
        teams[entry.recording].add(player['team'])
    sides = sum(map(len, teams.values()))
    # A missing roster slot could hide a hero's presence. Known presences
    # remain usable even when a different slot in the same game is unknown.
    unresolved = len(incomplete.difference(teams))
    rows = [p for _, p in members]
    metrics = {k: _summary([p['metrics'][k] for p in rows],
                           sum(p['metrics'][k] is not None and k in p['screen_fields'] for p in rows))
               for k in (*FIELDS, 'slots')}
    return dict(hero=hero, ko=KOREAN_NAMES.get(hero), recordings=len(teams), teams=sides, rows=len(rows),
                unresolved=unresolved, presence_denominator=total - unresolved,
                mirrors=sum(len(s) == 2 for s in teams.values()), repeated_team_rows=len(rows) - sides,
                metrics=metrics, inventory=holdings(rows),
                windows=[_window(members, i, t) for i, t in enumerate(CHECKPOINTS)],
                mapped=[_mapped(members, i, t) for i, t in enumerate(GAME_TARGETS)],
                members=[[e.game['id'], p['key']] for e, p in members])


def _cohort(key, entries):
    groups = defaultdict(list)
    incomplete = set()
    total = unknown = 0
    for entry in entries:
        for p in entry.game['players']:
            total += 1
            if p['hero'] is None:
                incomplete.add(entry.recording)
                unknown += 1
            else:
                groups[p['hero']].append((entry, p))
    heroes = [_hero(name, group, len(entries), incomplete) for name, group in groups.items()]
    heroes.sort(key=lambda h: (-h['recordings'], h['hero']))
    return dict(size=key[0], mode=key[1], stage=key[2], version=key[3], patch=key[4],
                ids=[e.game['id'] for e in entries], recordings=len(entries), rows=total,
                complete_rosters=len(entries) - len(incomplete), unknown_heroes=unknown,
                partial=sum(e.game['status'] == 'partial' for e in entries),
                screen_sides=sum(e.game['screen_winner_team'] is not None for e in entries),
                heroes=heroes)


def summarize_heroes(entries):
    """Do not merge identities via names or export aliases. Require unique selected sources."""
    grouped = defaultdict(list)
    keys, aliases = set(), set()
    for entry in sorted(entries, key=lambda e: e.game['id']):
        g = entry.game
        if entry.recording in keys or g['id'] in aliases:
            raise ValueError('duplicate_snapshot_or_alias')
        keys.add(entry.recording)
        aliases.add(g['id'])
        grouped[g['size'], entry.mode, g['stage'], entry.version, entry.patch].append(entry)
    result = [_cohort(key, value) for key, value in grouped.items()]
    return sorted(result, key=lambda c: (-c['recordings'], -c['size'], c['mode'] or '', c['stage'],
                                         c['version'] or '', c['patch'] or ''))
