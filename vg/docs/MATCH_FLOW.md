# Match flow from a local recording

Use **경기 흐름 분석 / Match flow** to scan an audited [timeline](MATCH_TIMELINE.md)
for a sustained change of leader, a large move in the gap or a narrowing
deficit. Each report covers one recording. Keep the files private. Even with
local player aliases, detailed play histories can identify a match.

## Export and navigate

With Python 3.12 or newer, run these commands from the repository root.
Keep the numbered sections together and choose a separate existing output
directory. The decoder needs only the standard library.

```sh
python -X utf8 -B -m vg.decoder_v2.decode_match "replays/match.0.vgr" --format flow-html -o "reports/flow.html"
python -X utf8 -B -m vg.decoder_v2.decode_match "replays/match.0.vgr" --format flow-json -o "reports/flow.json"
```

Open the HTML locally in a modern browser with JavaScript enabled. It contains
the original timeline and the compact flow summary, with no external assets.
The language button switches between Korean and English. The original default,
state, safe, debug and timeline exports keep their formats. Timed cutoffs,
actor filters, display evidence and playback speed do not apply to flow exports.

1. Select **누적 골드 / Net worth** or **킬 / Kills**. Read the gap above zero
   for team 1 and below zero for team 2. Both are recorded team groups. Screen
   sides are unknown. The numbered strip shows sustained leads retrospectively.
2. Use **우세 전환 / Switches** for changes between sustained leaders. **지속 우세 /
   Leads** also includes the first lead in each span and resumptions by the
   same team. Switches are a subset. Avoid counting a turn twice.
3. Select **시작 / Start**, **확인 / Held** or **마지막 / Last** to inspect the
   first qualifying record, the first record proving the hold, or the last
   qualifying record. All panels move to the same tick. On mobile, use
   **선수 표 / Players** or **변화 기록 / Changes** to inspect that state.
4. Try **큰 변화 / Swings** or **격차 축소 / Recoveries**. The named team
   gained ground over the window. It may still be behind. The buttons show
   applied record times. For a window start, also check the requested cutoff.
   The timeline slider, keyboard controls and time entry remain available.

### 한국어 요약

상단 띠의 숫자가 20초 이상 앞선 팀입니다. 중간에 동률이 되면 유지 시간을
다시 셉니다. 같은 팀이 다시 앞서면 우세 재개로 표시합니다. 구간의 시작과
확인을 눌러 실제 기록 시각과 추정 경기 시각을 비교하세요. 아래 표에서는
그때까지 읽은 선수별 수치와 보유 아이템을 확인할 수 있습니다. 골드는 원본
누적값으로, 화면에 표시된 금액과 다를 수 있습니다. 우세 전환으로 승리 팀을
판단하지 않습니다.

## Rules and evidence

The signed gap is team 1 minus team 2. Every threshold is inclusive. The
defaults are navigation aids for both supported team sizes. They carry no
probability or claim of a decisive play.

| Team metric | Lead margin | Large change in 60 s | Deficit reduction in 60 s |
| --- | ---: | ---: | ---: |
| Recorded net worth (resource 7) | 500 | 2,000 | 1,000 |
| Sum of player kill counters | 1 | 3 | 2 |

- Measure on the record clock. Use the last tick at each distinct timestamp,
  including equal times across adjacent sections. Expose projected game time
  only when the mapping is supported. It can reverse. Never sort by projection.
- A valid 3v3 or 5v5 roster and consistent mode are required. Both teams
  need all contributions for the chosen metric. A missing value interrupts
  that metric. A record interval over five seconds interrupts both. A break
  starts a new comparison span without linking earlier leaders or windows.
  This limit is a conservative continuity rule. It cannot establish packet loss.
- A lead requires qualifying observations at least 20 recorded seconds apart,
  with every observation in between qualifying for the same team. A tie,
  smaller gap or brief opposing lead restarts the timer. Compare each sustained
  run with the previous sustained run in the same span. A switch's start is
  the start of the qualifying run. The actual zero crossing may be earlier.
- End a candidate window at each observed instant. Compare with the last
  tick through the cutoff 60 seconds earlier. Both must be in the same span.
  Stored endpoints can be more than 60 seconds apart. No value is interpolated.
  Swings use the absolute change of the signed gap. A recovery must start with
  a deficit and cannot pass through a tie or cross sides. It can end tied.
  Intermediate steps need not all move in the same direction.
- Within each metric and window category, rank by magnitude, breaking ties by
  earliest end. Keep up to three intervals, skipping overlap with earlier
  selections. A shared endpoint is allowed. Different categories can overlap.
- Kill counters can be corrected. Spendable balance and cached UI gold are
  excluded. No event identifies a victim, objective, item transaction or
  cause of a swing. A missing or unsupported termination record leaves the
  observed history usable within its bounds. The last tick, a leader and a
  recorded end request cannot establish the final result or actual duration.

## Compact JSON and API

```python
from vg.decoder_v2.match_flow import decode_flow

flow = decode_flow("replays/match.0.vgr")
for metric, values in flow["metrics"].items():
    for run in values["leads"]:
        if run["kind"] == "switch":
            at = run["confirmed"]
            print(metric, run["team"], at["tick"], at["record_time"], at["gap"])
```

`analyze_flow(decode_timeline(path))` reuses an existing decoder timeline.
`decoder_v2.match_flow.v1` summarizes supported recorded evidence only.

- Check `status`, `reason`, `source_status`, `end_request_status` and
  `clock.status` before using any metric. A supported summary can describe a
  recording that stopped early. `winner` and `duration_seconds` remain null.
- Inspect each metric's `status`, `missing_instants` and `spans`. No supported
  span means no comparison. An empty list on a usable span means no qualifying
  interval was observed. `clock.long_gaps` counts record intervals over the
  continuity limit. `rules` and metric thresholds travel with each report.
- `leads` use `kind` values `first`, `repeat` and `switch` in time order.
  `swings` and `recoveries` contain an unsigned `change`, the team that
  gained ground and `start_cutoff`. Use `start`, `confirmed` (leads only)
  and `end` snapshots for the applied times and values.
- Each snapshot has a zero-based timeline `tick`, `record_time` in seconds,
  nullable `projected_game_time`, `values` in `team_order` and signed `gap`.
  Use the full JSON record time with `--format state-json --at-record-time`
  to recheck a point. The viewer abbreviates times to hundredths of a second
  but jumps by the exact tick, so retyping a label may select an earlier tick.

## Synthetic regression checks

```sh
python -X utf8 -B -m unittest tests.test_match_flow tests.test_flow_export tests.test_match_timeline tests.test_timeline_view
node tests/timeline_browser.cjs
```

The optional browser checks require an existing local Playwright and Chromium.
Set `PYTHON` and `CHROMIUM_PATH` as needed. They open synthetic reports with
the network disabled, including touch, keyboard and missing-evidence cases.
