
# Offline media ingestion and frozen predictions

The screen ingestion adapter is a separate extension of the capture receipt.
It accepts an explicit local image (JPEG or PNG), including screenshots
provided through a normal device export, and normalizes it to lossless PNG
while retaining original source SHA-256. It also supports a bounded sequential
decoded frame ordinal from a local video using optional OpenCV, without making
a claim about an actual game render frame or server tick.

    python -m vg.tools.screen_ingest ingest replay.0.vgr source.jpg --screenshot review/screen.png --receipt review/receipt.json --stage final_screen
    python -m vg.tools.screen_ingest ingest replay.0.vgr local.mp4 --frame-index 180 --screenshot review/frame.png --receipt review/frame.json --stage mid_scoreboard --display-time 6:51

Stage and display-clock labels are caller declarations. The source media is
read-only. Original JPEG hash is not replaced with the normalized PNG hash.
The optional video decoder reports its own media timestamp, which may be
imprecise; it does not infer a displayed game clock. A frame is not evidence
of continuous video context by itself.

An authorized released Windows foreground session can be sampled automatically
without launching a game, sending keys, or changing focus. Use a new private
directory and explicit verified game PID:

    python -m vg.tools.screen_ingest capture-series replay.0.vgr review-new --pid 1234 --count 60 --interval 0.5 --delay 5

This creates a hash-linked series of game-window-only PNGs and manifest. Every
capture rechecks the foreground executable/window; switching, minimization,
black image or unreadable desktop stops the series. Source changes reject all
samples. This is a bounded snapshot sampler (not a continuous clip), not a
game replay launcher. A live client and normal, authorized replay playback must
already be available.

Run exact-roster-name OCR candidates separately:

    python -m vg.tools.screen_ingest ocr-align replay.0.vgr review/screen.png review/receipt.json review/candidates.json

The native team byte 1/2 is not a left/right UI label. Match unique exact OCR
names to recorded roster names and derive a candidate side mapping only from
those identity associations. No numerical score is used to assign sides or
actors. Compare whole parsed-name and raw exact-token geometric row methods
separately; incomplete identities and unavailable fields are withheld.
Candidate scores are never an independent manual truth label.

For previously frozen decoder predictions, require the prior commitment SHA
and a separately transcribed, independently roster-mapped final observation.
The observation uses the v1 final-screen format, adds
independently_checked_both_rosters=true and screen_side_to_native_team_id
mapping blue/orange to the distinct recorded numeric team IDs. Do not expose
the prediction values to the transcriber before freezing the observation.

    python -m vg.tools.screen_ingest compare-frozen replay.0.vgr review/screen.png review/receipt.json predictions.json observation.json review/report.json --prediction-sha256 PRIOR_SHA256

For midgame, an independently read whole-second clock can select an interval of
local record-tick candidates:

    python -m vg.tools.screen_ingest select-clock replay.0.vgr review/frame.png review/frame.json review/ticks.json

Reversals, gaps and uncovered boundary brackets withhold the candidate interval.
An interval does not establish exact video time, gameplay event time, server
tick, target, or official outcome. No definitive result is inferred.

## Historical corpus benchmark (not new capture)

All 21 retained paired archives available to the local evaluator were
processed. Twenty produced distinct source-image and replay-scope receipts;
one was excluded because replay framing could not establish a valid scope.
The eligible 20 recordings contained 184 player rows, or 736 potential K/D/A
and CS fields.

| Candidate method | Consistent side mapping | Candidate players | Equal | Unequal | Withheld |
| --- | ---: | ---: | ---: | ---: | ---: |
| Parsed exact names | 10/20 | 76/184 | 225 | 3 | 508 |
| Raw exact token in geometric row | 14/20 | 94/184 | 279 | 3 | 454 |
| Descriptive larger exact-name coverage per game | 18/20 | 134/184 | 398 | 4 | 334 |

The last row chooses the method with the greater exact unique identity
coverage and consistent mapping, without looking at scores. It is not a
prospectively validated classifier or independent ground truth. Only one
game had a complete OCR roster candidate. Two games yielded no recognized
KDA rows with either approach. Fifty unlinked players and 134 missing
explicit CS OCR labels account for the 334 withheld fields in the last row.
The four unequal candidate fields need independent visual review; they do
not establish decoder errors. No source file, player name, screenshot, or
private capture identity is included in this report. No new native replay
playback or scoreboard capture was accomplished.

### Manual review of four unequal candidate fields

An evaluator inspected only the K/D/A digit crops from the original images,
without looking at the expected or OCR digit values until the visual readings
were recorded. A wider crop resolved a truncated final digit.

- One field was an OCR truncation: the visually read number agreed with the
  decoder. The original automated counts above are unchanged.
- Three fields (two kill values and one death value across two historical
  recordings) agreed with the OCR but differed from the decoded EOF value.
  In each case the decoder value was one higher.
- Those three cases are conditional visible-digit discrepancies, not
  demonstrated decoder errors. Actor/side assignment still relies on the
  exact OCR identity candidate, and final-screen stage and display time are
  not independently established from these cropped digits. An earlier
  scoreboard capture is a plausible but unverified explanation. A fresh
  matched end-of-replay capture and independently mapped roster are needed.

These reviews add no newly captured recordings and no independently verified
new games. The OCR false-negative count is not substituted into the original
benchmark, and the remaining three are not silently discarded or repaired.

## Follow-up: two incorrectly declared final screens were in-play

The original benchmark is preserved as a historical OCR-candidate experiment,
not a valid terminal-comparison denominator. The two archived source images
containing the three visually confirmed EOF +1 discrepancies were reviewed in
full. Both visibly show an in-play scoreboard: surrender action, social and
close controls, respawn countdowns, and no terminal result banner. The clocks
were 18:55 and 25:51 respectively. The original image and replay scope were
checked against their intake receipts.

An independent full-screen visual transcription was frozen before reading
the full decoded timelines. Nine roster names in each recording matched
exactly, with independent, consistent native team ID mapping from the screen
sides. One unusual glyph in the remaining name was not confidently transcribed
before lookup; that row is excluded from the strict result rather than joined
by score. All supported K/D/A and CS fields of the nine exact identity rows
were checked together.

| In-play screen | Strict visible fields | Matching common projected interval (seconds) | Matching ticks in displayed-second bucket | Record gaps >5s | Global projection reversals |
| --- | ---: | --- | ---: | ---: | ---: |
| 18:55 | 36/36 | 1132.850 to 1147.103 | 23/23 | 0 | 12 |
| 25:51 | 36/36 | 1544.837 to 1569.249 | 16/16 | 0 | 33 |

The first matching interval ends before projected 1147.135; two initially
reported K/D +1 EOF increments occur at that later boundary. The second
matching interval ends before projected 1569.433; the initially reported
kill +1 occurs at projected 1570.354. Comparing all strict fields against
EOF instead gives four and five field discrepancies respectively (including
the previously detected three). The displayed clocks are inside the common
matching projected intervals, with all reachable tick candidates in each
whole-second bucket matching the strict state.

The second screen's displayed 1551 seconds is outside the recording-time
coverage (ends at 1487.454 seconds), but inside its projected game-clock
coverage. Neither local matching interval nor anchor projection establishes
an exact render or server tick. Global projection reversals are retained
and therefore the conservative generic clock selector continues to withhold
these as unambiguous exact cutoffs. These two observations strongly support
the stage/timing mismatch explanation, not a decoder repair or a proof of
all-event accuracy. No new screenshots were captured.

The stage guard now classifies an OCR screenshot as a terminal candidate only
with a positive recognized result banner and aligned clock, and rejects an
explicit in-play action/footer even if the filename or caller claims final.
Absent or ambiguous terminal cues withhold EOF comparisons, rather than
silently labeling a midgame snapshot as final. Stage classification is still
an OCR candidate, not independent authentication. Manual frozen EOF
comparison additionally requires terminal_screen_confirmed=true and a
positive terminal_cue (victory_banner, defeat_banner, or
explicit_terminal_result_summary). A screenshot captured during a live game
must use the mid_scoreboard stage and bounded interval workflow.
