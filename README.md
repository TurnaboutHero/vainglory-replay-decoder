# Vainglory Replay Decoder

English · [한국어](README.ko.md)　|　[Decode map](vg/docs/DECODE_MAP.md) · [Run locally](#start-here) · [Technical guide](README.research.md)

This offline research project **reconstructs match state from binary events** in Vainglory `.vgr` recordings.
Follow a player's score back to the record that changed it, even when several records share a timestamp.
We mark unresolved meanings with `?`.

![Synthetic viewer. At 02:01.500, player A’s kills go from 4 on row 5 to 5 on row 6. Deaths stay at 1 and assists at 7.](vg/docs/examples/record-step.png)

*Synthetic example · Row 6 in the [2D viewer](vg/docs/REPLAY_VIEWER.md). Rows 5 and 6 both read 02:01.500. The highlighted row sets A’s kill count to 5.*

## What can you decode?

| Question | Status | What the decoder can tell you |
| --- | --- | --- |
| Where is each event in the file? | Verified | On supported layouts, read the timestamp, length, opcode, byte position and order within a timestamp. |
| What was each player's state? | Conditional | With a roster and a valid baseline, track team, hero, kills/deaths/assists, creep score (CS), held items and gold fields. |
| What changed at a given moment? | Conditional | Compare the state before and after one row and jump to its source. Game time depends on clock anchors. Ambiguous queries are withheld. |
| Which entity or resource changed? | Conditional | Check indexed state bytes on registered entities and the next stored resource-2 value. Visibility and mana remain unverified. |
| Did a skill or item activate? | ? | Selector words and numeric inputs leave activation, cooldown, hits, damage amounts and attribution unresolved. |
| Where did players move? Who won? | ? | The mapping to game coordinates, movement paths, winner and exact match end remain unknown. |

Game-engine playback, live server lookups and automatic collection from phones are unsupported.

## Evidence from recordings

Across **15 matches**, all **532 visible player counters** for kills, deaths, assists and creep score matched the recorded final screens.
The last two checks in the table compare stored state in the same 20 recordings. These historical samples can overlap, so their counts should stay separate. No new screens were captured.

| Check | Result | Scope |
| --- | --- | --- |
| [Final screens](vg/docs/FINAL_SCREEN_COMPARISON.md) | Player counters **532/532** · team kills **30/30** | The 138 player rows yielded 138 cells each for kills, deaths and assists, plus 118 visible CS cells. We excluded the 20 unreadable CS cells. |
| [24 bytes of entity state](vg/docs/RECORD_PLAYBACK.md) | **159,870 → 259,329** matches across 259,329 pairs | Compared unchanged initial bytes and ordered `042B` writes with the same next headers in 18 of 20 recordings. Two were withheld. Visibility remains unknown. |
| [Record order and lookup](vg/docs/REPLAY_VIEWER.md) | Sequential and indexed reads agreed across **9,796,157 rows** | One of the 20 recordings allowed structure only. A separate timeline check compared 541,587 common values and withheld 83. The two lookup paths share a reader. |

**Gold depends on the display.** The default candidate matched 130/138 player cells. Delaying updates after a death on the right side raised agreement on tournament screens from 62/70 to 70/70 and lowered it on earlier replay screens from 68/68 to 62/68.
[Samples and limits, including the earlier 259 checks on eight recordings](vg/docs/DECODE_MAP.md#evidence)

## From bytes to a score

`Opcode/length` uses the payload length in bytes. `+0` starts ten bytes into the record.
The hex patterns below are reader conditions. Each row stands on its own. `xx` varies.

| Opcode/length | Offset | Hex bytes | Decoded value | Meaning | Status | Notes |
| --- | --- | --- | --- | --- | --- | --- |
| `041C/22` | `+12…14` | `29 00 01` | 41, 0, SET | Set kills | Conditional | New value is the f32 at `+8` |
| `041D/14` | `+8…9` | `0B 00` | 11, ADD | Update assists | Conditional | Add the f32 at `+4` to the prior value |
| `041D/14` | `+8…9` | `02 00` | 2, ADD | Resource-2 input | Verified | Screen unit `?` |
| `03F1/6` | `+0…3` | `xx xx xx xx` | u32 | Team field in an end request | ? | Winner unverified |

[Decode map · fields and gaps in 57 layouts](vg/docs/DECODE_MAP.md)　·　[Separate exercise · a synthetic 24-byte CS record](vg/docs/SYNTHETIC_RECORD.md)

## Research roadmap

- Locate the first resource divergence in changed windows and keep withheld inputs in the accounting.
- Seek independent screen evidence to distinguish selector records from activation, and item possession from use.
- Check matching times, entities and records for counterexamples before displaying game coordinates or a winner.

## Start here

Use a Python 3.12 or 3.13 virtual environment. Run these commands beside `pyproject.toml` at the repository root.

```sh
python -m pip install .
vgr-web
```

Choose **예시 점수판 보기** for a synthetic example in the Korean interface. To inspect a recording,
unzip it and select every part of one match together, starting with `match.0.vgr`.
The limit is 256 files and 32 MiB in total. [Scoreboard guide](vg/docs/LOCAL_SCOREBOARD.md) · Stop with `Ctrl+C`.

### Read the scoreboard

The recording can stop before the match ends. `0` is observed, while `—` on the scoreboard marks an unknown value.
Item holdings alone cannot establish when an item was bought or used.

### Save a report

Put all numbered parts in `replays` and create an empty `reports` directory. Pass only the first part to each command.

```sh
vgr-viewer "replays/match.0.vgr" --verify -o "reports/review.html"
vgr "replays/match.0.vgr" -o "reports/match.json"
vgr "replays/match.0.vgr" --format timeline-html -o "reports/match.html"
```

Open `review.html` and step one record at a time with the arrow keys. `--verify` checks indexed lookups against sequential playback.
[Commands, search and research guides](vg/docs/DECODE_MAP.md#tools)

After checking the original files for one recording, read the [recovery guide](vg/docs/HISTORY_STORE.md) and run `vgr-history recover --help` to keep a private copy and create a history report.

## Contributing

Include the layout and length, offset origin, expected result and a counterexample. A test with a synthetic input makes the result reproducible.
Keep original recordings, captures, player identifiers and private paths out of public submissions.

## Privacy and license

Use only authorized recordings. The scoreboard runs locally with match-specific aliases. Keep its port private.
Reports may contain names or paths, and even a sequence of observations can identify a recording. Keep reports local.

This is an unofficial project. The [MIT license](LICENSE) covers the project's original software.
Third-party game content, trademarks and item and hero reference data are outside that grant.
Redistribution rights for the reference data remain unverified.
