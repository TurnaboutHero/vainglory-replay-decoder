# Cloud solo-practice replay capture: verified procedure and candidate harness

## Observed result, not a decoder accuracy claim

On a private, previously authorized free Linux workspace, the original unmodified
32-bit Windows client ran under Wine 11 new WoW64, Xvfb 1280×720×24 and
software OpenGL. Native window focus was the decisive input repair. An initial
anonymous fullscreen game window had no usable X input focus; simple clicks
did not open PLAY. A harmless xev test then recorded button press/release and
key press/release. X11 tree inspection identified the unnamed game top-level
window (class vainglory.exe, 1282×722) with the actual 1280×720 child. Explicit
focus of that top-level window enabled native menu input.

The operator selected **PRACTICE**, with the single temporary guest and EXIT
PRACTICE visible before locking a hero. No account login, real-player queue,
existing/private replay or external upload was used. Actual arena load,
in-play scoreboard, surrender, native REPLAY, replay controls, pause, 5×
selection and replay terminal result were all observed. The **generated** own
test VGR family was copied privately and hash-checked before clicking REPLAY.
Software rendering took several minutes; the client RSS reached about 2.1 GiB
in live loading and 2.76 GiB in replay. Cgroup OOM count remained zero.

Independent screen observations, with all identity information excluded:

| Evidence stage | Visible time | K/D/A | Level | Gold | Team kills |
| --- | --- | --- | --- | --- | --- |
| Live HUD | 2:03 | 0/0/0 | 1 | 30,249 | — |
| Live scoreboard | 2:33 | 0/0/0 | 1 | 30.3k | 0:0 |
| Live terminal Surrender | 2:58 | 0/0/0 | 2 | 30.4k | 0:0 |
| Native replay HUD | 0:40 | 0/0/0 | 1 | 30,000 | 0:0 |
| Replay controls | 1:00 / 2:38 | 0/0/0 | 1 | 30,060 | 0:0 |
| Paused replay | 1:27 / 2:38 | 0/0/0 | 1 | 30,141 | 0:0 |
| Replay 5× | 1:45 / 2:38 | 0/0/0 | 1 | 30,183 | 0:0 |
| Replay terminal Surrender | 3:30 | 0/0/0 | 2 | 30.4k | 0:0 |

**Do not equate the clocks**: live terminal 2:58, visible replay scrubber total
2:38, replay terminal 3:30. The 16-fragment generated recording (1,202,655 bytes)
has accepted framing with 826 record-local ticks, ending at 158.070938 s;
this agrees with the scrubber total rounded to a second. The native game-clock
projection is unsupported: the first section interval has 26.761088 s game
delta against 10.051477 s record delta. No exact frame/server tick claim.

Using decoder revision fdd0b59f445e4403e3f726b1d588d651b1ab187b offline:

- Exactly one corroborated actor, hero and decoded name independently match
  the sole blue guest visible in screenshots. Mode is GameMode_5v5_Practice.
- Individual K/D/A = 0/0/0 agrees with both terminal screen readings. Native
  minion_kills = 0 agrees with the replay HUD CS 0; the live terminal
  summary's third numeric column is not treated as CS.
- Native ending gold balance / net worth 30,414 is consistent with 30.4k
  displayed in both terminal summaries.
- End request queued at record time 158.070938 s, raw reason 2, raw team 2;
  screen cue is Surrender. No generalized end-reason or victory inference.
- Standard full-roster comparator intentionally remains withheld: one player
  does not meet complete 3v3/5v5 roster; team-series, inferred victory, projected
  final duration, level transition decoding and turret changes are unverified.
  The two visible levels are evidence for a future independent level test,
  not decoded level success.

This was a new, actually played **own practice replay**, not an arbitrary
external VGR import or a scored competitive match. The generic screenshots,
VGR data and identities remain private and are not committed.

## Candidate reusable harness (offline-tested, not live-tested as packaged)

The original experiment used a private Linux shell wrapper and a separate
authorized control host. The candidate runner generalizes its narrow workflow,
including a fixed mount alias rather than the original experiment's absolute
paths; this packaging difference still requires an explicitly approved live
test. It does not acquire credentials, provision a cloud, change billing,
download or install game/runtime, automate arbitrary gameplay, or transfer
private data. It uses the original executable, no edits. It requires a
previously verified original client, Wine 11 runtime containing bin/wine,
existing **disposable, no-account** WoW64 prefix/home, and locally extracted
official x11-utils with its needed shared library. The validated run used the
Ubuntu 24.04 x11-utils and libxcb-shape0 packages; install nothing globally just
for this procedure. Test disk availability, runtime, executable SHA and local
package provenance separately. Keep ≥1 GiB free during execution.

Only after owner approval of normal server startup **and solo practice**, run
with six non-overlapping canonical private paths and original executable SHA.
Do not put private inputs/output inside Git. Keep the server scope narrow:
network-enabled ordinary client startup/solo practice only; no imported/user
VGR, account/login, real players, remote sharing, or non-game endpoints. The
runtime sandbox uses private mounts and a cleared environment; no existing
user replay archive, home, credentials or source tree is included. It cannot
prove all network endpoints of a closed-source game or protect against a
malicious host; use owner-trusted original client only.

    bash vg/tools/wine_practice_runner.sh --approved-solo-practice \
      "$CLIENT" "$WINE_RUNTIME" "$DISPOSABLE_PREFIX" "$DISPOSABLE_HOME" \
      "$EXTRACTED_X11_UTILS" "$NEW_PRIVATE_OUTPUT" "$ORIGINAL_EXE_SHA256"

The runner is bounded to 20 minutes from launch and stops its own Wine server
on exit; the cloud provider itself must be stopped and its stopped state
verified separately even if the harness fails. It is not a cloud billing
watchdog. Run a separate independent hard-stop deadline for any paid-capable
provider. A second invocation must use new output and a clean disposable
prefix/home; don't remove earlier recordings to satisfy a precondition.

The runner first captures exact X11 tree and harmless input test logs. For
each sample it writes an atomic XWD, sequence, UTC wall clock, local process
liveness, and window tree. Convert/view XWD privately with a local XWD viewer
or Pillow (the original Xvfb XWD is 32-bit BGRX pixels, no remote OCR). Review
the **latest** image and compute its SHA256. The controller is a manual
attestation gate, not an image classifier: it verifies full 1280×720 XWD byte
extent/hash, new sequence, previous action acknowledgement, expected stage,
explicit known cues and fixed coordinates. It cannot verify that the human
or agent correctly read the cue. If an unexpected menu, login prompt, real-player
queue, party, crash, layout change, ambiguous cue or capture mismatch occurs,
stop immediately; never guess a click. State/command files are not a security
boundary against malicious game code.

    python -m vg.tools.wine_practice_control "$NEW_PRIVATE_OUTPUT" \
      home focus sample-004.xwd "$REVIEWED_XWD_SHA" \
      --window-id "$OBSERVED_GAME_WINDOW_ID" --confirm-manual-review

Next, after the focus is acknowledged and a fresh home sample confirms PLAY:

    python -m vg.tools.wine_practice_control "$NEW_PRIVATE_OUTPUT" \
      home play_visible "$NEW_SAMPLE" "$NEW_SHA" --confirm-manual-review

Review every new screenshot. Exact subsequent stage / positive cue pairs:

| Stage | Cue required before command |
| --- | --- |
| play_menu | practice_only |
| practice_hero | one_guest_exit_practice |
| skin | default_skin |
| talent | none |
| talent_confirm | select |
| build | select |
| live_hud | solo_arena |
| live_scoreboard | single_guest_surrender |
| live_terminal | terminal_surrender_saved |
| replay_hud | native_replay |
| replay_controls | pause_visible |
| replay_paused | plus_visible |
| replay_faster | plus_visible |
| replay_terminal | terminal_surrender |

Before native REPLAY, retain only the newly generated own-practice VGR family
from the disposable prefix, not an arbitrary external replay. Copy into a
new private sibling directory **not mounted inside the network-enabled game**.
Once terminal screen is observed, compare every source file to its copy and
generate SHA256SUMS using sorted explicit file names. The helper below
copies and verifies the one explicit family, checks source hashes before and
after copying, and writes its manifest only on success. Use a private mode
0700 parent for the new snapshot, separate from the disposable prefix and
the game output mount.

    python -m vg.tools.wine_practice_control snapshot-own-practice \
      "$DISPOSABLE_PREFIX" "$EXPLICIT_OWN_SECTION_ZERO" "$PRIVATE_OWN_VGR_SNAPSHOT" \
      --confirm-own-generated-only

If any file still grows,
is empty, missing, duplicate, malformed or has a digest mismatch, stop and
withhold. The snapshot must contain only one contiguous family starting at
section zero and its SHA256SUMS manifest. Pass the path only on live_terminal:

    python -m vg.tools.wine_practice_control "$NEW_PRIVATE_OUTPUT" \
      live_terminal terminal_surrender_saved "$NEW_SAMPLE" "$NEW_SHA" \
      --snapshot "$PRIVATE_OWN_VGR_SNAPSHOT" --confirm-manual-review

The controller refuses unsafe order, stale samples, hash mismatches, absent
manual review and a missing/invalid snapshot. The runner independently allows
only the corresponding fixed focused-window actions. Stop on final replay
terminal after retaining the image, or immediately on any blocker:

    touch "$NEW_PRIVATE_OUTPUT/stop-now"

Do not exit via a rating, social, account or matchmaking action. Preserve
the private evidence and stop provider runtime. Use the existing offline
decoder and source-bound screen receipt/ingestion tools for further comparison;
do not relabel a single-player practice as complete standard roster.

## Remaining automation

1. Establish a separately approved scoped cloud control channel; this run's
   client/render/capture process was entirely Linux cloud, but the command
   controller and evidence retrieval used an authorized local computer's
   GitHub CLI/private SSH tunnel. It did not use the user's physical desktop.
   Thus the execution bottleneck is resolved for own practice; truly
   unattended operation while all local PCs are offline is not yet proven.
   Use supported provider authentication in the control host only with owner
   consent (do not copy tokens/keys from a personal machine).
2. Add a stage classifier with conservative positive-cue checks; continue to
   withhold ambiguous, mismatched and non-terminal screens. Validate each
   action acknowledgement and process state with a hard timeout.
3. Only after additional explicit approval, evaluate importing **existing**
   VGR under a safe runtime with no unauthorized upload; own replay success
   does not establish safe network-isolated import. Never expose a private
   replay to the online client without approval and isolation.
4. Collect varied legitimate test cases, including real level/tower changes
   and nonzero K/D/A/CS, then validate screenshots independently instead of
   using this all-zero solo match as broad decoder accuracy evidence.