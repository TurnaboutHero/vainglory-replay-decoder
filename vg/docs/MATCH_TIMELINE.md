# Offline match timeline

Use the timeline to find **when recorded player state changed**. The whole
recording is audited once for the state readers. Seeking in the exported page
does not reread the replay or require a running game. To jump directly to
sustained leads, changes of leader and narrowing deficits, export the
[match flow view](MATCH_FLOW.md) with `--format flow-html`.

## Export and explore

Use Python 3.12 or newer from the repository root. Keep numbered sections
together. Use an existing report directory, separate from the input.

```sh
python -X utf8 -B -m vg.decoder_v2.decode_match "replays/match.0.vgr" --format timeline-html -o "reports/match.html"
python -X utf8 -B -m vg.decoder_v2.decode_match "replays/match.0.vgr" --format timeline-json -o "reports/match.timeline.json"
```

Open the downloaded HTML in a modern browser with JavaScript enabled. It is a
single offline file with no remote assets, account or server. The language
button switches between Korean and English. Use JSON when scripts are disabled.

1. Start at the last record. Select net worth, kills or spendable balance to
   compare teams. The solid line with a circle represents team 1. Dashes and a
   square identify team 2. K1 and K2 mark positive player kill-counter changes.
2. Click the plot or a mark, move the slider, or use the start, end and
   ten-second buttons. With focus on the slider, arrows step by a record-clock
   second and Page Up/Down by ten. A forward step across an empty interval
   advances to the next available timestamp. Home and End select the endpoints.
3. Enter a time in seconds or as `mm:ss`. For a projected 10-minute query,
   choose **Projected** and enter `10:00`. Check the requested and applied
   times. Data stays at the last included record. The horizontal axis always
   uses **record time**, even after a game-time query.
4. Filter the log by player, kill-counter change, item change, gold or all
   counters. Selecting a player in the table also filters the log. Previous
   and Next walk the matching records in order. The table includes every
   change in the chosen tick, even when two entries share a timestamp.
   On narrow screens the navigation bar jumps between chart, log and tables.

The page has no persistent selection or saved URL state. Reopening it starts
at the last tick. The CLI exports a whole recording. For a single cutoff or
native actor selection, use the [state query](PLAYER_STATE_TIME_QUERY.md).
Display receipts and playback speed remain options of `state-json`.

## Evidence boundaries

- A baseline gives starting values. A change from four kills to two is a
  correction to the recorded count. Neither a baseline nor a counter change
  identifies a victim. Death or impact records alone create no kill credit.
- Net worth and spendable balance are native resources 7 and 6. The page rounds
  values to at most two decimal places. JSON preserves the reader's numbers.
  Cached final-screen gold can differ. Compare an observed label using the
  [screen comparison](FINAL_SCREEN_COMPARISON.md) workflow.
- Items preserve HUD-eligible held instances as separate entries with
  quantities. Two copies remain separate, and quantity zero is meaningful.
  A change describes possession only. Slot order and purchase, sale, price or
  activation are unverified.
- Players have local aliases in roster order. Each actor needs a corroborated
  spawn and consistent roster definitions. Earlier states first appear as a
  baseline at the roster association, if it arrives late. Grouping also
  requires consistent raw team bytes. Team totals require a valid roster with
  both nominal team sizes present. Missing contributions withhold the affected
  team metric. Team IDs imply no screen orientation or victory.
- A reader failure for a player withholds that field group for the entire
  timeline, including provisional earlier writes. A separate early state
  query can support more fields. A dash indicates missing or unsupported
  evidence. A zero or an empty inventory is explicit.
- Mixed sections, invalid framing and unsupported clocks produce no seekable
  history. Some inputs have usable record order with no game-time mapping.
  A mapped projection can still reverse between sections. The viewer rejects
  game-time cutoffs that include a record after excluding an earlier record.
- One supported queued end request may appear in **All changes**. Earlier
  or later records at the very same timestamp retain their original order.
  Missing, multiple or unsupported end records get separate diagnostics.
  Neither an end request nor the last record establishes a final result.
  Winner and actual duration stay null. Definitive analysis remains excluded.

## JSON and Python

```python
from vg.decoder_v2.match_timeline import decode_timeline

report = decode_timeline("replays/match.0.vgr")
ticks = report["clock"]["ticks"]
for change in report["changes"]:
    if change["kind"] == "counters" and "kills" in change["values"]:
        section, record_time, projected = ticks[change["tick"]]
        print(change["player"], record_time, projected, change["values"]["kills"])
```

`decoder_v2.match_timeline.v1` uses three coordinated sequences.

| Sequence | Meaning |
| --- | --- |
| `clock.ticks` | Array triples in `tick_fields` order. One tick per distinct timestamp within a section, including records with no state changes. Times are seconds. A missing projection is null. |
| `changes` | Ordered writes. Each has a zero-based tick and record offset. A player write gives a key, kind and changed values. Apply each assignment by replacement. An item list replaces the whole prior list. An end request is a marker only. |
| `team_series` | Sparse totals at ticks where they change, after applying the entire tick. Each metric is a pair in `team_order`. Use the last row through the selected tick. An absent series conveys no totals. |

For a record-time query within coverage, include every tick whose record time
is at or below the requested time. Equal record times can straddle adjacent
sections with different projections. For a game-time query require a valid
mapping, endpoint coverage and an inclusive **prefix** of the original ticks.
Never sort by projected time. Inspect `support_status`, `players[].support`,
`team_status`, `coverage`, `clock.status` and `end_request` before aggregation.
For raw event provenance use the separate `vg.analysis.event_timeline` tool.

The reports omit names, native actor IDs, item instance IDs, raw payloads,
file paths and recording identifiers. Detailed play histories can still be
identifying. Keep reports private and use only authorized recordings.

## Reproduce the checks

The Python checks use synthetic recordings and the standard library.

```sh
python -X utf8 -B -m unittest tests.test_native_changes tests.test_match_timeline tests.test_timeline_view
```

The optional browser smoke test runs with an existing Node.js, Playwright and
local Chromium installation. It creates a disposable synthetic recording and
opens its report offline. Set `PYTHON` or `CHROMIUM_PATH` to select local
executables if necessary. These tools are only for development.

```sh
node tests/timeline_browser.cjs
```
