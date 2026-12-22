# Recorded values and client display evidence

`decode_player_state` and the default state-json CLI add `display_values` with
schema `vg.client-display.windows_2026_10_11.v1`. Existing player resources,
record times, recording-client status and definitive admission are preserved.
Legacy unified JSON and batch state JSON include this object through their
existing player-state service. Final-safe output continues withholding final fields.

Each `gold` row is identified by recording-scoped `native_actor_id`. `raw.value`
is resource 7, with the same native field provenance as `players[].net_worth`;
`players[].gold_balance` remains the distinct spendable resource 6. `observed`
is null by default. `direct_raw_candidate` is a stateless float32 formatter
estimate marked `estimated`. It can differ from cached game text.

The documented client refreshes only when `trunc(float32(resource7 *
float32(0.01)))` exceeds its previous 100-gold bucket. The formatter receives the
actual resource value at that update and applies `float32(0.001)` and `%.1fk`.
An EOF number cannot recover the last UI refresh, and rounding down to a bucket
does not recover that formatter input. The Python formatter remains a candidate
outside the named validation corpus, including platform rounding edge cases.
See the [native display study](RUNTIME_DISPLAY_2026-10-03.md) and
[terminal-call validation](TERMINAL_DISPLAY_CALLS_2026-10-11.md) and the
[fresh 5v5 holdout](DISPLAY_HOLDOUT_2026-10-11.md).

## Clock projection

`time.raw.seconds` is the native anchor plus recorded interval at the selected
boundary, or null with `status=unknown` when mapping is unavailable. It is not
certified match duration. The last anchor is reported separately. Supplying
`playback_speed=5` (CLI `--playback-speed 5`) adds a conditional
`playback_clock_estimate`: last anchor plus record interval times speed. Its
reason states the open-gate and constant-speed assumptions. Actual frame deltas,
pauses, seeks and float32 stores are unavailable from EOF state, so an estimate
does not acquire an observed label. Without a supplied speed the estimate is null.

## Estimating the last displayed gold label

For an untimed replay with one queued end request, inspect
`display_values.gold[].recorded_refresh_candidate`. A supported row contains
`status` set to `estimated`, a `label` and a `reason`. A timed query, an
ambiguous or missing end request, or an unsupported resource leaves the
candidate null. Every framed `03f1` counts toward uniqueness, including
layouts that cannot populate `end_requests`. At recorded end, the optional
`query_timing.coverage.unsupported_end_record_count` reports how many were
omitted. Any such record also withholds the recorded team sum in a screen
comparison. Direct resource readings remain available. A usable record order
is sufficient even when the game clock cannot be projected. The estimate uses
only the replay.

The reader preserves the existing float32 stores for each actor. After all
changes at an identical record timestamp, it considers the last net worth
at that timestamp, including across section boundaries. It retains the value
when its 100-gold bucket exceeds every earlier completed bucket. The first
completed group supplies the initial value. The decoder formats the retained
amount once. For example, separate updates from 980 to 1015 and then 1090
give an estimate of `1.0k`. If both credits have the same timestamp, the
estimate is `1.1k`. A direct formatting call on 1090 gives `1.1k` in both cases.

The UI can skip an update, redraw after a seek, or use a different schedule
from the record stream. The real refresh times are unknown. The estimate
leaves `observed`, `reconstructed`, spendable balance, net worth and final
eligibility unchanged.

### Retrospective comparison

The counts below compare exact label text with complete archived scoreboards.
Rows were paired using the team roster and hero portraits before scoring.
The calculation was frozen before checking the additional recordings.

| Historical sample | Direct EOF label | Refresh estimate | Formatted team sum |
|---|---:|---:|---:|
| Four development games, 5v5 | 15/40 | 40/40 | 8/8 |
| Three additional games, 3v3 | 11/18 | 18/18 | 6/6 |
| One additional game, 5v5 | 6/10 | 10/10 | 2/2 |

The team check formats the sum of unrounded recorded net worth once per side.
Two other candidate images showed a single player and were excluded because
their rosters differed from the recordings. All scored images were historical.
Some recordings had prior project use. The additional group tests this fixed
rule on a small sample. Exact server gold, other builds and future playback
conditions remain unverified.

## Optional runtime receipt

Pass a parsed receipt as `runtime_evidence=receipt`, or use CLI
`--display-evidence receipt.json`. The accepted input schema is
`vg.terminal-display-observation.v1`, as illustrated by the
[two-case receipt](evidence/2026-10-11-terminal-display/summary.json).
Exactly one case must match `replay_scope`; terminal evidence cannot attach to a
timed capture. The case must cover the same source section count and actor set,
and every resource-7 value must equal decoded EOF state. Float32 values/bits,
formatter labels, increasing buckets, event ordering, recorded clock/last anchor,
one terminal/final callback and artifact hashes are checked. The supported
observation client is the documented LAA build, not the recording's original build.
The last time formatter may precede the terminal call or follow the final
callback. In both observed orders its float32 input must equal the terminal
clock exactly; a stale differing input is rejected. Unknown recorded-time
mapping remains unknown even when a separate runtime label can be reproduced.

`observed.status=supplied_runtime_observation` reports that receipt's label,
formatter input, call sequence and trace/screenshot/client/collector hashes.
`reconstructed.status=reproduced_from_observed_formatter_input` reports a label
reproduced from the supplied formatter input. These call sequences describe the
last UI update, which may precede the recorded-end resource boundary. Both remain
distinct from `raw` and from the stateless candidate. Time reconstruction uses
integer seconds from the supplied time formatter. A receipt is not independently
authenticated by matching hashes in its own contents; the source explicitly says
`supplied_receipt_not_independently_authenticated`. Supplied certification flags
are ignored, and no value becomes definitive.

The CLI requires a UTF-8 JSON object with unique field names and finite
numbers. Python callers can use `parse_display_evidence(data)` on the original
bytes before passing the dictionary. Section and callback counts must be
integers. Every selected gold and clock event must have its own positive
sequence number. An explicit screen or retained-label disagreement rejects
the observation. A missing clock projection must be represented by an explicit
null in `decoder_eof_seconds`.

With a validated observation, `gold[].observed.matches_direct_raw_label`
compares the supplied label with the current resource-7 formatter candidate.
`time.observed.display_minus_projected_whole_seconds` subtracts truncated
projected seconds from truncated observed formatter seconds. A missing
projection yields null. These comparisons describe a supplied observation
and do not certify the recording, the screen, or a server result.

Malformed, mismatched, incomplete or unsupported receipts are rejected; CLI
errors preserve existing output. Evidence files participate in output alias
protection and rehashing alongside replay inputs. They are never overwritten by
the report path. Source/build and server-final certification remain false, and
`definitive_analysis.eligible` stays false.
