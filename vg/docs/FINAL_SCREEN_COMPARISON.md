# Compare an observed final screen

`python -m vg.analysis.final_screen_comparison` compares EOF native K/D/A and resource14 counters with an independently transcribed final screen. It checks the exact numbered replay SHA-256 scope and screenshot SHA-256 before matching the complete roster by big-endian entity ID. Player names are optional cross-checks, never join keys.

```sh
python -m vg.analysis.final_screen_comparison replay.0.vgr \
  --observation observation.json --screenshot final.png -o comparison.json
```

The observation uses this structure, with one row per recorded player:

```json
{
  "schema_version": "vg.final-screen-observation.v1",
  "replay_scope": "sha256:<64 lowercase hexadecimal characters>",
  "screenshot_sha256": "<64 lowercase hexadecimal characters>",
  "capture_stage": "final_screen",
  "provenance": {
    "transcription_method": "manual_visual",
    "observed_at_utc": "2026-10-03T07:15:23Z"
  },
  "screen_side_to_team": {"blue": "left", "orange": "right"},
  "winner_screen_side": "blue",
  "duration_display": "27:53",
  "players": [
    {
      "entity_id_be": 1506,
      "screen_side": "blue",
      "kills": 9,
      "deaths": 9,
      "assists": 12,
      "cs": 137,
      "gold_display": "16.5k"
    }
  ]
}
```

## Review tournament OCR separately

The optional `vg.ocr.tournament_ocr` utility reads text tokens. A centered
victory or defeat banner goes in `result_display` and leaves `winner` null.
A scoreboard can be open while play continues. A single clock token appears
in `duration_display`, and only a clock below the corresponding banner can
supply `duration_seconds`. That number describes the screen clock. Team
scores require a unique count between the banner and each team's gold label.
Use a single `.0.vgr` root per image folder. Folders with multiple roots
are skipped. Screens lacking a recognized result banner and screens with
duplicate player names stay in `--raw-output` with a `review_reason`.
The text parser preserves Unicode letters that the OCR engine recognized.
For additional scripts choose `--language ko`, `ja`, `ch_sim` or `ch_tra` with
the corresponding EasyOCR models already installed. These readers also use
English and disable model downloads. English remains the default.

The parser also checks for centered scoreboards with space above the header.
It requires K/D/A rows on both sides, a single aligned clock and unambiguous
scores next to both team gold labels before extending the header region.
The Korean surrender label `항복` additionally requires aligned `평가` and
`닫기` controls below the rows to distinguish an in-game action. The
`gold_display_left` and `gold_display_right` fields preserve the unique
abbreviated label on each side of the banner. They are screen positions and
do not establish the recorded team mapping or an exact resource value.
Check each image, capture stage, roster and side mapping before using any
OCR output. This utility does not supply a manual observation.

An unlabelled number can belong to different columns depending on the icon.
The OCR mapper sets `minion_kills` only for a single token explicitly labelled
as CS. Review icon-only columns on the original image and enter verified counts
in the manual observation. The mapper preserves an abbreviated player gold label
in `gold_display` and leaves the exact `gold` field null.

## Supply the observations

Use `vg.core.stat_evidence.frame_scope(load_frames(replay_file))` for the recording scope.
It covers section numbers, lengths and contents. Retain the full native actor ID for
each framed roster entry, even when names repeat or the lower 16 bits coincide.
The older marker-only parser handles legacy inputs separately. Verify the transcription
and the blue/orange mapping visually. A hash binds the input bytes to the observation.
The tool does not authenticate the image or read its pixels. It rejects empty images,
duplicate JSON keys, non-finite numbers and missing or mismatched hashes.

Enter the visible clock as minutes and seconds in `duration_display`. If it is
obscured, supply `"duration_display": null`. Omitting the key is an input error.
A visible `"0:00"` is an observation. With an unreadable clock, the observed
seconds and differences stay null and the comparisons report `not_observed`.
An EOF projection, playback estimate, end request or receipt can still provide
its own timing data. None fills in the missing screen time.

When the screen gives only a result such as surrender or defeat without identifying
the winner, set `"winner_screen_side": null` and keep the text in `result_display`.
An explicit side or null is required. Enter the exact player gold text, including any
decimal places and suffix. For an obscured player gold cell, supply
`"gold_display": null`. Every player row still needs the key, its side, its actor ID
and integer kills, deaths and assists. A missing key or a placeholder string is invalid.

Some scoreboards show a different statistic in the usual CS column. Enter
`"cs": null` whenever CS cannot be read or identified. Keep a visible zero as
`"cs": 0`. The tool rejects an omitted key. The recorded CS remains available
separately and never fills a missing observation.

The following **optional** fields go alongside `duration_display`. Omit either pair
if the corresponding totals are absent. When only one team's gold is readable,
keep both keys and use a null for the other team. Team kill totals still require
two integer counts when supplied.

```json
{
  "team_kills": {"blue": 12, "orange": 18},
  "team_gold_display": {"blue": "42.1k", "orange": "48.3k"}
}
```

## Read the report

`comparison_status` covers the transcribed counters. An explicit null CS gives
that field the status `not_observed`. When any cells are hidden, the report includes
their count in `not_observed_fields`. A field absent on every row drops out of
`compared_field_names`. The report retains both transcribed and recorded values.
`compared_fields` counts only visible counters with a supported recorded value.
`matched_fields` and `mismatched_fields` partition that count. `unavailable_fields`
counts visible counters lacking a supported recorded value. Missing state for
one actor leaves independent actors readable. A clock discontinuity that still permits traversal in record order
can preserve counters with an unavailable time projection.

| Output | Meaning |
|---|---|
| `result_checks.team_kills` | Compares a supplied scoreboard total with the sum of recorded player kills on that side. Missing counters leave the recorded sum null. The transcribed player sum is separate. |
| `result_checks.winner_request` | Compares an explicitly identified winning side with a single queued end request using the supplied, roster-checked mapping. A missing side, unsupported team, missing request or multiple requests cannot establish agreement. The check never fills a missing winner. |
| `players[].gold.direct_eof` | Compares the screen label with one formatting call on the last recorded net worth. A cached label can differ. `gold.exact_value` remains null. |
| `players[].gold.recorded_refresh` | Compares the recorded refresh estimate with the transcribed label. The estimate groups resource changes at equal record times. |
| `result_checks.team_gold` | Preserves each supplied label. `recorded_sum` compares it with the formatted sum of unrounded EOF net worth on that side. Any missing contribution leaves the sum unavailable. The exact team gold stays null. |
| `result_checks.duration_projection` | Subtracts the truncated projected EOF clock from the observed whole seconds. Positive means the screen shows more time. Unknown projections produce null. No offset is fitted. |

## Interpreting the end request

Use the roster and a separately identified side to check a winner. A victory,
defeat or surrender banner in a replay can refer to a different viewpoint from
the recorded actor selection. Keep the side null unless there is evidence linking
the result to a side. Kill totals, gold and banner color cannot establish that link.

`end_request_timeline` counts every framed `03f1` record, including unsupported
layouts. Only a single decoded queued request has a `boundary`. Missing, multiple,
unsupported, no-op and failed requests leave the boundary null. The winner check
also requires both teams in the framed roster. Its queued ID describes the
request even when there is no side to compare.

The boundary counts subsequent records at equal and later recording timestamps.
`record_seconds_to_eof` measures distance along the recording. The separate
`projected_game_seconds` uses a preceding anchor in the request's section and a
valid game-time mapping. It stays null if either is missing. The screen comparison
uses the integer part of that projection. A later anchor can change the projection
without advancing the recording timestamp. Counter and gold readers still include
the entire recording. Neither boundary identifies when a queued action took effect
or when a client refreshed its clock.

## Comparing a known playback speed

Supply `--playback-speed` (Python `playback_speed=`) only when the playback
conditions are known independently. Use the speed active after the last anchor.
The option reuses the [state reader's clock estimate](DISPLAY_VALUES.md#clock-projection).

```sh
python -B -m vg.analysis.final_screen_comparison replay.0.vgr \
  --observation observation.json --screenshot final.png \
  --playback-speed 5 -o comparison.json
```

`result_checks.playback_projection` is null by default. With a positive finite
speed it compares the displayed whole seconds with the integer part of the
estimated clock at the final recorded event. It leaves `duration_projection`
and the request boundary intact. The estimate assumes a constant speed and an
open clock gate after the last anchor. It cannot reproduce pauses, seeks,
per-tick rounding or scheduling. An invalid clock mapping yields `unavailable`.
The comparator never chooses a speed from the screenshot or a receipt.

### Retrospective checks

Eight historical screen pairs covered three 3v3 games and five 5v5 games.
The end request and the final record shared a timestamp in all eight, with
108 further records across six games. The earlier postgame marker preceded
additional resource updates for all 68 players. Cutting off at that marker's
timestamp reduced gold label agreement from 68 to 51. The full-recording
counter and gold comparisons remain unchanged.

Truncated request and EOF projections each agreed with four of seven
comparable clocks. One clock mapping was unavailable. Three captures had a
separately documented constant speed of 5×. Two had usable clock mappings.
In those two, the conditional estimates agreed with both whole-second labels,
where the unscaled projections agreed with neither. The fractional estimates
still differed from the archived formatter inputs. A separate mixed-speed
capture differed by less than 0.04 seconds at EOF but crossed a whole-second
boundary. Only two games had independently documented winning sides. Both
agreed with their requests. These are repeated checks on historical examples.
They do not establish a general duration rule or certify a server winner.

## Explain gold and clock differences

Add `--explain-display` (Python `explain_display=True`) to include
`result_checks.display_diagnostics`. It works independently of either the
deferred comparison or a supplied display receipt.

* `gold` uses zero-based player indices. Each row separates EOF resource 7,
  the record time and worth behind the ordinary refresh estimate, and the
  formatter input from an optional validated receipt. The recorded update
  time cannot establish the instant when the UI drew the row.
* `checkpoints` compares the accumulated float32 worth to subsequent applicable
  full actor snapshots in record order, including ties in timestamp. The
  first snapshot supplies the baseline and does not count as a check.
  A conflict records the first mismatching record time. Non-finite or negative
  repeats count as unusable. A row with no repeat stays `not_observed`, and an
  unsupported actor has null checks. Checks neither reset balances nor verify
  the final interval after the last snapshot.
* `team_eof_net_worth` gives the unrounded recorded sums behind the team
  candidates. Each requires all recorded contributions on its side. These
  amounts cannot determine the exact gold behind an abbreviated UI label.
* `clock` separates the final anchor and the remaining record interval.
  Only an available formatter input and a supported projection can supply
  a difference. `seconds` subtracts the projection from the formatter input.
  `whole_seconds` truncates each first. A difference of less than one second
  can still cross a whole-second boundary. An unsupported mapping leaves
  both differences unavailable. No speed, offset or duration is filled in.

## Test a delayed gold refresh on one screen side

Use this optional check when investigating whether a particular scoreboard
stops refreshing one side's labels during a death interval. Choose a screen
side from the capture context before looking at agreement.

```sh
python -B -m vg.analysis.final_screen_comparison replay.0.vgr \
  --observation observation.json --screenshot final.png --defer-gold-side blue
```

The Python keyword is `defer_gold_side=`, with values `blue` or `orange`.
`result_checks.deferred_gold.rows` references only the selected rows by
zero-based `player_index` in `players`. The compared labels are conditional
estimates. They cannot identify the viewer, the winner or a live display.
The normal estimates, recorded resources, counters and exit status stay
independent of this check.

The scenario pairs the leading big-endian actor references in 14-byte
`0430` and 22-byte `0432` payloads. It treats those actions as a possible
pause and resume of UI updates. This is a hypothesis about the display.
It never adds a death to the score. Credits continue accumulating. On
resume, or at a final screen with an open interval, the latest worth can
advance the same high bucket used by the ordinary estimate. Changes at the
same record time are grouped. For example, a rise from 980 through 1010 to
1080 can display 1.0k with immediate updates and 1.1k if the first refresh
after 980 sees 1080. A later pause cannot overwrite an existing label in
the same bucket.

The comparison requires two framed teams, a single supported queued request
and valid resources for each compared actor. Unknown action layouts, actions
before a baseline, unpaired resumes, repeated pauses and contradictory
transitions at one time withhold affected estimates. Hidden labels still
have status `not_observed`. No side or timing policy is selected from the
transcribed values. A playback can update both sides throughout the interval.

## Gold and display evidence

The [recorded refresh estimate](DISPLAY_VALUES.md#estimating-the-last-displayed-gold-label)
and team sum require a framed roster and a single queued end request. Neither
uses the screen label or a receipt as an input to the estimate. A missing
screen label gives a comparison status of `not_observed`.

The optional `--display-evidence` argument accepts an existing [terminal display
receipt](DISPLAY_VALUES.md) for the **same recording and screenshot**. The Python API
uses `display_evidence_file=`. A different screenshot of the same recording is rejected,
including a different playback route. The validator checks the framed roster, resource
values, event ordering, float32 representations and formatter outputs. It trusts no
supplied certification flag. The per-player `gold.terminal_display` and
`result_checks.terminal_display` compare each supplied cached label and the time label
with the transcription. They remain null without a receipt.

An explicit null gold cell has status `not_observed`. The report keeps separate
replay estimates and receipt labels without filling the transcription. The receipt
still needs to cover all actors. Its `compared_fields` excludes unreadable gold and clock cells,
`not_observed_fields` counts them, and a mismatch on any compared label still fails
the receipt check. When no gold or clock label can be compared, an explicitly
requested receipt check returns `not_observed` and the CLI exits with code 1.
Without a receipt the independent K/D/A/CS and team kill checks still run.

```sh
python -B -m vg.analysis.final_screen_comparison replay.0.vgr \
  --observation observation.json --screenshot final.png \
  --display-evidence terminal-display.json -o comparison.json
```

The CLI returns 0 for complete counter agreement when all supplied team kill totals
and optional receipt labels also agree. It returns 1 after writing a report with a
failed or unavailable required comparison. It returns 2 for invalid inputs or failed
publication. Replay-only gold estimates, clock projections and the queued
request are diagnostic and do not control the exit code. Output paths cannot alias the replay
family or any evidence input. Publication uses the atomic report writer.

The report is specific to this recording and screen. An observation or matching
receipt cannot certify a server result, exact final gold or a universal duration.
The safe decoder and index keep their existing gates. Keep reports with player
details, original recordings, screenshots and receipts private.

For example, the historical C16 screen shows a blue win with 28 kills to 37.
All 40 counters agreed, but the legacy duration estimate of 1690 seconds differed
from the displayed 27:53. Other [playback runs](RUNTIME_DISPLAY_2026-10-03.md)
show why times from different screens must be kept separate.
