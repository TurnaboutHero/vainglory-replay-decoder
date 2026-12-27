# Resource 2 and ordered selector observations / 자원 2와 선택 번호의 기록 순서

[한국어](#한국어) · [English](#english)

## 한국어

이 실험은 저장된 수치와 기록 순서를 대조한다. 같은 선수의 `041d` 음수 입력이
바로 다음 선택 번호와 연결되는지, 입력들을 순서대로 계산하면 다음 `03f3`에
어떤 값이 남는지 각각 묻는다. 두 검사는 독립적으로 실패할 수 있다.
화면의 마나, 스킬 사용 성공, 아이템 사용, 충전량, 쿨다운의 시작과 끝은 모두 **?** 다.

저장소 루트에서 일반 번호 조각의 첫 파일을 지정한다. 선택한 입력을 로컬에서
읽고 표준 출력으로 JSON을 쓴다. 설치판의 명령과 출력은 그대로다.

```sh
python -B -m vg.analysis.debit_probe sample.0.vgr
python -B -m vg.analysis.debit_probe sample.0.vgr --details
python -B -m unittest tests.test_resource_two tests.test_selector_debits
```

`--details`는 점검용 주소를 포함한다. 외부에 공유하지 않는다. 아래 표의
오프셋은 10바이트 기록 머리 다음, 즉 페이로드의 첫 바이트에서 시작한다.
여러 바이트로 된 수는 빅엔디언이다. `f32`는 IEEE 754 단정밀도다.
길이와 예시 바이트는 합성 입력이다.

| 오프셋 | HEX 바이트 | 해독값 | 의미 | 비고 |
|---|---|---|---|---|
| `041d/14 +0` | `00 00 00 07` | u32 7 | 해당 녹화의 소유자 후보 | 명단과 반복 헤더를 확인한다 |
| `041d/14 +4` | `c1 a0 00 00` | f32 −20 | 기록된 부호 있는 피연산자 | 실제 적용량은 ? |
| `041d/14 +8` | `02 00` | 번호 2, 모드 0 | 더하기 연산 후보 | 모드 1은 별도 비교 |
| `0415/14 +8` 또는 `0416/22 +16` | `02` | u8 2 | 선택 번호 | 화면 버튼과 발동 성공은 ? |
| `03f3/750 또는 746 +122` | `42 c8 00 00` | f32 100 | 다음 관측과 대조할 수치 | 화면 단위는 ? |
| `03f3 +126, +130` | `42 c8 00 00 00 00 00 00` | 100, 0 | 합계 상한 후보 | +134, +138이 모두 0일 때만 비교 |
| `03f3 +554, +558, +562` | `00 00 00 00 00 00 00 02 00 00 00 08` | 0, 2, 8 | 세 선택 번호 후보 | 순서가 바뀌면 과거 대응을 버린다 |
| `03f3 +566, +570, +574` | `00 00 00 01 00 00 00 01 00 00 00 02` | 1, 1, 2 | 같은 열의 등급 후보 | 다음 직접 관측으로 검산 |
| `043a/14 +4` | `00 00 00 02` | u32 2 | 선택 번호 2의 증가 후보 | 포인트 소모는 ? |
| `0428/14 +4, +8, +12` | `d6 0c 58 0b 40 60 00 00 01` | 키, 3.5, 1 | 보조 시간 채널 입력 | 실제 단위·대상은 ?, +13은 미해독 |

**검증됨**은 해당 형태에서 직접 읽힌 숫자 또는 순서다. **조건부·추정**은
자원 계산, 연결과 등급 전이다. **? 미해독**은 아직 증거가 없는 의미다.
`null`은 답을 낼 수 없는 상태다. 관측되지 않은 값을 0으로 채우지 않는다.

- 먼저 전체 입력의 명단, 모드, 조각, 공백, 헤더와 종료 표식을 검사한다.
  `withheld`와 종료 코드 2는 이 실험의 적용 범위를 벗어났다는 뜻이다.
  정상 관측 `observed`와 코드 0도 완결 경기나 승패를 증명하지 않는다.
- 각 음수 입력은 한 번만 센다. 같은 조각의 연속된 동일 기록 시각 안에서
  바로 뒤의 같은 소유자 선택 행, 또는 사이에 같은 소유자의 `03fb/22` 한 행만
  있는 경우가 연결이다. 뒤의 표식이나 다음 묶음으로 실패를 바꾸지 않는다.
  반대 방향, 양수, 다른 자원과 선택 행 전체의 분모도 확인한다.
- `before`는 해당 입력까지의 정보로 계산한다. 앞서 끝난 서로 다른 시각 묶음
  두 개 이상에서 같은 선택 번호와 양의 등급에 대해 이 크기만 나왔고
  후보가 하나여야 한다. `043a`는 앞서 읽힌 유효한 증가만 반영한다.
  `041a`, `041b`, `043b`, 알 수 없는 증가 및 범위 초과는 다음 헤더까지
  등급 판정을 보류한다. `observed`, `rank`, `timer`는 나중에 채점한 필드다.
  같은 묶음에서 번호가 반복되거나 등급이 바뀌어도 등급을 합친 대조군의
  같은 번호·크기는 한 표다. 두 번 나타난 후보 외에 아직 한 번도 보지 못한
  대안이 있을 수 있다.
- `checks`는 같은 소유자의 인접한 두 헤더가 단위다. 시작 시 +42가 양수일 때
  더하기를 허용하고, `0430`에서 닫고 `0432`에서 상한으로 채운 뒤 연다.
  매 입력마다 단정밀도 반올림 후 0과 상한 사이로 제한한다. 다음 +122와
  비트 단위로 대조하며 다음 상한을 미리 쓰지 않는다. `steady`와 `gate`가
  주 비교다. `0434`, 번호 2의 `041c` 또는 대입 입력은 별도로 채점한다.
  지원하지 않는 시작 상태와 마지막 헤더는 별도로 집계한다.
- `at.seq`와 `at.tick`, `at.tie`는 모두 0부터 시작한다. `tick`은 이 파일에서
  구분한 기록 시각 묶음이다. `record_time`과 `projected_time`을 보존한다.
  투영 시각의 역행을 화면 숫자에 맞춰 보정하지 않는다. 영상 프레임과 서버 틱은 ? 다.

### 기존 녹화의 주 검증 결과

사전 분리한 기존 녹화 5개 중 4개를 채택했다. 1개는 필수 종료 표식이 없어
전체를 보류했다. 아래 분모는 채택한 녹화 안에서 같은 소유자의 인접 헤더를
반복 비교한 구간 수다. 새로 수집한 독립 경기는 없다.

| 구간 | 다음 +122와 비트 일치 | 불일치 |
|---|---:|---:|
| 일반 및 열림·닫힘 (`steady` 3,347 + `gate` 320) | 3,667 / 3,667 | 0 |
| 변경 신호 (`changed_input`) | 6 / 367 | 361 |
| 채점 합계 | 3,673 / 4,034 | 361 |

인접한 4,706쌍 중 시작 조건을 지원하지 않는 672쌍은 보류했다.
다음 헤더가 없는 마지막 36개는 쌍에 포함하지 않았다.
일반 및 열림·닫힘 중 음수가 있는 2,174구간에서 음수 입력을 빼면
일치는 180개로 줄었다. 변경 신호와 음수가 함께 있는 235구간은 전부 틀렸다.

별도로 음수 입력 5,040건 중 4,957건에 이웃 선택 행이 있었고 83건에는 없었다.
등급을 고려한 선택 번호 예측은 같은 5,040건 중 3,130건 일치, 51건 불일치,
1,859건 보류였다. 이 수치는 저장된 값과 번호의 대조 결과다.
마나, 스킬 발동, 아이템 사용 및 쿨다운은 미확정이다.

## English

This source-only probe asks whether two independent observations agree with a
fixed model. The first is the next same-owner selector word after a negative
resource-2 input. The second is the next stored player-header value. A failed
link may still belong in the numeric calculation. Run the commands above at a
source checkout. This module adds no installed command or default output.
Keep `--details` private.

Offsets start after the ten-byte record header. Fields are big-endian and `f32`
is IEEE 754 binary32. These examples are synthetic.

| Offset | Hex bytes | Decoded value | Meaning | Notes |
|---|---|---|---|---|
| `041d/14 +0` | `00 00 00 07` | u32 7 | Recording-local owner candidate | Check roster and repeated headers |
| `041d/14 +4` | `c1 a0 00 00` | f32 −20 | Signed operand | Applied amount ? |
| `041d/14 +8` | `02 00` | Index 2, mode 0 | ADD candidate | Mode 1 is a separate challenge |
| `0415/14 +8` or `0416/22 +16` | `02` | u8 2 | Selector | Button and success ? |
| `03f3/750 or 746 +122` | `42 c8 00 00` | f32 100 | Next-header target | HUD units ? |
| `03f3 +126, +130` | `42 c8 00 00 00 00 00 00` | 100, 0 | Sum as cap candidate | Require zeros at +134 and +138 |
| `03f3 +554, +558, +562` | `00 00 00 00 00 00 00 02 00 00 00 08` | 0, 2, 8 | Three selector candidates | A changed tuple clears history |
| `03f3 +566, +570, +574` | `00 00 00 01 00 00 00 01 00 00 00 02` | 1, 1, 2 | Paired rank candidates | Check against another header |
| `043a/14 +4` | `00 00 00 02` | u32 2 | Candidate grant to selector 2 | Point consumption ? |
| `0428/14 +4, +8, +12` | `d6 0c 58 0b 40 60 00 00 01` | Key, 3.5, 1 | Auxiliary timer-channel input | Units and owner action ?, +13 opaque |

**Verified** covers the recorded numbers and order on supported forms.
**Conditional / inferred** covers the paths, associations and rank transitions.
**? Undecoded** marks a missing interpretation. `null` means the observation
cannot be assigned. Missing observations never count as zero.

1. Whole-input preflight checks numbered sections, gaps, roster, mode, repeated
   headers and terminal structure. `withheld` exits 2. `observed` exits 0.
   Neither establishes match completion, outcome, patch or screen alignment.
2. Count each eligible debit once. Accept only an immediately following play
   form for the owner, optionally separated by one same-owner `03fb/22` in
   the same contiguous timestamp group and section. Check reverse adjacency,
   positive and alternate-resource controls, and coverage of all player plays.
   Later markers never repair a missed edge.
3. The `before` decision uses the current debit and earlier records only. Require
   a unique active selector whose current rank has at least two completed
   groups with only that magnitude. Apply valid `043a` grants in order. Overrides
   (`041a`, `041b`, `043b`), unknown grants and overflow suspend rank use until
   the next snapshot. A rank change in one tie still gives the pooled control
   one vote per selector and amount. Unseen alternatives can still win.
   `observed`, `rank` and `timer` are retrospective scoring fields.
4. Each `checks` unit is a pair of adjacent same-owner headers. Positive +42
   initially enables ADD. `0430` closes the gate. `0432` fills to cap and
   reopens it. Round every addition to binary32, clamp to [0, cap] and compare
   bits with the next +122. Never use the later cap as an input. Score
   `steady` and `gate` separately from `0434`, index-2 `041c` and SET challenges.
   Unsupported seeds and final unpaired headers remain visible.
5. `at.seq`, `at.tick` and `at.tie` are zero-based. A tick here is a recorded
   time group. Preserve raw and projected time, including reversals. The
   engine tick, rendering frame and application time remain unknown.

For a direct challenge to the interpretation, observe a continuous 1× sequence
with a unique player panel, readable current and maximum resource, rank glyphs,
button and item states, stationary controls and independent landmarks. Record
the game and playback clocks separately. Keep conflicting or ambiguous views.
A numeric match alone cannot establish mana, a cast, item use, cooldown, hit,
damage, healing or attribution.

### Primary check on previously studied recordings

Four of five preselected recordings passed the structural checks. One lacked a
required terminal marker and was withheld. The denominators count repeated
pairs of consecutive headers for the same owner in these four recordings.
There were no new independent matches.

| Windows | Bit matches at the next +122 | Mismatches |
|---|---:|---:|
| Ordinary and gated (3,347 `steady` + 320 `gate`) | 3,667 / 3,667 | 0 |
| Change signals (`changed_input`) | 6 / 367 | 361 |
| All scored pairs | 3,673 / 4,034 | 361 |

Of 4,706 adjacent pairs, 672 had unsupported seeds and were withheld. Another
36 final headers had no successor and form no pair. Removing negative inputs
left 180 matches among the same 2,174 ordinary or gated windows containing a
negative input. All 235 changed windows containing a negative input failed.

Of 5,040 negative inputs, 4,957 had an adjacent selector and 83 did not.
Rank-aware predictions on these same inputs produced 3,130 matches, 51 misses
and 1,859 abstentions. The audit compares stored values and selector words.
Mana, skill activation, item use and cooldown remain unverified.

## Related work / 관련 문서

- [Record cursor / 기록 커서](RECORD_PLAYBACK.md)
- [Rank observations / 등급 관측](PROGRESSION_EVIDENCE.md)
- [Timer operands / 시간 피연산자](COOLDOWN_EVENT_FIELDS_2026-10-14.md)
- [Other resource paths / 별도 자원 경로](POOL_PATHS.md)
