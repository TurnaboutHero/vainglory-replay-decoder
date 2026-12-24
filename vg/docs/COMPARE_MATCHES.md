# Compare rosters and observed builds offline

Use Python 3.12+ from the repository root. Create an output folder first.
The report uses the standard library and a local browser. It never launches
the game or requests a network connection.

```sh
python -X utf8 -B -m vg.decoder_v2.compare_matches replays --format zip -o reports/study.zip
python -X utf8 -B -m vg.decoder_v2.compare_matches replays --format html -o reports/study.html
python -X utf8 -B -m vg.decoder_v2.compare_matches replays --format json -o reports/study.json
python -X utf8 -B -m vg.decoder_v2.compare_matches replays --format csv -o reports/summary.csv
```

Supply directories, explicit `.0.vgr` files or both. Directory scans include nested
recordings. Keep every numbered family together in its own directory. No files are
combined across directories. Output paths are checked against the inputs, including
future sibling sections. A successful export can contain only exclusions. Inspect
`counts` and `inputs` before using a result. Keep all outputs private. Even with
report-local recording and player aliases, a distinctive score line can identify a game.

## Navigate the Korean viewer

Extract the entire ZIP and open **index.html** locally. Select a mode, stage and
version first. Select **영웅** (hero), **팀** (recorded side), **포지션** (position)
or **역할** (role). Use the A and B menus or search the list. The two menus
also work on narrow displays. Tab through buttons and use Enter or Space to activate.

- **지표 비교** switches between the mean and median. Bars share a scale within each
  row. Every cell shows usable, missing and screen-comparable counts. Select a
  value to examine its source rows. An observed win fraction links to eligible games.
- **아이템 빌드** compares holder shares and entire observed configurations.
  Filter by item name. Select a share or a configuration to see contributing
  rows. A team row represents all members of that side.
- **기록 탐색** selects a local player and tick. Jump to the observation,
  the trailing window start, either end of the largest positive gold or CS
  gain, or the first and held ticks of an inventory difference. Previous and
  next navigate this player's marked points. The ZIP can also open the
  [complete growth viewer](PLAYER_GROWTH.md) in another tab with the same
  player A and record tick. The standalone HTML includes the marked points
  without extra files. A linked full timeline can extend beyond a mid-game screen.
- **검증 범위** shows input decisions and definitions. An em dash is unavailable.
  The warning on fewer than five games is a reading aid. No threshold establishes
  representativeness.

## Recording-only and paired studies

With no manifest, a supported roster and a single recognized queued end request
allow an endpoint in the **recorded** stratum. This provides no observed winner,
role, position, version, certified result or exact end time. Missing, multiple or
unsupported end requests withhold that endpoint. A supported mid-game screen
does not need a later end request.

For an independently reviewed study, supply a private manifest and a directory of
its original PNG or JPEG screens. The directory scan is nonrecursive. Screen
digests bind the manual annotations to local bytes. The program does not perform
OCR or authenticate what a reviewer wrote. Verify the exact recording, unique
match, roster, row order and visible sides yourself **before** entering labels.
Do not use decoder output as ground truth.

```sh
python -X utf8 -B -m vg.decoder_v2.compare_matches replays --observations review.json --screens screens --format zip -o reports/reviewed.zip
```

For local bookkeeping, compute the two private keys from the files you reviewed.
Do not post these keys or the review file.

```python
import hashlib
from pathlib import Path
from vg.core.replay_input import replay_sections
from vg.core.stat_evidence import frame_scope

parts = replay_sections(Path("replays/sample.0.vgr"), require_contiguous=True)
replay_scope = frame_scope([(i, p.read_bytes()) for i, p in parts])
screen_sha256 = hashlib.sha256(Path("screens/sample.png").read_bytes()).hexdigest()
```

An illustrative observation follows. Replace the placeholders and every row with
independent observations. Never assume that visible row order is player number order.

```json
{
  "schema_version": "vg.comparison-observations.v1",
  "observations": [{
    "replay_scope": "sha256:<64 lowercase hexadecimal characters>",
    "screen_sha256": "<64 lowercase hexadecimal characters>",
    "stage": "final",
    "rows": [
      {"player": "P1", "side": "blue",   "kills": 1, "deaths": 2, "assists": 1, "cs": 25, "slots": 4},
      {"player": "P2", "side": "blue",   "kills": 2, "deaths": 1, "assists": 2, "cs": 36, "slots": 5},
      {"player": "P3", "side": "blue",   "kills": 1, "deaths": 0, "assists": 3, "cs": null, "slots": 3},
      {"player": "P4", "side": "orange", "kills": 2, "deaths": 2, "assists": 0, "cs": 27, "slots": 4},
      {"player": "P5", "side": "orange", "kills": 1, "deaths": 1, "assists": 2, "cs": 32, "slots": 6},
      {"player": "P6", "side": "orange", "kills": 0, "deaths": 1, "assists": 3, "cs": 10, "slots": 4}
    ]
  }]
}
```

- Each reviewed scope appears at most once. Use `stage: "mismatch"` with only
  `replay_scope` for a rejected pair. Unlisted recordings are withheld in
  reviewed studies. Repeated JSON keys or scope entries invalidate the manifest.
- Provide all six or ten unique aliases. Each side must map to a different
  supported team. K/D/A are required nonnegative integers. Hidden CS or visible
  slot count can be null. Visible fields must match the timeline as of the
  selected tick. An item slot comparison cannot establish the identity of the item.
- For `stage: "mid"`, supply `at_game_time` as seconds from a visible game clock.
  A projection must select an unambiguous prefix without splitting a record-time
  group. A cutoff strictly inside a gap over five **record seconds** is excluded
  as `ambiguous_time`. An exact tick at either edge remains selectable, with
  normal per-field continuity checks. All summaries and persistence checks stop
  at the selected tick. The list of `final` rows is checked at the last recording tick.
- Only set `winner_side` to `blue` or `orange` with
  `winner_basis: "documented_screen_side"` when independent evidence identifies
  the winning side on a matched final screen. A victory label without viewpoint
  or side evidence is insufficient. Omit both fields otherwise.
- Supply a version only if explicitly observed, e.g.
  `"version": {"value": "1.2.3", "source": "explicit_label"}`.
  Use this same object shape in individual rows for `position` (lane, top,
  middle, bottom, jungle, roam) or `role` (captain, carry, jungler).
  Unobserved labels remain null. Names, gold, CS and items do not establish
  positions, roles or versions.
- Different captures of one documented game may share a private
  `match_reference_sha256` and `match_source: "documented_match"`. Use a
  lowercase SHA-256 of a stable, independently documented match reference.
  Without such evidence some different recordings of one game can remain
  indistinguishable from separate games.

## Denominators, timing and uncertainty

Each contiguous numbered series is bound by its bytes and section numbers.
Repeated paths and byte copies receive `same_recording`. Matching screen hashes
or documented match references group alternate sources. A conservative
`same_observations` guard also groups exact mode, ordered roster and timestamped
player changes even when offsets, cuts or idle padding differ. Review these
collisions. This is a heuristic and can suppress independent identical records.
Conflicting mode, size, known versions or winners quarantine the entire connected
group. Two documented winning sides for the same image in the manifest also
quarantine its group, even if different roster mappings produce the same local
team number. Missing sides do not conflict. Otherwise prefer a final screen,
an observed side, explicit version, complete fields and higher screen coverage,
in that order. Ties retain the first input. No fields are copied between sources.

The counting unit is one retained recording per group. Exact recorded mode,
team size, stage and explicit version define a stratum. Unknown versions can
contain multiple patches. Even the same item name can represent different
mechanics. This tool computes no mechanical power, penetration, level effect,
synergy, causal effect, build recommendation or inferred outcome.

A player contributes one row per recording. Hero labels require the existing
corroborated roster and catalog. Team 1 and Team 2 are local sides, with no
cross-game club identity. Each side contributes one row of sums. If one
member lacks a field the team sum of that field is missing. A screen-comparable
team sum requires visible constituent fields for every member. Unknown labels
are counted explicitly but never assigned a win fraction. Each outcome counts
once per eligible game, even if a group appears repeatedly on one side.
Groups present on both sides are ineligible. All other metrics use their own
non-missing rows. Means are unweighted. Players from the same game need not
be statistically independent.

All intervals use **record seconds**. The endpoint is the last reachable
tick. The trailing rate is the increase from the last tick at or before
60 seconds earlier, times 60 divided by actual elapsed seconds. A drop resets
the affected cumulative series. A gap over five seconds requires fresh evidence
per field. A direct screen match in the underlying sparse timeline cannot fill
a withheld field. Recorded net worth comes from cumulative resource 7. It can
differ from cached or rounded display gold. Game-clock projections are
annotations, except for selecting a mid-game cutoff.

Observed builds count visible slots and retain per-instance quantities
(including zero). An empty inventory is known. A missing inventory contributes
neither holders nor empty slots. Each item counts once per holder row, including
for team groups. Endpoint inventories include a separately flagged
`unconfirmed_hold` when less than two recorded seconds of follow-up exist.
Only two-second retained configurations within one continuous span can produce
a change. The later tick establishes elapsed time, not a second observation.
Reordering is ignored. Purchases, sales and consumption are never inferred.

## Files and checks

The ZIP contains the viewer, linked local timelines, a checksum list and
`data.json` (schema `decoder_v2.comparison.v1`). Its UTF-8 CSV files use
a BOM, empty cells for unavailable values and fractional win rates.

| File | Granularity |
| --- | --- |
| summary.csv | One metric per stratum, dimension and group. Also the standalone CSV. |
| observations.csv | One player or team per game, with alias, endpoint, visible fields, values, inventory and marks. Blank player means team sum. |
| items.csv | Holder and slot counts by item with known and missing inventory denominators. |
| builds.csv | Exact unordered configurations with per-slot quantities and frequency. |
| changes.csv | First and held ticks and observed quantity differences for each player change. |
| inputs.csv | Input decisions in discovery order, with alias and copy or exclusion reason. |

Run synthetic tests from the repository root. Browser checks also require
Node, Playwright and local Chromium. Set `PYTHON` and `CHROMIUM_PATH` when needed.

```sh
python -X utf8 -B -m unittest tests.test_comparison_stats tests.test_comparison_inputs tests.test_comparison_export
node tests/comparison_browser.cjs
```
