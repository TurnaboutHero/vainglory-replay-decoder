# 0478/14 · ordered boundary diagnostic / 기록 경계 진단

Run from an offline source checkout with a complete numbered recording.

```sh
python -m vg.decoder_v2.phase_boundary example.0.vgr
python -m vg.decoder_v2.phase_boundary example.0.vgr --details
```

This optional audit emits counts by default. Private details use zero-based
record ordinals and raw lag seconds. Use those ordinals with `inspect_records`.
Exit 2 means the input is withheld. There is no change to the ledger layout,
scoreboard, installed commands or the interpretation of any game event.

| Payload bytes | Structural test | 의미와 한계 |
| --- | --- | --- |
| +0..3 | u32 BE against the earlier 03f2 +8 | 같은 번호의 등록 구간만 연결한다. 소유자 ? |
| +4..7 | f32 BE, 10 or 20 when +8 is 2 | 간격 후보. 모드별 상수와 구별될 때까지 단위의 의미 ? |
| +8 | 0, 1, 3 with a zero word, or 2 as above | 형식 구분용 바이트. 실제 상태 이름 ? |
| +9..13 | require five zeros | 다른 값은 보류한다. 용도 ? |

A span starts at 03f2/126 with definition 349–354. Continuation needs a matching
03f2/122 at the next section opening with [0,8), [112,116) and [121,122)
unchanged. Removal, missing refresh and competing declarations cut the span.
A new long declaration after removal starts from scratch.

- `first_positive` tests the first 0478 in a binding only when its tag is 2.
  `immediate_c00` requires the very next raw ordinal to be 042c/6 for that
  reference ending in 00 00 in the **same section timestamp group**.
- Only `repeat_positive` is the primary delayed test. A strictly earlier 042c
  for this reference predicts 042c ending 00 03. Otherwise predict a zero-word
  0478 with tag 0 or 3. Score the **first** later 0478 or 042c with byte +4
  equal to zero for this reference. Test the shape after selection. Never
  move to a better row. `joint_hits` requires both shape and raw lag within
  0.5 seconds of the input word. No endpoint by that deadline counts as a miss.
- `complete` requires the full window through lag + 0.5 seconds, strictly
  before any cut or the 0452 guard, even if a candidate is already visible.
  First and zero arms expose the same delayed metric as controls only.
  Zero controls use 10 or 20 seconds by roster layout. A trial without the
  required binding or supported shape contributes only to status counts.
- `raw_next` retains the earliest same-key 0478 or 042c without the byte gate.
  `any_reference` removes the key filter. Neither can replace the primary result.

한국어 사용 안내

- 첫 행과 반복 행, 양수와 0을 분리한다. 반복 양수만 지연 비교의 주 대상이다.
  앞서 같은 등록 구간에 042c가 있었는지 확인하고, 다음 0478 또는 +4가
  0인 042c 중 파일 순서상 첫 행만 채점한다. 시각이 같아도 순서가 다르다.
- 기록 시각만 쓴다. 처음 나온 양수 행의 바로 다음 행 검사와 이후의 간격
  검사는 별개다. 종료나 제거로 관측이 끊기면 성공과 실패 양쪽에서 보류한다.
  관측 범위가 충분한데 응답이 없으면 실패다.
- 실제 화면, 지도 표시, 효과 발생, 재등장, 소유자, 쿨다운 의미는 모두
  미확인이다. `game_meaning`은 항상 `null`이다. 상세 순번은 로컬 검증용이다.
