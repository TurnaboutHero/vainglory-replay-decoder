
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
