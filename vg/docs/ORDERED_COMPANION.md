# 043E → 0440 ordered diagnostic / 직후 기록 확인

Opt-in, read-only and offline. From a checkout with `vg.core.native_query`,
`vg.core.recorded_mode` and `vg.core.vgr_records` available, run

```sh
python -m vg.analysis.ordered_companion example.0.vgr
python -m vg.analysis.ordered_companion example.0.vgr --details
```

Use one complete, contiguous family of ordinary numbered segments. The second
command includes only local zero-based record ordinals and audit flags. The
script returns 2 for withheld streams. An empty arm has no evidence to score.
Do not interpret the result as a game action or a verified scoreboard.

| Input or output | Structural measurement | Limitation |
| --- | --- | --- |
| 043E/22 +0:4 | First reference after an observed registration in this section | A second reference may equal the first |
| 043E/22 +14:16 | Big-endian decimal selectors 206 and 806 | Other selectors are outside this comparison |
| 0440/14 +0:4 | Compare all four bytes with the first reference | Leading zero bytes can conceal a narrower field |
| 0440/14 +4:6 | Expect 00 08 or 00 0D respectively | No assignment of a game event |
| 0440/14 +6:14 | Require four FF bytes followed by four zero bytes | Field boundaries and semantics remain unknown |

Offsets are payload-relative, half-open. The baseline always predicts the exact
companion. The alternate suppresses it after an earlier input of the same
selector and same reference within the same binding, section and raw timestamp
group. Predictions use only prefix observations. Test the immediate next physical
ordinal only. Another 0440 in that position fails both predictions if its shape
differs. A different opcode or group means only that there was no immediate
same-group 0440. A 0452 cut is withheld. A second exact companion in one group
is a known counterexample. Do not drop real rows, deduplicate them or infer
unrecorded events. The binary16 interval comparison never alters this rule.

처음과 반복을 분리해 기록한다. 같은 번호라도 제거 뒤 다시 등록되면 처음부터
다시 센다. 이전 등록이 없거나 충돌하면 보류한다. 입력 뒤 다른 행을 건너뛰어
일치를 찾지 않는다. 0440의 전체 발생 건수, 두 태그의 존재, 실제로 연결된 건수,
043E에서 예측한 건수는 분모가 서로 다르다. 같은 기록 시각에 두 번 이상 정확한
후속 행이 나올 수 있다. 화면 시각, 효과, 주체와 소유자, 사용이나 재사용 시간은
이 도구로 검증할 수 없다.
