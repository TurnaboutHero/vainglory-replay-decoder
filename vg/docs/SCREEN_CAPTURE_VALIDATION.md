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

## Next native acceptance run (new independent evidence)

This is a runbook, not an executed acceptance result. The operator or an
authorized separate Windows desktop must already have access to a legitimately
loadable replay. No unattended access to an active desktop, client patch,
practice-slot replacement, root access, or system-setting change is required
or authorized by this adapter. If normal replay load is unavailable, stop
rather than claiming a successful imported replay.

1. Freeze a new local output directory and one previously unreviewed recording
   family. Compare its content scope against the private inventory of previous
   successful captures before selecting it. Keep the source read-only; record
   client build/version, executable SHA-256, mode, window dimensions, playback
   path (full or seek), and exact original family scope. Do not include a merely
   relabelled or copied historical recording in the new-game count. No game
   identifiers, names, screenshots or raw replay data belong in source control.
2. On a released, unlocked desktop with explicit permission, use the normal
   client replay interface and select the matching game. Match both displayed
   rosters to that recording before any counter comparison; if roster or replay
   association is ambiguous, reject the run. No input or focus change by the
   capture adapter. If a standalone native client cannot load it, record entry
   failure rather than switching binaries or modifying client files.
3. Observe replay from the beginning. Record outcome at each gate: client home,
   replay selection, loading, game HUD with visibly progressing clock, in-play
   scoreboard, terminal result. A menu, static image, practice game or renderer
   window is not a replay-playback success. If possible use 5x for long quiet
   portions (record actual speed); slow to 1x for a chosen transition, retaining
   a continuous game-only clip with visible clock. Do not treat isolated PNGs
   as proof of continuity.
4. Capture a midgame and a final scoreboard, with distinct paths, stages, and
   visible clocks (omit obscured clock; never fabricate it). Set $replay to the
   read-only .0.vgr path, $gamePid to the verified game process ID, and $out to
   a new private output directory outside the checkout. Example commands:

       python -B -m vg.tools.screen_validation capture-windows "$replay" --pid $gamePid --stage mid_scoreboard --delay 10 --screenshot "$out/mid.png" --receipt "$out/mid.json"
       python -B -m vg.tools.screen_validation capture-windows "$replay" --pid $gamePid --stage final_screen --delay 10 --screenshot "$out/final.png" --receipt "$out/final.json"

   These are separate invocations only when the corresponding screen is visible.
   If game-window capture fails, use an independently saved game-only PNG and
   prepare, explicitly labelling it as retained evidence. Do not substitute a
   full desktop screenshot. Retain originals and hashes.
5. In the continuous clip, identify a level transition and turret icon or
   clearly identified turret-destruction transition without decoding the
   candidate binary first. Save distinct PNGs and receipts at level_before,
   level_after, tower_before, tower_after (and the cue frame through the
   existing screen-evidence interface). Record player/side, displayed levels
   and clock readings independently; turret icons are literal numbers or
   states until their semantics are demonstrated. An icon change without a
   clear cue does not establish a turret kill. If cue, side or continuity is
   missing, withhold that event.
6. Freeze manual observations before examining decoder counters or OCR. Map
   player IDs via independent roster/side associations, not the score being
   compared. Read visible pre/post K/D/A, CS, levels and turret icons; null
   means unavailable, not zero. Run compare on the final screen and follow
   [SCREEN_EVIDENCE.md](SCREEN_EVIDENCE.md) for the bounded midgame/event
   interval. Respect recording gaps, same timestamp writes, and screen-clock
   projection ambiguity. A level or turret observation without a comparable
   decoded field is unavailable, not counted as a pass or a server tick.
7. Report every selected game and gate outcome, separating native replay
   playback reached, native screen saved, manually compared/matched/unequal/
   withheld fields, OCR candidate matched, and independently observed
   transitions. Never mix holdouts with historical repeats. A single accepted
   game does not establish corpus-wide accuracy. Keep interrupted and failed
   evidence. Close only the game process that the authorized operator launched
   for the test.

### Environment decision boundary

Prior Windows controlled runs found two unmodified-client exits in loading,
including an access violation and a C++ allocation exception under a measured
2 GiB virtual address ceiling. An existing test copy with a changed
large-address-aware flag reached results on the same recording twice. That
is historical evidence for that setup, not permission for a new modification.

A later free x86-64 Linux/Wine test rendered the home and practice hero/skin
selection. Loading practice exited before replay; the virtual desktop variant
crashed before home with an access violation and no cgroup OOM events. No
address-space exhaustion was established in that variant and no replay
playback was demonstrated. Do not equate its exception code with the prior
Windows crash. It is not a working replay backend.

A released native Windows desktop with normal replay access is the shortest
viable acceptance path. An isolated, already authorized Windows VM with the
legitimately installed game and a working GUI is a potential replacement,
but it is not established by this project. Do not provision paid infrastructure
or wake stopped environments as part of this runbook. If a future Wine attempt
is approved, first measure a single controlled run with the original trusted
client, preserve exact terminal logs, process exit status, address-space
availability and visible loading milestones; change one supported environment
variable per subsequent run only. No replay import occurs until ordinary
gameplay loads, and no compatibility workaround may bypass protected access.
