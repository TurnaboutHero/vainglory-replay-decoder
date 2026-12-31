# Moving limits in resource lane 2 / 자원 2 상한 변화

[한국어](#한국어) · [English](#english) · [기존 계산 / Baseline](RESOURCE_TWO.md)

```sh
python -B -m vg.analysis.transition_probe sample.0.vgr
python -B -m vg.analysis.transition_probe sample.0.vgr --details
python -B -m unittest tests.test_resource_transition tests.test_transition_probe tests.test_transition_counterexamples
```

## 한국어

저장소에서 번호가 붙은 한 녹화의 첫 조각을 지정한다. 표준 출력의 JSON은
**옆 조각에서 다시 읽은 값**과 계산값을 비교한다. 이 연구 명령은 설치판이나
기존 감사의 출력을 변경하지 않는다. 상세 주소와 수치는 개인 환경에만 보관한다.

아래 숫자는 합성 예시다. 오프셋은 10바이트 기록 머리 다음부터 세며
수치는 빅엔디언이다. 형식의 숫자를 읽는 것과 화면에 표시된 의미를 구분한다.

| 오프셋 | HEX 바이트 | 해독값 | 의미 | 비고 |
|---|---|---|---|---|
| `03f3 +122` | `42 20 00 00` | f32 40 | 직접 관측값 | 단위와 HUD 대응은 ? |
| `03f3 +126, +130` | `42 c8 00 00 00 00 00 00` | f32 100, 0 | 기본값과 추가분 후보 | 합계 상한은 추정값이다 |
| `03f3 +294` | `3f 80 00 00` | f32 1 | 레벨 후보 | 1~12의 정수만 사용한다 |
| `0434/14 +4` | `00 00 00 01` | u32 1 | 한 단계 증가 후보 | 뒤 여섯 바이트가 0인 형태만 사용한다 |
| `041c/22 +8` | `c2 48 00 00 02 01 00` | f32 −50, 2, 1, 0 | 추가분 변화 후보 | 다른 층이나 연산은 보류한다 |
| `041d/14 +4` | `c1 a0 00 00 02 00` | f32 −20, 2, 0 | 순차 덧셈 후보 | 실제 소비와 발동 여부는 ? |

**검증됨**은 기록된 숫자와 순서, **조건부·추정**은 아래 계산과 관측 사이의
관계다. **? 미해독**은 실제 스킬 발동, 마나, 아이템 효과, 쿨다운 등의 의미다.
`null`은 예측 또는 비교를 보류한 값이다. 0으로 대체하지 않는다.

- [기존 검사](RESOURCE_TWO.md)와 같은 파일·명단·수명 경계를 요구한다.
  실패하면 전체를 `withheld`로 반환하고 종료 코드 2를 쓴다. `observed`와
  코드 0도 게임이 완결됐다는 뜻은 아니다.
- 같은 녹화의 같은 선수에 대해 인접한 두 직접 헤더만 짝짓는다. 앞 헤더와
  그 뒤의 입력들로 예측을 닫은 다음 뒤 헤더를 채점한다. 다음 헤더는
  이후 구간의 출발점이다. 수치를 연속 누적해 화면을 복원하는 기능은 아니다.
- `+134, +138`이 0이고 시작 값과 상한이 유효해야 한다. 기본값 증가량은
  이미 끝난 첫 단일 단계에서 학습한다. 첫 상승에는 현재값과 상한 예측을
  보류한다. 이후 기본값은 처음 관측한 기본값에 그때부터의 단계 수와
  증가량의 곱을 더한다. 불일치한 기본값은 그대로 실패로 남기고 이후
  레벨 예측을 막는다. 헤더가 지원되지 않거나 레벨·추가분·기본값이
  설명 없이 바뀌면 이력을 지운다. 다른 선수의 증가량을 가져오지 않는다.
- 모든 연산을 단정밀도로 반올림한다. 합계 상한이 C에서 D로 커지면 v에
  `(v/C) × (D−C)`를 더한다. 작아질 때는 새 범위로만 자른다. 매 입력
  뒤 [0, D]로 제한한다. 시작 시 `+42 > 0`이면 덧셈을 허용한다.
  `0430`은 덧셈을 닫고 `0432`는 그 시점의 상한으로 채우며 다시 연다.
  닫혀도 상한 변화는 처리한다. `041c`의 39번 입력으로 레벨을 추측하지 않는다.
- `groups.changed_input`이 전체 변화 구간이다. `changed.level`,
  `changed.bonus`, `changed.both`, `changed.other`는 그 하위 분류다.
  `static`, `moving`은 두 방식의 현재값 비트 일치 수다. `old_only`는
  양쪽 모두 예측한 구간에서만 센다. `static_on_withheld`는 별도 손실이다.
  `joint`는 직접 관측한 네 단어와 파생 상한이 모두 일치한 수다.
  빈 누적 키는 0건이다. `unscored`는 지원되지 않는 시작 상태, 비교 대상
  오류 또는 다음 헤더가 없는 꼬리다.
- `--details`의 `events`는 변화 구간의 관련 입력만 보여 준다. 지원되는
  구간에서 `before`, `after`는 각각 [현재값, 상한, 덧셈 허용] 후보이며
  해당 중간값을 직접 읽은 것은 아니다. 같은 시각도 `seq` 순서를 지킨다.
  `tick`은 한 조각 안에서 같은 기록 시각이 연속된 묶음의 전역 순번이고
  `tie`는 그 내부 순번이다. 투영 시각은 위치 안내용이다.
- 대조군은 증가 시 절대량 더하기, 값 유지, 전부 채우기, 감소도 비례 계산,
  곱셈 우선, 닫힌 상태에서 값 유지, 같은 묶음의 맨 앞·뒤로 이동, 연속
  추가분 합산·역순, 직전 증가량 사용, 두 단계 확인이다. 판정마다 유리한
  대조군을 선택하지 않는다. 같은 결과를 내는 두 경로는 구별할 수 없다.

## English

Run from the source checkout on one authorized numbered recording. The JSON
compares a forecast with the next direct observation. Existing commands, wheels
and product defaults are unchanged. Keep detailed output private.

The example bytes are synthetic. Offsets start after the ten-byte record header.
Numeric words are big-endian.

| Offset | Hex bytes | Decoded value | Meaning | Notes |
|---|---|---|---|---|
| `03f3 +122` | `42 20 00 00` | f32 40 | Direct value | HUD units ? |
| `03f3 +126, +130` | `42 c8 00 00 00 00 00 00` | f32 100, 0 | Base and bonus candidates | Their sum is a proposed limit |
| `03f3 +294` | `3f 80 00 00` | f32 1 | Level candidate | Only integer levels 1–12 |
| `0434/14 +4` | `00 00 00 01` | u32 1 | Single level step | Require six trailing zero bytes |
| `041c/22 +8` | `c2 48 00 00 02 01 00` | f32 −50, 2, 1, 0 | Candidate bonus change | Other layers and modes are withheld |
| `041d/14 +4` | `c1 a0 00 00 02 00` | f32 −20, 2, 0 | Candidate ordered addition | Actual cost and activation ? |

**Verified** refers to the recorded words and order. **Conditional** covers the
model below. **? Undecoded** includes skill activation, mana, item effects and
cooldowns. A `null` is an unavailable forecast or comparison, never a zero.

1. Reuse the baseline's recording, roster and lifetime checks. A structural
   rejection returns `withheld` and exit 2. Exit 0 signals observations only.
   Pair consecutive headers of one player in one recording. Close the forecast
   before scoring the next header. That direct observation then seeds a new
   interval. These are one-interval checks, with no guarantee of continuous state.
2. Require a valid seed, zero words at +134 and +138 and a supported level.
   The first completed one-level step supplies a local base increment. Hold
   the first level forecast. Anchor later base predictions to that first
   starting level and base. A contrary base fails its own test and vetoes
   further level projections. Unsupported seeds and unexplained component
   changes clear the history. Never borrow another player's step.
3. Round each operation to binary32. For a limit increase from C to D add
   `(v/C) × (D−C)` to v. Clip decreases to the new range. Bound each result
   to [0, D]. Start open if +42 is positive. `0430` closes additions and
   `0432` resets to the current limit and opens them. Limit changes still
   act while closed. Attribute 39 never substitutes for a level step.
4. The full denominator is `groups.changed_input`. Its subgroups are
   `changed.level`, `changed.bonus`, `changed.both` and `changed.other`.
   `static` and `moving` count bit-exact values including signed zero.
   `old_only` requires two forecasts. Report prior hits lost to abstention
   separately as `static_on_withheld`. `joint` requires all four stored
   words and the derived sum to match. Missing counter keys mean zero cases.
   `unscored` separates invalid seeds, invalid targets and missing successors.
5. With `--details`, changed intervals list the relevant inputs in `seq`
   order. On supported paths `before` and `after` are modeled triples of
   [value, limit, open]. A `tick` indexes a consecutive equal-time group
   within a section, numbered across the file. `tie` is the within-group
   ordinal. Projected times are locators only.
6. The controls test holding, absolute increments, refills, symmetric changes,
   multiplication first, holding while closed, moving limit changes to the
   start or end of a group, netting or reversing consecutive same-group
   bonuses in the filtered lane, using the last increment, and requiring
   two completed steps. Report all controls without selecting by target.
   Equal end values cannot resolve competing intermediate paths.
