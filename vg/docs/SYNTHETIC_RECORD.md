# A synthetic CS update · 합성 CS 갱신 해설

[English quickstart](../../README.md) · [한국어 시작 안내](../../README.ko.md)

This is a single **constructed record** for a checkout-based test. It has no roster or game identity.
The scoreboard preview uses the separate [built-in example](../scoreboard/assets/example.json).
The table describes the supported reader on the linked layout. No new game or screen was used as ground truth.

아래는 별도로 만든 **합성 레코드 하나**입니다. 선수 명단이나 실제 경기 정보는 없습니다.
점수판 그림은 별도의 [내장 예시](../scoreboard/assets/example.json)에서 가져옵니다.
이 표는 현재 코드가 지원하는 형식과 계산 범위를 정리합니다. 새 실경기나 화면으로 검증한 결과는 없습니다.

**Verified / 검증됨** means the stated byte interpretation is checked for this layout.
**Conditional · estimated / 조건부·추정** requires the stated context.
**? Undecoded / ? 미해독** leaves a field's role open even when the bytes can be read.
**— / 결측·보류** applies when a value is missing or cannot be used safely.

검증 범위는 여기서 검사한 형식입니다. 조건부 값은 기준 상태와 같은 근거가 있어야 계산합니다.
숫자가 읽혀도 기능이 불분명한 필드는 `?`로 표시합니다. 자료가 빠졌거나 판정을 보류한 값은 `—`로 구분합니다.

## Field evidence · 필드별 근거

Decimal offsets start at byte 0. The payload starts at byte 10. Multibyte values use big-endian order.
오프셋은 0부터 세는 십진수입니다. 데이터 부분은 10번 바이트부터 시작하며 다중 바이트 값은 빅엔디언입니다.

| Offset | Hex bytes | Decoded value | Meaning | Notes |
| --- | --- | --- | --- | --- |
| 0–3 | `3F C0 00 00` | f32 = 1.5 s | Record time | [Frame reader](../core/vgr_records.py). A game-time estimate needs a clock anchor. |
| 4–7 | `00 00 00 10` | u32 = 16 | Body bytes | 2 opcode + 14 payload. Next record begins at 8 + 16 = 24. |
| 8–9 | `04 1D` | u16 = `0x041D` | Resource update | [Field reader](../analysis/native_event_fields.py) checks opcode and body length. |
| 10–13 | `00 00 00 07` | u32 = 7 | Entity reference | Only a matching entity in this scope can be updated. |
| 14–17 | `3F 80 00 00` | f32 = 1.0 | Operand | This field alone does not specify an operation or a resulting total. |
| 18 | `0E` | u8 = 14 | Scoreboard CS | The field reader returns the index. The [state reader](../core/native_stats.py) maps it to `minion_kills`. The lane or jungle source is unresolved. |
| 19 | `00` | u8 = 0 | ADD | Starting at 100, ADD yields 101. Changing byte 19 to `01` selects SET and yields 1. |
| 20–21 | `00 00` | u8 × 2 = (0, 0) | ? Flag effects | Read separately as `native_flags`. To test a role, isolate a flag change and compare independent recipient state. |
| 22–23 | `A5 5A` | opaque pair | ? Suffix | Chosen test marker. Compare matched records across builds before proposing padding or metadata. |

| 오프셋 | HEX 바이트 | 해독값 | 의미 | 비고 |
| --- | --- | --- | --- | --- |
| 0–3 | `3F C0 00 00` | f32 = 1.5초 | 기록 시각 | [프레임 판독기](../core/vgr_records.py)로 확인합니다. 경기 시각에는 별도 기준점이 필요합니다. |
| 4–7 | `00 00 00 10` | u32 = 16 | 본문 길이 | 명령 2바이트와 데이터 14바이트입니다. 다음 레코드는 8 + 16 = 24부터 시작합니다. |
| 8–9 | `04 1D` | u16 = `0x041D` | 자원 갱신 | [필드 판독기](../analysis/native_event_fields.py)가 코드와 본문 길이를 함께 검사합니다. |
| 10–13 | `00 00 00 07` | u32 = 7 | 개체 참조 | 같은 범위에서 일치하는 개체만 갱신합니다. |
| 14–17 | `3F 80 00 00` | f32 = 1.0 | 연산에 쓸 값 | 이 값만으로 연산 방식이나 결과를 결정할 수 없습니다. |
| 18 | `0E` | u8 = 14 | 점수판 CS | 필드 판독기는 번호를 읽고 [상태 판독기](../core/native_stats.py)가 `minion_kills`에 연결합니다. 라인과 정글은 구분하지 않습니다. |
| 19 | `00` | u8 = 0 | ADD | 기준 100에서 101이 됩니다. 19번 바이트를 `01`로 바꾼 대조에서는 SET이 적용돼 1이 됩니다. |
| 20–21 | `00 00` | u8 × 2 = (0, 0) | ? 플래그 효과 | `native_flags`로 두 값을 읽습니다. 한 플래그만 다른 경우의 수신 상태를 따로 확인해야 합니다. |
| 22–23 | `A5 5A` | 원문 두 바이트 | ? 끝부분 | 구별용 합성 표식입니다. 채움값인지 부가 정보인지 다른 버전과 대응 사례에서 확인해야 합니다. |

## Reproduce in the checkout · 저장소에서 재현하기

Run this Python block from the project root with Python 3.12 or 3.13. It uses test helpers and
a research module that are available in the checkout. The installed wheel omits them.
프로젝트 루트에서 Python 3.12 또는 3.13으로 실행하세요. 설치 휠에서 제외된 저장소의 합성 입력 생성 함수와 연구 모듈을 씁니다.

```python
from tests.test_native_stats import anchor, resource, snapshot
from vg.analysis.native_event_fields import decode_fields
from vg.core.native_query import RecordTime
from vg.core.native_stats import read_native_stats
from vg.core.vgr_records import iter_records

raw = bytes.fromhex(
    "3F C0 00 00 00 00 00 10 04 1D 00 00 00 07 "
    "3F 80 00 00 0E 00 00 00 A5 5A"
)
assert raw == resource(1.5, 1, index=14, entity=7)[:-2] + bytes.fromhex("A5 5A")
row, following = iter_records(raw + raw)
assert (row.offset, row.timestamp, row.content_length, row.opcode) == (0, 1.5, 16, 0x041D)
assert len(row.payload) == 14 and following.offset == len(raw) == 24
fields = decode_fields(row)
assert fields["ref0"] == 7 and fields["value"] == 1.0
assert fields["native_index"] == 14 and fields["native_stat"] is None
assert fields["native_operation"] == "add" and fields["native_flags"] == [0, 0]
assert row.payload[12:].hex() == "a55a"

start = anchor(0, 0)
base = start + snapshot(0, values=(6, 2, 3, 100), entity=7)

def cs(update, cutoff=None):
    result = read_native_stats([(0, base + update)], [7], cutoff)
    assert result.valid, result.reason
    return result.players[0].minion_kills

assert cs(raw, RecordTime(1.0)) == 100
assert cs(raw, RecordTime(1.5)) == 101
assert cs(raw[:19] + b"\x01" + raw[20:]) == 1
assert cs(raw[:13] + b"\x08" + raw[14:]) == 100
assert cs(raw[:-2] + b"\0\0") == 101
missing = read_native_stats([(0, start + raw)], [7])
assert not missing.valid and missing.status == "missing_baseline" and not missing.players
print("CS 100 -> 101 | SET 1 | missing_baseline")
```

The last two bytes vary without changing **this reader's** CS output. Their purpose remains unknown.
A counter change cannot identify an attacker, a target, a cause or a server-confirmed outcome.
끝 두 바이트를 바꿔도 **이 판독기**의 CS 결과는 같습니다. 원래 기능은 미해독 상태입니다.
카운터 변화만으로 공격자, 대상, 원인 또는 서버 판정을 확정할 수 없습니다.

## Existing research · 기존 연구

[Record framing / 기록 구조](RECORD_FRAMING_2026-09-06.md) ·
[Counter evidence / 수치 근거](NATIVE_COUNTER_FIELDS_2026-10-04.md) ·
[Resource controls / 대조 실험](OPCODE_CONTROLS_2026-10-04.md#041d-resources-and-natural-unit-kills) ·
[Opcode coverage and limits / 형식별 한계](EVENT_SEMANTICS_2026-10-04.md)
