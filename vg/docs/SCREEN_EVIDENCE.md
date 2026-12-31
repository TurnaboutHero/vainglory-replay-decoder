# Review screen evidence offline

Use this tool when you have a recording **and** independently read images.
A recording alone supports a [timeline](MATCH_TIMELINE.md). It cannot provide
its own reference labels. Keep inputs, annotations and reports private. Even
with report-local aliases, a distinctive score can identify a game.

## Quick start

From a checkout with Python 3.12 or newer, create a separate reports folder.
Use the [comparison manifest and hash instructions](COMPARE_MATCHES.md#recording-only-and-paired-studies).
Add an optional `review` object to each observation you have inspected.
The existing comparison command ignores this object. The image directory
must contain the referenced PNG or JPEG files directly. Names do not matter.

```sh
python -X utf8 -B -m vg.decoder_v2.review_evidence replays --observations private.json --screens screens --format zip -o reports/review.zip
python -X utf8 -B -m vg.decoder_v2.review_evidence replays --observations private.json --screens screens --format html -o reports/review.html
python -X utf8 -B -m vg.decoder_v2.review_evidence replays --observations private.json --screens screens --format json -o reports/evidence.json
python -X utf8 -B -m vg.decoder_v2.review_evidence replays --observations private.json --screens screens --format csv -o reports/screens.csv
```

An archive may contain only exclusions. Start with `inputs.csv`. Extract the
whole ZIP and open `labels.html` first if you still have to transcribe clips.
The sheet is blank and contains no match data. It computes local SHA-256
digests and formats one event at a time. It requires a browser with local
Web Crypto support. Add the object to the proper `review.events` array
and rerun the command after completing your independent review. The sheet
does not save edits. You can also open it from **빈 장면 기록지 열기**.

Open `index.html` to review paired games. The summary covers the whole
collection. Choose **검토 항목** to isolate missing clocks, clock discrepancies,
documented sides or complex counter windows. Use **변화 유형** and **선수**
to filter the change list. The chart uses recorded time. Select a bar or
move the slider with arrow keys. A player filter retains every other change
at the same record cutoff. **기록 열기** jumps to the selected player and
tick in a local growth page. Mid-game pages stop at the reviewed cutoff.
The standalone HTML omits external detail and worksheet links.

## Collect observations first

1. Verify the original numbered recording, both rosters, side mapping and
   capture stage. Preserve the private date, match reference, source order
   and hashes locally. A hash binds bytes. It cannot authenticate their
   origin or a human transcription. The reader performs no image recognition.
2. Record a screen's displayed whole seconds, team kills and literal result
   before examining diagnostics. Use an explicitly documented winning side
   only with the comparison manifest's `winner_side` and `winner_basis`.
   Color, kill lead, team order, banner and the request team alone are
   insufficient. Keep each playback path separate even for the same match.
3. For an event, review continuous before, cue and after frames in order.
   Require an explicit notification or visible terminal cue, both rosters
   checked against the same source, and distinct game-clock readings.
   Preserve the continuous source as evidence. Three isolated images alone
   cannot establish continuity. Use `ambiguous` if any association is unclear.
4. A full run and a seek can display different clocks. Preserve metadata
   about playback speed and interruptions. For exact real end time one
   would need independently synchronized evidence of the game boundary.
   For a server result one would need the corresponding official result.
   This report supplies neither.

An illustrative `review` value follows. Only `source` is required in this
object. Omit unknown observations. Use null for an unreadable pair.

```json
{
  "source": "manual_visual",
  "banner": "victory",
  "team_kills": [8, 5],
  "outer_icons": [2, 3],
  "display_seconds": 540,
  "playback": "full",
  "events": [
    {"kind": "kill", "status": "ambiguous"},
    {"kind": "objective", "status": "not_covered"}
  ]
}
```

- Final banners accept `victory`, `defeat` or `surrender`. A mid-game
  observation accepts only `in_play`, with any supplied clock equal to
  `at_game_time`. A mid-game request must select an inclusive, unambiguous
  prefix. A request between ticks spanning more than five record seconds
  is excluded as `ambiguous_time`. An exact observation at the left edge
  remains eligible. Later counters and terminal information are excluded.
- Pairs are ordered blue, orange. Team kills must agree with the sums of
  visible player kills. The outer icons store literal numbers with no
  assigned event type. Disagreement quarantines the header and its study
  row. The paired set is already selected for roster and counter consistency.
  Such agreement cannot estimate out-of-sample accuracy.
- `playback` accepts `full`, `seek` or `unknown`. A positive
  `assumed_speed` optionally requests the existing constant-speed display
  scenario on non-seek finals. Declare this assumption before evaluating
  agreement. Do not tune speed or time offsets to the observed label.
- Without a review block the existing comparison observation can still
  establish a documented side. Other unavailable fields stay unobserved.

### Event schema

The sheet emits the following shape. Replace the placeholders with lowercase
SHA-256 digests of distinct frame images. Each triplet requires the matching
team size, a continuous clip, confirmed rosters and strictly increasing
whole seconds from the displayed game clock. Never substitute recording,
video-player or respawn time.

```json
{
  "kind": "kill", "status": "observed", "team_size": 3,
  "continuous": true, "both_rosters_checked": true,
  "frames": ["<before>", "<during>", "<after>"],
  "clock_basis": "screen_seconds", "seconds": [21, 23, 25],
  "cue": "kill_feed",
  "killer": "P1", "killer_side": "blue",
  "victim": "P4", "victim_side": "orange",
  "before": [0, 1], "after": [1, 2]
}
```

For a kill, the pairs are the visible killer's kill count and the victim's
death count. Both must increment by one. The feed must identify opposing
local aliases, each on the recorded side matching the annotated screen.
For another kind keep the common fields through `seconds` and use these
specific fields.

| Kind | Cue | Required context |
| --- | --- | --- |
| `objective` | `objective_label` | Explicit `target`, `transition` and optional `credited_side` (blue, orange or null). Record only the named attacking or capturing side. |
| `ending` | `crystal_shards` or `surrender_message` | Visible terminal sequence associated with the final screen. A result banner alone belongs in the header. |

On recognized Halcyon Fold modes the checklist includes `gold_miner`
and `kraken` with `captured`. On 5v5 it includes `blackclaw` with
`captured`, `ghostwing` with `defeated`, and `armory` with `destroyed`.
Both allow `turret` and `vain_crystal` with `destroyed`. This conservative
vocabulary follows the [replay notes](https://jp.vainglorygame.com/vainglorylive/update-1-24-flicker-notes-replay-record-stream/)
and [5v5 map](https://en.vainglorygame.com/5v5-map/). Neither page identifies a
recording version or proves that an event occurred.

## Reading the output

- `evidence.json` contains coverage by eligible game, a separate count of
  submitted manual labels and agreement on comparable pairs. Repeated
  recordings use the comparison deduplication rules. An identical label is
  counted once. Opposite documented winning sides for the same scoreboard
  hash exclude the linked group even when both map to the same local team.
  When top-ranked final pairings tie for the same image hash, `vgr-review`
  checks their inputs before choosing a copy. A stronger pairing retains
  its existing priority. The comparable request team, reason code, whole
  projected endpoint second, presence of a clock label, seek exclusion,
  supplied speed and whole conditional second must agree. A missing value
  and a supplied one can change the denominator. Incompatible checks put
  the linked group on hold as `conflicting_observations`. Different record
  timestamps alone do not trigger this rule. An unambiguous comparison
  that disagrees with the screen still counts as a mismatch.
  Check `inputs.csv` for exclusions. Only selected games contribute to
  coverage, agreement, counter rows and linked pages.
  Reusing a frame across distinct submissions or using the
  static scoreboard as an event frame puts those labels on hold. Different
  exports of the same victim or target at the same second, or competing
  ending labels, are contested. These checks cannot detect all re-encodings.
- `screens.csv` separates end-request code and team, documented winner,
  record time, projected clock and screen seconds. Only full raw team
  values 1 and 2 are compared. A surrender banner is a client display cue.
  The absence of a crystal marker never establishes surrender. See the
  [archived terminal counterexample](ENDGAME_HELDOUT_2026-10-05.md) and
  [repeat versus seek observations](RETAINED_RESULT_SCREENS_2026-10-11.md).
- `display` compares the projected endpoint truncated to seconds with the
  displayed label. Delta equals display minus projection. `scenario` uses
  the supplied speed where specified and the default elsewhere. A missing
  mapping or a seek excludes that comparison. Separate supplied-speed
  counts prevent a blended result from hiding its smaller denominator.
- `counters.csv` lists changes at inclusive record cutoffs. Initial values
  and the first observation of each field after a record gap over five
  seconds set baselines. An unchanged absolute assignment or a matching
  field in a repeated snapshot can restore that baseline without changing
  the timeline. A zero delta, a carried value or an update to another field
  cannot. A checkpoint and a change at the same cutoff cannot establish
  both a missing baseline and an increment.
  Repeated writes, decreases and jumps stay separate from unit increments.
  Equal record times with differing projections have no single game time.
  A shared timestamp never creates a killer, victim or objective.
- `labels.csv` keeps submitted event statuses and reason codes separate
  from the counter queue. A reviewed clip can disagree with the recording.
  Time comparison requires ordered, reachable second buckets and no
  projection reversal or gap across the bracket. A busy interval or
  changes within a boundary second prevent a simple check. The isolated
  pair check compares the annotated players, before and after values and
  displayed second. A time-only discrepancy counts as a mismatch.
  Agreement tests counter consistency, without scoring a predicted target.
- No actual event population is established by the recordings. Precision
  and total events are null. Coverage counts games with visual evidence.
  Final results, ranked outcomes, exact duration and causal claims remain
  unverified. A positive clock agreement cannot authorize them.

Run `python -B -m unittest tests.test_evidence_events tests.test_screen_evidence tests.test_evidence_export`.
The optional `node tests/evidence_browser.cjs` uses Playwright and a local
Chromium executable (set `CHROMIUM_PATH` if needed). Both use synthetic
inputs only.
