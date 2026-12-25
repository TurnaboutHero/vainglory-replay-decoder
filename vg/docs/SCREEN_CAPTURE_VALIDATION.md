# Local replay-screen verification

This adapter is separate from binary decoding. It hashes one explicit numbered
replay family and one exact PNG, optionally captures only a foreground Windows
game window, executes local OCR, and uses the existing independent manual
final-screen comparator. It never starts or modifies a client or practice slot,
sends input, changes desktop focus, or uploads files. All output files are new
paths in an existing private directory.

## Windows native capture (operator present)

Use a normal, authorized replay playback and display the required screen.
Find the PID of your existing Vainglory game instance:
 
    Get-Process Vainglory | Select-Object Id, ProcessName

With the game visible, launch the command below from a terminal and return to
the game before the countdown ends. Pillow with the Windows window-capture
parameter (11.2.1+) is needed.

    python -m vg.tools.screen_validation capture-windows replay.0.vgr --pid 1234 --stage final_screen --display-time 24:47 --delay 5 --screenshot private/screen.png --receipt private/receipt.json

The adapter checks the readable Default input desktop, exact foreground PID,
allowed game executable filename and foreground window again after capture.
It uses window-only capture, never crops the entire desktop. A black/empty
capture or changed replay is rejected. An interrupted capture may leave an
orphan PNG, which is not a validated receipt. Capture UTC is wall-clock time,
not game time. The stage and optional displayed clock are caller declarations,
not authenticated frame classification.

If the game is absent, the computer is locked, a different window is foreground,
or the screen cannot be reached safely, stop. Do not inject a replay, change
client configuration or try to bypass the restrictions. Wine support is a
future separate adapter; import a PNG produced by a safe backend instead.

## Reuse an existing screen

    python -m vg.tools.screen_validation prepare replay.0.vgr --screenshot old.png --stage final_screen --receipt private/receipt.json

The receipt records a content hash and exact numbered replay scope; it does
not invent the original capture wall time. The visible screenshot remains
an observation and not proof that the replay is authentic.

## OCR and independent review

Install optional Pillow, NumPy and EasyOCR in your local review environment.
OCR models must already exist: no model downloads or external OCR service.

    python -m vg.tools.screen_validation ocr replay.0.vgr --screenshot old.png --receipt private/receipt.json --language ko -o private/ocr.json

Whole-image OCR can miss rows and must not be considered truth. Optionally
calibrate the KDA columns in one specific client layout by supplying a JSON
with exact image dimensions, 3 or 5 rows, first-cell box [left,top,right,bottom]
and positive vertical step per side:

    {"schema_version":"vg.screen-kda-grid.v1","image_size":[3094,1870],"rows":5,
     "left":{"first_box":[938,560,1064,608],"row_step":156},
     "right":{"first_box":[2610,560,2745,608],"row_step":156}}

These pixel coordinates are an example calibrated to a historical Windows
window layout, not universal. Recalibrate whenever HUD, aspect ratio, UI
scaling or scoreboard layout changes. The tool rejects mismatched dimensions,
out-of-bounds/overlapping cells, and wrong screen halves. It recognizes each
KDA cell separately with digits and slash only; fragmented/multiple strings
are withheld. No CS, level, winner or actor identity is inferred from this grid.

    python -m vg.tools.screen_validation ocr replay.0.vgr --screenshot old.png --receipt private/receipt.json --kda-grid private/grid.json -o private/kda.json

Before reading decoder output, manually transcribe and independently map actor
IDs using the procedure in FINAL_SCREEN_COMPARISON.md. Record visible clock
and CS only when actually observed; do not guess, or treat a missing count as
zero. Supply the manual v1 final-screen observation.

    python -m vg.tools.screen_validation compare replay.0.vgr --screenshot old.png --receipt private/receipt.json --observation private/observation.json --ocr-candidate private/kda.json -o private/review.json

The underlying comparator reports matched/mismatched/unavailable/not-observed
K/D/A and CS. OCR is assessed independently as a per-screen-side multiset of
KDA triples (not actor identity). Candidate rows may match a multiset without
proving player-specific identity. All reports remain ineligible for definitive
indexing. CLI exits 0 for matched EOF counters, 1 for mismatched/unavailable
counters, 2 for invalid evidence or unsupported capture.

For new mid-game level/tower evidence, take separate receipts at
mid_scoreboard, level_before, level_after, tower_before and tower_after;
optionally retain visible game clocks. Do not apply EOF comparison to these
screens. Label side mappings and observed transitions separately and compare
to bounded record intervals via SCREEN_EVIDENCE.md. Equal record timestamp
does not establish the rendered video frame/server tick.

## Verification limits

No new native replay run was attempted during implementation: the available
Windows console was active and no game client was foreground. Existing two
retained 5v5 final screen images were rechecked against their previously
recorded SHA-256 receipts, independently visually transcribed, and passed
80/80 K/D/A/CS comparisons. Whole-image OCR matched 17/20 side KDA rows, with
three absent and no wrong recognized triples. Using the explicit 3094x1870 grid on those same two screenshots,
20/20 complete KDA rows matched the separate visual transcription, zero
wrong and zero withheld. This is a calibrated regression on two existing
screens, not an unseen-layout OCR accuracy claim. These are
historical repeat observations, not new independent matches. Do not interpret
them as competitive result authentication. All private screenshots/source
replays and actual transcriptions remain local and outside the repository.
