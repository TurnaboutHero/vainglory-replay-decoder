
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
