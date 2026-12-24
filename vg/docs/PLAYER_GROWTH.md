# Player growth and observed builds

**선수 성장 분석 / Player growth** compares a pair of recorded players on
one clock. A single offline HTML file also contains [match flow](MATCH_FLOW.md)
and the original [timeline](MATCH_TIMELINE.md). Local aliases can still be
identifying when combined with detailed match statistics. Keep exports private.

## Run from the repository root

Use Python 3.12 or newer. The decoder uses the standard library. Keep the
numbered sections of one recording together. Use an existing output directory
separate from your inputs.

```sh
python -X utf8 -B -m vg.decoder_v2.decode_match "replays/match.0.vgr" --format growth-html -o "reports/players.html"
python -X utf8 -B -m vg.decoder_v2.decode_match "replays/match.0.vgr" --format growth-json -o "reports/players.json"
```

Open the HTML locally in a browser with JavaScript enabled. There are no
external assets or runtime network requests. Both formats cover the entire
recording. Time cutoffs, actor filters, playback speed and display receipts
remain options for the separate state export. Existing exports keep their
formats. For a specific marker, pass its full-precision `record_time` to
[`state-json --at-record-time`](PLAYER_STATE_TIME_QUERY.md).

## 두 선수 비교하기

1. **상대 팀** 또는 **같은 팀**을 선택하고 두 선수를 고르세요. A는 실선·원,
   B는 점선·사각형입니다. A와 B는 선택 순서이며 팀 번호와 별개입니다.
2. 누적 골드·CS·킬·데스·도움을 바꿔 가며 곡선을 누르거나 시간 막대를
   움직이세요. **3분 확대**로 가까운 변화를 구분할 수 있습니다.
3. **시점 고정**을 누르고 다른 시간으로 이동하세요. 선수 비교 표는 두 시점
   사이의 증가량으로 바뀝니다. 그래프의 수치와 보유 아이템은 현재 위치를
   따릅니다. **고정 해제**를 누르면 표도 현재 값으로 돌아옵니다.
4. **빌드**로 이동해 두 선수의 보유 상태를 확인하세요. 아이템 이름을
   검색하거나 변화 유형을 선택합니다. **아이템 전체 관측**에는 짧게
   보인 구성과 이후 기록이 부족한 경우도 포함됩니다.
5. **구간**에서 팀의 우세 전환이나 격차가 줄어든 구간을 선택한 뒤
   **비교**로 돌아오면 같은 기록 위치에서 선수별 수치를 볼 수 있습니다.

## Navigate and interpret

- Choose opponents, teammates or all other players. Swap A and B without
  moving the cursor. The table difference is A minus B. Teams 1 and 2 come
  from consistent recorded groups. Player aliases apply only to this file.
- Select net worth, CS, kills, deaths or assists. The chart shows sparse
  steps on the record clock. The default table shows values at the cursor.
  Pin one tick and move either way for gains from the earlier to the later
  endpoint. Unpin for the current values. Current inventory stays at the cursor.
- Use the slider with the arrow keys, Page Up/Down or Home/End. The chart
  and team views share one cursor. Three-minute zoom affects the player chart
  only. The slider always covers the full recording. A projected time is
  selectable only when mapping is supported and the cutoff selects one prefix.
- Use the build marks or the keyboard-accessible change list. Search by item
  name and filter by A, B or both. The list follows the cursor. Previous and
  Next move to distinct matching ticks. The original feed retains the ordered
  low-level changes. The player chart uses the last tick at each record time,
  even where adjacent sections share a time. Selecting an earlier tick in
  that group withholds the pair comparison until the group is complete.
- A dash indicates insufficient evidence. A missing field does not invalidate
  another player's supported fields. A missing start, mixed recording,
  unresolved team layout or unsupported clock prevents pair analysis. A
  missing end request is flagged separately. No report establishes a winner,
  exact game duration, hero role, victim, transaction or cause.

## Growth rules

K/D/A and CS use the recorded counters. Net worth uses cumulative resource 7.
Balance (resource 6) and estimated cached scoreboard labels never enter growth
calculations. The display rounds amounts to at most two decimal places.

A missing or decreasing value ends its own comparison span. A gap **over
five recorded seconds** ends every span. Each affected field must appear
again in the sparse changes before a new span starts. The original state
table may still show an older value through a gap. A long interval between
changes of a single counter is harmless while the record clock is continuous.
These thresholds are navigation choices and cannot diagnose lost packets.

For each eligible tick, use the last tick at or before **60 recorded seconds**
earlier. The two ticks must be in the same span. Calculate the per-minute
rate as `(end value − start value) × 60 / elapsed record seconds`. Use actual
elapsed time, which can exceed 60 seconds. For a pinned interval use its
actual endpoints. Shorter pinned comparisons can show a gain while withholding
a rate. Neither projections nor missing samples are interpolated.

**Largest gain** finds the largest positive net increase across the trailing
windows of each player, independently for CS and gold. Ties take the earliest
end. The first complete window counts even if the last change preceded it.
A flat metric has no positive highlight and can still have a measured rate
of zero. Follow the start and end buttons to inspect the evidence.

## Inventory rules

The inventory uses HUD-eligible entries. Group by definition, preserve the
sorted quantity of each held instance and ignore slot order. Two slots with
one unit each differ from a single slot with two units. A zero quantity still
occupies one observed slot. An empty observed inventory differs from missing
inventory.

The default filter compares successive configurations retained through a
later tick at least **two recorded seconds** after the first observation.
A replacement at that tick cannot confirm the previous state. The rule is
retrospective. Elapsed record time does not constitute a second inventory
sample. An initial or resumed baseline has no difference. A brief disappearance
and return to the same retained set produces no change. Never compare across
a break. The full item history preserves short and unresolved configurations
for review. A difference describes observed holdings only.

## JSON and verification

`decode_growth(path)` and `analyze_growth(decode_timeline(path))` return
`decoder_v2.player_growth.v1`. The HTML embeds that same object in an inert
`growth-data` block, alongside separate timeline and team flow JSON.

| Field | Meaning |
| --- | --- |
| `status`, `reason`, `source_status` | Overall availability and original recording status. Check each field independently. |
| `clock`, `rules`, `point_fields` | Record axis, projection status, gaps, thresholds, units and sparse point layout. |
| `players[].series[field].spans` | Inclusive tick bounds with sparse `[tick, record_time, projected_game_time, value]` points. Hold each value through its span only. |
| `window_ready`, `largest_gain` | Gold and CS coverage and optional highlight. Includes requested cutoff, applied endpoints, actual duration, gain and normalized rate. |
| `builds.states[]` | First observation, inclusive last tick, optional `held_by`, grouped items and per-definition differences. |
| `kind` | `baseline`, `resumed`, `change`, `return`, `brief` or `edge`. Only `change` contributes to the default filter. |
| `winner`, `duration_seconds` | Always null. End requests remain recording observations. |

Run synthetic tests with Python. Optional browser tests require Node,
Playwright and Chromium. Set `PYTHON` and `CHROMIUM_PATH` if needed.

```sh
python -B -m unittest tests.test_player_growth tests.test_growth_export
node tests/timeline_browser.cjs
```
