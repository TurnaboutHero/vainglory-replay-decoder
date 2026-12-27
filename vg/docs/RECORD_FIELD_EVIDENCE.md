# Optional recording evidence

Start with the #41 record inspector. These options are local experiments for
unprotected files you have permission to read. No client, network service,
external script or font is needed. Keep generated reports local. Even projections
without raw bytes can contain a distinctive sequence of observations.

```sh
python -m vg.decoder_v2.inspect_records match.0.vgr --field-evidence --format summary
python -m vg.decoder_v2.inspect_records match.0.vgr --field-evidence --format html -o review.html
python -m vg.decoder_v2.inspect_records match.0.vgr --field-evidence --group turret --snapshot --format json
python -m vg.decoder_v2.inspect_records match.0.vgr --field-evidence --group linked --format jsonl -o links.jsonl.gz
```

Open the HTML in a modern browser. The Korean controls **포탑 · 레벨** and
**벡터** use only observations through the selected record. **이전 포탑** and
**다음 포탑** jump to qualifying actions in the entire recording. In the vector tab the adjacent-section controls jump to that section's last observed sample. No missing section is skipped. A source
number opens its supporting record and clears the current filter. In **레벨 · XP**
use the previous and next checks to compare continuous and interval calculations.
**필드** exposes the exact ranges, the comparison result and available links.
The current JSON and page JSONL downloads include the snapshot fields of a CLI query with `--snapshot`. The HTML stores section numbers as strings for uint64 precision. Signed zero is preserved on export. Advance one ordered row with the arrow keys.
A same-time row may change a result even when the displayed time does not move.

## One physical file with repeated sections

Only for a single physical numbered file containing multiple complete section
headers, add `--packed` to the commands above. Two coordinates are available.

```sh
python -m vg.decoder_v2.inspect_records match.0.vgr --packed --field-evidence --file-offset 0 --snapshot --format json
python -m vg.decoder_v2.inspect_records match.0.vgr --packed --field-evidence --section 0 --offset 0 --snapshot --format json
```

* This mode requires a contiguous, framed input from the initial roster and
  initialization through every repeated roster, descriptor, anchor and hero
  snapshot. It refuses changes of member identity, side, mode or hero layout,
  missing baselines, time reversals, large gaps and unsupported termination
  sequences. It never guesses a boundary by searching for bytes in opaque data.
* The logical section and local byte offset remain available. The additional
  `file_offset` addresses exactly the same header in the unchanged file. Both
  locators reject an interior byte. No fragments are written out or renamed.
* A valid prefix can end without a terminal request. Even an observed request
  does not prove completion. The last observed timestamp, a projected clock
  and a match result are separate. A record tick groups consecutive equal
  timestamps inside a logical section. Neither video frame numbers nor server
  tick numbers are recovered.
* Omit `--packed` for the ordinary multi-file reader or to inspect a rejected
  file structurally. Never concatenate unrelated recordings. Never count files,
  distinct byte sequences or accepted prefixes as distinct competitive matches.

## What is being compared

Either new flag opts into `decoder_v2.record_inspection.v2`. Without them
the v1 row, default byte coverage and compatibility path remain intact.
All offsets below are **zero-based payload offsets** after the ten-byte header
and opcode. Lengths give the payload size. Ranges are half-open. Always check
the length. Projection coverage only measures the presence and width of typed
operands. One four-byte alias can make a whole record count as typed. No
percentage here measures the fraction of gameplay understood.

| Observation | Comparison and guard |
|---|---|
| Small tags | Compare the tag at +116 in 03F2/122,126 or +745 in 03F3/746,750 with the leading byte of 03F8/9,14 and 03F9/14. A zero tag can be valid. Reject reserved tags, ambiguous bindings and stale links. The short pair also requires a same-time snapshot and a fresh local binding before comparing an adjacent section. |
| Three components | Compare the first word and exact triple at +8 in 03FA/22 with +4 in a subsequent 03FB/22 at the same timestamp. Use a candidate once. A match only shows repeated operands. |
| Local status keys | Compare +10 in 043E/22 and 043F/34,38 with +4 in 0441,0443,0445/14 under a matching first reference. Clear on conflict, invalid layouts or section boundaries. This supplies no duration, effect or affected player. |
| Repeated keys | Compare the first word in 040D/22, 040E/30 and 040F/46 with the first word in 0410/22. Require one earlier key in this section and reject duplicate, reversed or reserved keys. The reference atlas calls these classes ActionFireProjectile and ActionDetonateProjectile. A matching number does not establish actual execution, hit, damage, owner or target. |
| Earlier numeric references | Use exact actor-word offsets only. For example 0419/30 uses +4 while 041A/14, 041B/14 and 043C/14 use +0. The earliest matching spawn is numeric context. Reuse, missing records and sentinel values prevent identity or causal attribution from the number alone. |
| Hero snapshots | Read +15 and three finite big-endian float32 components starting at +18 in 03F3/746,750. Show samples only with a corroborated local actor and matching team. Suppress across section boundaries and gaps. Earlier samples carry their own source record. The diagram compares the first and third numbers on equally scaled axes. It has no map, units, interpolation, position or destination claim. |
| Structure actions | Require a supported mode and both complete side-specific sets. Wait for a full signature when the opening sections have no such units or death. A partial set cannot roll over to complete a later section. Test definition counts, stable actor, side, finite stationary triple and repeated state flags. Only the matching victim word of 0430/14 increments a counter. A zero repeated operand with a clear flag waits for the same actor's action at the same timestamp. Never backdate from a later action. |
| Level checks | Compare the continuous float32 model with all three operands at each valid repeat. After an inconsistency or stop, withhold that player's level candidate. An additional interval comparison starts at the preceding direct observation, checks the current prediction **before** reading a new baseline and cannot repair the original model. |

`--group linked` selects records with explicit earlier source links.
`--group turret` selects structure actions. `--group drift` selects an XP comparison where the continuous or interval model disagrees. Earlier rows stay addressable by
sequence number. `P`, `A`, `T`, `B` and `E` aliases have separate namespaces
and recording-local scope. Equal tag strings can recur in another section.
Use the link and its source instead of treating a filter match as identity.
Unsupported lengths remain opaque and unparsed suffixes remain explicit.
Invalid clocks disable comparisons while exact-layout wire fields can still
be inspected. Nonfinite floats have null values.

Tower counts are candidate scoreboard icons derived from the opposite
team's structure victims. Team numbers follow the recording and require
independent evidence to map to screen sides. No single-player credit,
reward, objective result, surrender, winner, exact match duration, game
version or server result follows. Other modes and unconfirmed layouts remain
unsupported. To test a new interpretation, freeze the rule, keep copied or
extended recordings together, label a screen or continuous clip separately,
and compare both the eligible observations and the abstentions. A counter
change and a nearby effect do not identify the target of a kill.
