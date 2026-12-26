# Offline VGR record inspector

Inspect one lawfully held, readable recording. Python 3.12 or newer and the
standard library are sufficient. Use an existing private output directory.
The inspector reads the source files without starting a game or a server.

## 선택 기능

[기록 순서로 상태 검산하기](RECORD_PLAYBACK.md)에서 행 직전·직후, 동일 시각의 내부 순서와
개체 등록별 참조를 오프라인으로 확인할 수 있습니다. 별도 `record_playback` 명령을 사용합니다.

기본 명령은 기존 v1 JSON 형식을 유지합니다. [관측 근거 보기](RECORD_FIELD_EVIDENCE.md)를
사용하려면 `--field-evidence`를 추가하세요. **포탑 · 레벨**에서 기록 전후를 비교하고
**벡터**에서 이전 조각과 다음 조각의 실제 관측으로 이동할 수 있습니다.
**레벨 · XP**의 구간 대조는 이전 계산이 처음 어긋난 기록을 찾는 데 씁니다.
여러 구간이 한 파일 안에 기록된 경우만 `--packed`를 함께 사용하세요.
후보 수치 하나가 있는 기록도 필드 수에 포함합니다. 승패와 경기 종료는 미확인입니다.

[스킬 단계와 XP 대조](PROGRESSION_EVIDENCE.md)는 `--progression-evidence`로
열 수 있습니다. **스킬 · XP 검증**에서 마지막 관측, 두 계산 규칙, 대응 연산이
확인되지 않은 변화, 전원에게 같은 입력이 기록된 시점을 살펴보세요.
이 옵션은 v2의 관측 기능을 포함하고 v3 데이터 형식을 사용합니다.

[전투 상태와 참조 대조](COMBAT_EVIDENCE.md)는 `--combat-evidence`로 엽니다.
**전투 검증**에서 체력과 보호 수치 후보, 능력 입력, 투사체 참조와 사망 기록의
출처를 비교하세요. 시전 성공, 적중과 킬 귀속은 미확정입니다. 이 옵션은 v3를
포함하고 v4 형식을 사용합니다.

[상태 키와 지연 출처 대조](STATUS_EVIDENCE.md)는 `--status-evidence`로 엽니다.
**상태·출처**에서 기준 키, 뒤이은 신호, 다음 헤더와 지연 사망 참조를 따라가세요.
v4를 포함하는 v5 형식입니다. 상태의 실제 제거와 효과 지속 시간은 미확정입니다.

`--transition-evidence`는 v5를 포함하는 v6 형식입니다.
[키 교체와 시간값 대조](STATUS_TRANSITIONS.md)에서 기존·추가 기준과 반례를 함께 볼 수 있습니다.

`--score-evidence`는 v6를 포함하는 v7 형식입니다.
[점수 대조](SCORE_EVIDENCE.md)에서 앞선 입력, K·A 수신자, 직후 자원 기록과
불일치가 발생한 구간을 오갈 수 있습니다. 실제 피해량과 킬 귀속은 미확인입니다.

`--event-evidence`는 v7을 포함하는 v8 형식입니다.
[이벤트 근거](EVENT_EVIDENCE.md)에서 동시각 입력과 K·A 칸, 같은 진영 참조, 두 명단 사이의
자원 계산과 벡터 대조를 살펴보세요. 일치와 반례, 보류 근거로 각각 이동할 수 있습니다.

`--encounter-evidence`는 v8을 포함하는 v9 형식입니다.
[전투 구간](ENCOUNTER_EVIDENCE.md)에서 같은 시각의 입력 순서, 카운터 전후 상태,
보유·스킬 관측과 비영웅 발신 참조의 첫 후속 기록을 살펴보세요.

`--scale-evidence`는 v9를 포함하는 v10 형식입니다.
[첫 후속 입력의 크기 비교](SCALE_EVIDENCE.md)에서 앞선 상태 표지에 따라 두 예측이
달라지는 구간, 새로 어긋난 입력과 수신자 불일치를 확인하세요.

입력과 자원 변화의 차이를 살펴보려면 `--boundary-evidence`로 v10을 포함하는 v11을 엽니다.
[변화 근거](BOUNDARY_EVIDENCE.md)에서 발신 전 기준값과 첫 입력, 중간 시점의 표지,
자원 계산을 개별적으로 비교하고 각 방식이 악화된 사례로 이동할 수 있습니다.

[중간 HUD 시각 대조](HUD_CLOCK.md)는 `--hud-second`로 한 초 구간의 모든 상태 갱신을
확인합니다. 화면에서 직접 읽은 칸이 같은 기록에서 동시에 성립하는지 따로 검사합니다.
기존 출력 형식과 독립된 선택형 JSON 진단입니다.

[경과 시간 대조](ELAPSED_WITNESS.md)는 별도 명령으로 반복 타이머와 입력 행의 시각을
비교합니다. 후보 시각이 여럿이면 선택을 보류하고 원래 기록 순서를 지킵니다.

[발신자별 입력 합계 대조](IMPACT_TOTALS.md)는 녹화에 저장된 종료 통계와 앞선
입력 합계를 비교합니다. 한 행을 지정하면 같은 입력의 반복과 다음 자원 관측을
추적할 수 있습니다. 실제 적용 피해와 처치 귀속은 미확정으로 둡니다.

## 빠른 시작

```sh
python -X utf8 -B -m vg.decoder_v2.inspect_records "replays/match.0.vgr" --format html -o "reports/inspect.html"
python -X utf8 -B -m vg.decoder_v2.inspect_records "replays/match.0.vgr" --record 0
python -X utf8 -B -m vg.decoder_v2.inspect_records "replays/match.0.vgr" --section 0 --offset 0
python -X utf8 -B -m vg.decoder_v2.inspect_records "replays/match.0.vgr" --tick 0 --snapshot
```

1. 생성한 HTML을 최신 브라우저에서 엽니다. 인터넷은 필요하지 않습니다.
   압축을 해제하는 `DecompressionStream` 지원이 필요합니다.
2. 기록 번호와 틱은 0부터 시작합니다. 기본 화면은 처음으로 선수 상태를
   표시할 수 있는 기록에서 시작합니다. 그런 기록이 없으면 0번에서 시작합니다.
   주소 끝에 `#record=0`을 붙여 특정 기록에서 열 수도 있습니다.
   이미 열린 파일에서 주소의 기록 번호를 바꾸면 필터가 해제되고 그 행으로 이동합니다.
   범위를 벗어난 번호는 거부하고 현재 행을 유지합니다.
3. 코드와 페이로드 길이, 참고 분류, 지표와 별칭으로 좁혀 봅니다.
   좌우 방향키는 필터 안에서 한 건씩 이동합니다. 전체 막대와 번호 이동은
   필터를 지웁니다. 조각 번호와 오프셋은 `0/120`처럼 입력합니다.
4. **필드**의 반열린 구간은 페이로드 시작부터 센 바이트입니다.
   **선수 상태**에서 기록 전후를 비교하고 근거 번호를 눌러 이동합니다.
   **레벨 · XP**에서 계산에 쓰지 않은 후속 관측으로 이동합니다.
5. 미판독 기록과 공백은 그대로 표시합니다. 바이트 검산에서 잘린 부분을
   확인하세요. 실제 기록을 담은 결과는 개인용으로만 보관하세요.

## Query and export

With no selector the CLI prints the schema, coverage, variants, section ranges,
clock audit and model counts. Selectors intersect. Global numbers always refer
to the original sequence. A filtered view still uses the full state context.

```sh
python -m vg.decoder_v2.inspect_records game.0.vgr --record-time 60
python -m vg.decoder_v2.inspect_records game.0.vgr --projected-time 600
python -m vg.decoder_v2.inspect_records game.0.vgr --opcode 0x041d --index 8 --ref P1
python -m vg.decoder_v2.inspect_records game.0.vgr --opcode 0x043f --payload-length 34
python -m vg.decoder_v2.inspect_records game.0.vgr --state-field kills --group unchanged
python -m vg.decoder_v2.inspect_records game.0.vgr --state-field items --group review
python -m vg.decoder_v2.inspect_records game.0.vgr --group opaque --from-record 0 --limit 20
python -m vg.decoder_v2.inspect_records game.0.vgr --format jsonl -o reports/all.jsonl.gz
```

- A single record, offset or time includes before and after state. Use
  `--snapshot` to include both for each selected record in a page or stream.
  JSON pages default to 100 rows and allow up to 1,000. Pass `next_record`
  back as `--from-record`. The optional `--stop-before` is exclusive.
- `--family` matches the exact reference family shown by the summary.
  Reference class and family hints are separate from the inspector's typed
  `kind`. Repeat `--opcode` to select several codes. `--index` applies to
  attribute, resource and state-bit layouts. Qualify the opcode to distinguish
  their namespaces. Use `--group review` for skipped relative operations and
  checkpoint disagreements. With `--state-field` this filters the review notes.
- `--format jsonl` requires a new output file and streams a summary, then
  records in wire order. A complete export appends unframed suffix entries
  keyed by section and offset. Filtered streams include whole-input coverage
  in the summary and omit unselected suffixes. Use a `.gz` suffix to compress.
- The HTML contains all record locations and loads the field values in
  1,024-record pages with a two-page cache. Its save buttons export one row
  or the current result page. Section numbers in browser exports are decimal
  strings to preserve unsigned 64-bit indices.
- The Python reader keeps a single recording in memory. Peak memory also
  includes the native reader's audited records during construction. JSONL
  streams output without creating an all-rows object. Process large families
  individually. Files are staged in the destination directory and published
  using a no-clobber hard link. Use a local filesystem that supports hard links.

## Privacy

The default report uses local aliases `P` for corroborated players, `A` for
numeric actor references, `I` for item instances and `K` for lookup keys.
A number match alone cannot establish account identity, lifetime or team.
Even reduced match details can identify a recording. Keep reports private.

Only use `--raw` with a **private local file**. This includes the numbered
series digest and original bytes, potentially including identifying data.
Never publish, commit or redistribute such output. No raw file is needed
to use the default offline viewer. To reproduce one section locally, append
the `wire_hex` bytes in ascending `index`, then its `tail_hex`, if present.
Never concatenate different families or discard unknown records.

## Data contract

`decoder_v2.record_inspection.v1` is additive. It leaves existing timeline,
history and database schemas unchanged. Python callers can use
`Inspection(path)` in `vg.decoder_v2.record_inspection`, then
`book.locate(section, offset)`, `book.tick_bounds(tick)`,
`row(seq, snapshot=True)` and `state.fields.seek(seq, before=True)`.
Use `book.scope` as the local immutable numbered-series key. The exported
alias `R1` is local to one file and cannot join separate inputs.

| Layer | Available evidence | Limits |
| --- | --- | --- |
| Order | Global `seq`, numeric section, zero-based local index and byte offset, original timestamp bits, opcode, payload and total byte count | No invented frame rate, packets, rendering or server clock |
| Time | Adjacent equal record times within one section share a tick. `tie` starts at zero. A supported projection adds elapsed record seconds to the section's game anchor | As-of requests require one reachable prefix. The recording end and a queued end request cannot certify duration or winner |
| Layout | The big-endian 8-byte header is followed by a 2-byte opcode. Content length is payload length plus 2. Field positions are half-open payload intervals | Unparsed intervals are the complement of this projection. Other readers may consume more. Typing a numeric field gives no success or causation claim |
| State | One sparse checkpoint column per supported player and field. Use predecessor lookup or linear `steps()`. `source` identifies the write and `visible` its first admissible player association | Unsuitable identity or a late unsupported operation can suppress a field. Missing differs from measured zero or an empty inventory |
| Diagnostics | The XP model and numeric references have their own checks and denominators | No matching build or visual confirmation is implied |

**Coverage invariant.** Input bytes equal unframed bytes plus ten bytes per
framed record plus typed payload bytes plus unparsed payload bytes. A record
with zero payload still has an opcode. A non-finite field is null. A non-finite
timestamp or invalid length stops that section at the first bad offset. No
bytewise resynchronization is attempted. Subsequent sections remain inspectable.
Empty sections and numeric gaps are reported. Ambiguous sibling indices fail.
Mixed or invalid clocks disable derived state. Record-order-only clocks can
support ordered state with no game-time projection. A fully framed prefix by
itself cannot prove the recording is complete.

**Freshness.** Each write is `[player, field, source, value, operation, relation]`.
A fresh unchanged assignment touches only the written field. Relative updates
with no resulting change and operations that leave the visible inventory equal
remain accessible as wire records. They preserve the previous source and count
as `nonrefreshing_operation` in the field audit. A record-time gap
greater than five seconds invalidates carry. Relative operations alone cannot
restore a missing baseline. A repeated snapshot can corroborate an equal native
counter or gold field. Inventory requires an exact ordered comparison of all
native entries, including hidden ones, instance and quantity. Mismatches never
overwrite native state. Per-record `notes` distinguish a reorder from a change
in the entries themselves. After a gap the first supported observation is a baseline.
Gold is a recorded resource, and HUD-eligible item possession does not prove
purchase, sale, use or on-screen order.

## Default projections and research boundaries

- [XP evidence](re_dictionary/progression_rewards/XP_BASELINE_DELTA.md) and
  [level actions](re_dictionary/progression_rewards/XP_HERO_LEVELS.md) define
  a limited model. Start at a supported first `03f3` (746 or 750 bytes,
  gate zero, loop one). Compare later 746-byte snapshots as float32 values
  **before** any mutation. Never reseed to fit them. Apply resource 8, base
  attributes 39/40 and a requested single level step below 12, subtracting
  the old threshold once. No threshold curve is fitted. A gap, unsupported
  layer, shape, lifetime or numeric domain stops that actor's calculation.
  The trace records `[player, action, predicted_triple, detail]` in base level,
  within-level progress and base requirement order. At checks, detail holds
  three bitwise equality results. An internal match does not validate an
  animated HUD bar, effective modifiers, patch balance or total earned XP.
- The [buff wire note](re_dictionary/buff_status/README.md) supports examining
  the first two big-endian reference words of the exact 34-byte `043f`
  layout. `prior_spawn` points to the earliest strictly preceding supported
  `03f2` or `03f3` carrying the same number, including ties. This is a
  numeric cross-reference only. No source/target direction, active lifetime,
  applied effect or duration is inferred. The 38-byte variant and 22-byte
  `043e` remain opaque by default. See [optional wire comparisons](RECORD_FIELD_EVIDENCE.md).
- A death source can differ from a credited killer. An impact operand cannot
  quantify applied damage or healing. A movement class cannot establish a
  current position. Revivals, objectives and outcomes need independent
  matching evidence. See the [reference atlas](EVENT_SEMANTICS_2026-10-04.md)
  and [Korean research index](re_dictionary/INDEX.ko.md). The atlas candidate
  union, historical observations and current recording have separate counts.

Run `python -B -m unittest discover -s tests`. Optional browser checks use
`node tests/record_browser.cjs` with Playwright, `CHROMIUM_PATH` and `PYTHON`.
Only synthetic recordings are generated by the tests.
