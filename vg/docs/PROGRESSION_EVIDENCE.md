# 스킬 단계와 경험치 대조

같은 선수의 상태 기록을 두 번 읽고, 그 사이의 연산으로 뒤의 값을 설명할 수
있는지 확인합니다. 이 기능은 로컬 연구용입니다. 원본, 화면과 개인 보고서는
비공개로 보관하세요.

```sh
python -B -m vg.decoder_v2.inspect_records match.0.vgr --progression-evidence
python -B -m vg.decoder_v2.inspect_records match.0.vgr --progression-evidence --format html -o progression.html
python -B -m vg.decoder_v2.inspect_records match.0.vgr --progression-evidence --group skills --ref P1 --snapshot
python -B -m vg.decoder_v2.inspect_records match.0.vgr --progression-evidence --group profile --format jsonl -o checks.jsonl.gz
python -B -m vg.decoder_v2.inspect_records match.0.vgr --progression-evidence --group progression-review
python -B -m vg.decoder_v2.inspect_records match.0.vgr --progression-evidence --group unexplained
python -B -m vg.decoder_v2.inspect_records match.0.vgr --progression-evidence --group synchronous-xp
```

번호가 붙은 여러 파일은 첫 조각을 지정하세요. 한 파일 안에 여러 구간이 있는
경우에만 [단일 파일 검사](RECORD_FIELD_EVIDENCE.md)의 `--packed`를 함께 사용하세요.
기존 출력 파일을 덮어쓰지 않습니다. 기본 v1과 `--field-evidence`의 v2 데이터 계약을
유지합니다. `--progression-evidence`는 v2 관측 기능을 포함하는 선택적 v3입니다.

1. **스킬 · XP 검증**은 연결 가능한 첫 강화 입력에서 열립니다. 숫자 세 개는
   가장 최근 상태에서 직접 읽은 단계 후보입니다. 입력과 연결된 열을 강조하며
   다음 상태를 관측할 때까지 그 값은 유지합니다.
2. **다음 대조**로 이동하면 같은 선수의 이전 관측, 이번 관측, 같은 기록 시각의
   끝을 볼 수 있습니다. 번호를 눌러 원래 행으로 이동하세요. 여러 선수가 한
   행에서 대조되어도 선택한 선수를 유지합니다. 다른 선수를 보려면 선택 상자를 쓰세요.
3. ‘행 단위’는 연산마다 XP를 단정밀도로 반올림합니다. ‘묶음 끝’은 XP를 더 높은
   정밀도로 누적해 같은 조각의 동일 시각 기록을 모두 읽은 뒤 대조합니다. 어느
   쪽도 관측값으로 계산을 재설정하지 않습니다. 두 방식이 모두 맞으면 구분할 수
   없습니다. 한번 모순이 생기면 다른 방식을 골라 성공으로 돌리지 않습니다.
4. **관측 변화 · 대응 연산 미확인**을 선택하면 두 관측 사이에서 해당 선수의
   대응 연산을 찾지 못한 변화만 보입니다. 두 관측이 속한 시각 묶음을 통째로
   검사합니다. 누락인지, 아직 해석하지 못한 다른 동작인지는 알 수 없습니다.
5. **전원 동시 XP 입력**에서는 각 선수가 같은 양의 XP 더하기 연산을 한 번씩
   받은 기록을 찾습니다. 이전 묶음과의 간격 및 선수별 원래 행을 확인할 수 있습니다.
   연산의 원인, 주기, 실제 획득은 미확정입니다.
6. 스킬의 선택 번호, 세 열의 순서, 화면 버튼, 실제 사용은 서로 다른 정보입니다.
   화면 버튼, 강화 성공, 포인트 소모, 사용·명중·피해, 패치와 승패는 미확정입니다.

## Data contract

Use `Inspection(path, progression=True)` in `vg.decoder_v2.record_inspection`.
The schema is `decoder_v2.record_inspection.v3`. Existing accepted player
state, level candidates, clocks and the original progression diagnostic keep
their own meanings. The new summary is under `progression_evidence`.

| Filter | Selected row | Evidence |
| --- | --- | --- |
| `skills` | Linked direct observation or modeled input | `advancement.skill` |
| `profile` | First record after a checkpoint's equal-time group | `advancement.checks` and `prior_profile` |
| `progression-review` | A comparison with no surviving common rule, or a stop | `advancement.review` and optional `stop` |
| `synchronous-xp` | Closure of an exact roster-wide XP ADD group | `advancement.synchronous_xp` |
| `unexplained` | Closure with a direct change and no tracked operand across either boundary or between them | `checks[].without_operand` |

`--ref` filters physical operands on the selected record. A closing record can
belong to a different player or have no references. Inspect `checks[].player`
for the subject of a comparison. Each check includes `previous`, `source`
and the inclusive `through` record. Use `--record N` for the exact row
or `--snapshot` to add `advancement_before` and `advancement_after`.
These snapshots contain the prefix decision and the last directly observed
rank words with their source records. Navigation links can take you forward
in a complete file. A prior snapshot never contains a future decision.
Full-input framing and roster checks still apply.

### What is read

Offsets are relative to the payload. Lengths exclude the opcode and framing.
Integers here are unsigned big-endian 32-bit words.

| Opcode / payload size | Offsets | Scope |
| --- | --- | --- |
| `03F3` / 750 then 746 | 554, 558, 562 | Three ordered selector words |
| `03F3` / same | 566, 570, 574 | Corresponding absolute rank-word candidates |
| `043A` / 14 | 0, 4 | Actor reference and selector. Bytes 8–13 stay opaque |

Only an exact layout contributes typed bytes. These words are wire
candidates even if the model stops. A previously linked actor with a
corroborated definition and side must have one initial snapshot and one
repeat per consecutive section. A selector must uniquely name a column
of the same stable, strictly ascending triple. The exploratory bounds
are 0–31 for selectors and 0–7 for three-bit rank candidates. They limit
model coverage. Higher inputs remain unsupported. A grant proposes one
increment to that column. For example, selector 8 for [0, 3, 8] proposes
an increment in column index 2. The last direct rank observation remains
unchanged until another snapshot. The next observation constrains the
aggregate change. It cannot establish the success of each individual
input. A downgrade, unmatched slot or overflow stops rank checks while
XP can continue. See [rank restoration and point gates](re_dictionary/progression_rewards/README.md).

### What is tested

A tick here is a contiguous run of equal recording timestamps in one
section. The first row outside it closes the group. An open final group
remains pending. An explicit record gap prevents that comparison and
blocks carrying the previous skills across the gap, including just before
its first following row. These checks inherit the
[existing XP gates](RECORD_INSPECTOR.md), including exact widths, lifetime,
finite operands, layer and loop guards. An operation outside those gates
cannot reopen a stopped model.

| Model | Resource 8 arithmetic | Point of comparison |
| --- | --- | --- |
| `step32` | Original binary32 progression model | At the snapshot record |
| `wide_tick` | Accumulate resource 8 in binary64, project once to binary32 for the check | End of the same tick |

Both use the same SET values, zero floor, level and threshold changes.
A supported unit level request subtracts the preceding threshold once.
Each candidate must reproduce all three stored binary32 values bit for bit
(level, XP within the level, base requirement). Only the resource 8
accumulator retains extra precision. No threshold curve is fitted.
Rank comparisons use the same two sampling boundaries. The summary also
reports the cross-controls `wide_before_equal` and `step_tick_equal`
to distinguish precision from ordering.

* `matches` lists the immediate and end-of-tick results in that order.
  `step_sources` and `wide_tick_sources` partition the intervening inputs
  separately for each rule. The same operand can belong to different
  windows under the two hypotheses. Never add their counts.
* `xp_profile` and `rank_profile` intersect the surviving rules across
  every closed comparison in the recording. `joint_profile` takes their
  intersection. `ambiguous` keeps both, `contradiction` keeps neither,
  `unobserved` means no checks, and `unsupported` records a stop.
* `prior_xp_checks` and `prior_rank_checks` only score predictions when
  **earlier closed groups** had already narrowed XP to one rule. All
  actors closing together share that prior. Rank results cannot select it.
  `prior_*_distinct` counts the subset where the predictions differ.
  Count keys omitted from the sparse `counts` map have zero events. A
  denominator of zero provides no accuracy estimate.
* `expected_players` counts eligible linked actors.
  `missing_latest_snapshots` counts actors yet to be observed in the
  latest processed section. After a stop these refer to the processed
  prefix. `pending_snapshots` counts open comparisons.
  `pending_grants_by_profile` counts accepted inputs outside closed
  windows. `pending_grants` uses the end-of-tick count only if ranks
  uniquely support that boundary, otherwise the immediate count.

A compatible record describes internal consistency under these rules.
There is no verified producer build, server tick, UI skill mapping or
independent XP display oracle. Do not use this diagnostic to assert
a missing event, to infer kills or positions, or to correct the scoreboard.

### Direct changes without a matching tracked operand

An independent diagnostic compares two adjacent snapshots of one linked
player. It uses neither XP arithmetic nor a threshold on elapsed time. The
inclusive range runs from the **start** of the older snapshot's group
(`without_operand.from`) to the **end** of the newer one (`through`).
A corresponding operand anywhere in that range, even on a different
layer, suppresses the finding. Different players and different addresses
do not. A hard record gap and invalid observations still block comparisons.

| Direct field | Potential operands on that actor |
| --- | --- |
| Level / required XP | `041C` attribute 40 / 39 respectively, or `0434` |
| XP progress | `041D` resource 8 or `0434` |
| Kills / deaths | `041C` attribute 41 / 42 respectively |
| Assists / CS | `041D` resource 11 / 14 respectively |
| Three rank words together | `043A` or `043B`, with rank analysis active |

`progression_evidence.without_operand.compared` counts eligible pairs
without such an operand per field. `changed` counts the unequal subset.
The row gives the two direct values in order. K/D/A and CS must be finite,
nonnegative integral values in both snapshots. These flags are leads for
manual inspection. Other opcodes, reconstruction or unobserved changes
could explain them. No missing records or intervening gameplay events are
created and the accepted player-state reader remains authoritative.

### Synchronous XP operands

This filter requires all roster members to be linked with balanced 3v3 or
5v5 sides. For a single recorded time group, each player must have **exactly
one** supported positive `041D` resource-8 ADD of the same binary32 value.
A duplicate disqualifies that value. Different amounts are independent, so
other awards can coexist. SET, partial and unclosed groups cannot count.
Each entry lists the local player and source record pairs in wire order.
Its `previous` points to the previous closing record for this exact amount.
The `interval` is the difference in original recording seconds between the
two groups. Neither a mode-specific value nor a presumed period is imposed.

`synchronous_xp.covered_operands` counts the ADD rows in those groups.
`positive_operands` counts eligible positive ADD rows read before a stop,
including those outside closed groups. These are co-occurrences only.
A pattern cannot establish a passive award, a source or an omitted tick.
