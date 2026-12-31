# VGR decode map · 종합 해독표

[English overview](../../README.md) · [한국어 개요](../../README.ko.md) · [Field tables / 필드별 표](#layouts) · [Other layouts / 별도 형식](#other) · [Tools / 도구](#tools)

Follow a value from its byte position to a stored observation, then to a state update. A readable number can still have an unknown gameplay meaning.
Start with the header, pick the exact opcode **and** payload length, then check whether the actor, baseline and ordering conditions hold.

바이트 위치에서 읽은 값이 어떤 조건에서 경기 상태로 이어지는지 찾는 표입니다. 먼저 헤더를 읽고 **코드와 페이로드 길이가 모두 맞는 형식**을 고르세요.
개체, 기준값과 순서가 맞아야 상태를 계산할 수 있습니다. 숫자가 읽혀도 실제 게임 의미가 불명확하면 `?`를 남깁니다.

## Record boundaries · 기록 경계

The [event timeline](../analysis/event_timeline.py) addresses a row by numeric section, record index and byte offset. Two files such as `match.1.vgr` and `match.01.vgr` claim the same section. The reader rejects that family before emitting any rows, even if the bytes match. Within one section, repeated updates at the same timestamp keep their recorded order.

[이벤트 타임라인](../analysis/event_timeline.py)은 조각 번호, 기록 순번과 바이트 위치로 행을 구별합니다. `match.1.vgr`와 `match.01.vgr`처럼 같은 번호의 파일이 둘이면 내용이 같아도 첫 행을 내보내기 전에 중단합니다. 한 조각 안에서 같은 시각에 반복된 갱신은 기록 순서대로 남깁니다.

Start at record byte 0. Multibyte numbers are big-endian. The timestamp and length take 8 bytes. The opcode uses the next 2. Payload byte `+0` is record byte 10.
Offsets are decimal and ranges include both ends. In `041D/14`, `041D` is hexadecimal and 14 is the decimal payload size. `xx` varies. The examples use public format constants.

기록 시작을 0으로 셉니다. 여러 바이트 수는 빅엔디언입니다. 앞 8바이트는 시각과 길이, 다음 2바이트는 코드입니다. 페이로드 `+0`은 기록의 10번 바이트입니다.
오프셋은 십진수이며 양 끝을 포함합니다. `041D/14`는 16진수 코드 `041D`와 십진수 페이로드 길이 14를 뜻합니다. `xx`는 가변 바이트입니다. 예시는 공개된 형식 상수를 사용합니다.

| Record offset · 기록 위치 | Bytes · 바이트 | Read · 해독값 | Meaning · 의미 | Check · 확인 |
| --- | --- | --- | --- | --- |
| 0…3 | `xx xx xx xx` | f32 | Record time / 기록 시각 | Finite only / 유한한 값 |
| 4…7 | `00 00 00 10` | u32 = 16 | Body length / 본문 길이 | Includes opcode / 코드 포함 |
| 8…9 | `04 1D` | u16 = `041D` | Opcode / 명령 코드 | Payload length / 페이로드 길이 = 16 − 2 = 14 |
| 10…23 | 14 bytes | `+0…13` | Payload / 페이로드 | Next record / 다음 기록 = 8 + 16 = 24 |

[Frame reader / 경계 판독 코드](../core/vgr_records.py) · [Observed file boundaries / 관측 근거](RECORD_FRAMING_2026-09-06.md) · [Separate 24-byte CS exercise / 별도 합성 CS 실습](SYNTHETIC_RECORD.md)

## Interpreting a field · 상태로 연결하는 조건

`V` = verified byte layout or literal value. `C` = conditional interpretation requiring context. `?` = unresolved role or unused span in this reader. A missing observation stays distinct from zero.
The patterns below are conditions for different readers. They do not reconstruct a private recording.

`V`는 형식 또는 직접 읽은 값 확인, `C`는 문맥이 필요한 조건부 해석, `?`는 역할 미확정 또는 해당 판독기에서 읽지 않는 부분입니다. 미관측과 0을 구분합니다.
아래 행들은 각 판독 조건을 나타냅니다. 개인 녹화의 원문은 포함하지 않았습니다.

| Code/size · 코드/길이 | Offset · 위치 | Bytes · 바이트 | Read · 해독값 | Meaning · 의미 | State · 상태 | Notes · 비고 |
| --- | --- | --- | --- | --- | --- | --- |
| `03EE/216,222` | +160…163 | `xx × 4` | u32 | Roster actor / 명단 개체 | C | [Match-local / 녹화 안에서만](../core/native_roster.py) |
| `046F/69` | +64…67 | `xx × 4` | f32 | Clock anchor / 시계 기준점 | C | [Ambiguous time can be withheld / 모호한 시각은 보류](PLAYER_STATE_TIME_QUERY.md) |
| `03F3/746,750` | +298…313 | `xx × 16` | 4 × f32 | K/D/A, CS / 킬·데스·도움·CS | C | [Initial baseline with zero gate at +326 / 처음 등록되고 +326이 0일 때](../core/native_stats.py) |
| `03F3/746,750` | +350…353 | `xx × 4` | u32 | Baseline entry count / 초기 입력 항목 수 | C | [First spawn, +326…329 = 0, count ≤ 10 / 첫 생성, 조건 충족 시](NATIVE_INVENTORY_2026-10-04.md#spawn-and-seek-boundaries) |
| `03F3/746,750` | +354…393 | `xx × 40` | 10 × u32 | Item definitions / 아이템 정의 번호 | C | [Read indices 0 ≤ i < count / 입력 수만큼 판독](../core/native_inventory.py) |
| `03F3/746,750` | +394…433 | `xx × 40` | 10 × u32 | Item instances / 아이템 인스턴스 번호 | C | Same index i / 정의와 같은 인덱스 |
| `03F3/746,750` | +434…473 | `xx × 40` | 10 × u32 | Quantity inputs / 수량 입력 | C | [Low 16 bits, zero can stay held / 하위 16비트, 수량 0도 보유 가능](INVENTORY_CONTROLS_2026-10-04.md) |
| `041C/22` | +12…14 | `29 00 01` | 41, 0, SET | Set kills / 킬 수 지정 | C | [Layer 0, value at +8 / 0층, 값은 +8](NATIVE_COUNTER_FIELDS_2026-10-04.md) |
| `041C/22` | +12…14 | `2A 00 00` | 42, 0, ADD | Add deaths / 데스 수 가산 | C | [Known baseline / 기존 값 필요](../core/native_stats.py) |
| `041D/14` | +8…9 | `0B 00` | 11, ADD | Add assists / 도움 수 가산 | C | [Value at +4 / 값은 +4](../core/native_stats.py) |
| `041D/14` | +8…9 | `0E 00` | 14, ADD | Add displayed CS / 표시 CS 가산 | C | [Lane vs. jungle unresolved / 라인·정글 구분 미확정](NATIVE_COUNTER_FIELDS_2026-10-04.md) |
| `041D/14` | +8…9 | `02 00` | 2, ADD | Resource-2 input / 자원 2 입력 | V | [Unit unknown / 단위 미확정](RESOURCE_TWO.md) |
| `03F3/746,750` | +122…125 | `xx × 4` | f32 | Next stored value / 다음 저장값 | C | [Scoring target only / 다음 값은 채점에만 사용](../analysis/resource_two.py) |
| `0415/14` | +8 | `xx` | u8 | Selector / 선택 번호 | V | [Cast success unknown / 발동 미확정](../analysis/selector_debits.py) |
| `0416/22` | +16 | `xx` | u8 | Selector / 선택 번호 | V | [Same owner and group / 같은 소유자·시각 묶음](RESOURCE_TWO.md) |
| `042B/14` | +4…7 | `i b a c` | 4 × u8 | Index and three writes / 인덱스와 세 값 | C | [0 ≤ i < 8, visibility unknown / 시야 미확정](RECORD_PLAYBACK.md) |
| `048C/14` | +0…1, +6 | 2 + 1 bytes | u8 × 3 | Compact references / 축약 참조 | C | [Seek a unique later comparison / 후속 대조가 하나일 때만](../decoder_v2/record_playback/compact_refs.py) |
| `0448/6` | +0…3 | `xx × 4` | u32 | Item request / 아이템 요청 | C | [No proof of activation / 발동 미확정](../analysis/native_event_fields.py) |
| `0428/14` | +8…11 | `xx × 4` | f32 | Timer operand / 시간 입력 | C | [Duration and target unknown / 지속 시간·대상 미확정](COOLDOWN_EVENT_FIELDS_2026-10-14.md) |
| `03F1/6` | +0…3 | `xx × 4` | u32 | Team in end request / 종료 요청의 팀 | ? | [Winner unknown / 승패 미확정](../analysis/native_event_fields.py) |

The [inventory reader](../core/native_inventory.py) uses three arrays inside the general inspector's unparsed +354…553 span. +474…553 remains `?` here. `item_count` counts inputs. A later spawn with count zero leaves an existing actor's holdings intact. For supported inventory, the player's `record_boundary` identifies the last change, including an initial empty baseline. The result's boundary still identifies the query cutoff.

[보유 상태 판독기](../core/native_inventory.py)는 기본 탐색기가 미판독으로 남긴 +354…553에서 세 배열을 읽습니다. 여기서 +474…553은 여전히 `?`입니다. `item_count`는 입력 항목 수입니다. 이미 등록된 개체의 반복 헤더에 0이 와도 보유 상태를 유지합니다. 판독에 성공한 선수의 `record_boundary`는 처음 확인한 빈 목록을 포함해 마지막으로 상태가 바뀐 행을 가리킵니다. 결과 전체의 경계는 조회 종료 행입니다.

For `042B`, `i` names the index and `b a c` stand for the bits and two masks. The starting offset is `+88` for `03F2/122,126` and `+713` for `03F3/746,750`. The three writes land at `i`, `8+i` and `16+i` relative to that start. A later eligible header can test the last write. Earlier overwritten values and actual visibility remain unverified.

`042B`에서 `i`는 인덱스, `b a c`는 비트와 두 마스크입니다. `03F2/122,126`은 `+88`, `03F3/746,750`은 `+713`에서 시작합니다. 이 시작점에 `i`, `8+i`, `16+i`를 더한 세 칸에 기록합니다. 조건에 맞는 다음 헤더로 마지막 쓰기를 대조합니다. 덮어쓴 중간값과 실제 시야는 미확정입니다.

An unparsed span in the general inspector can be read by a separate experiment. For example, the [optional audit](../analysis/debit_probe.py) reads `03F3 +122`. The [indexed state check](../decoder_v2/record_playback/indexed_state.py) reads three arrays. The ordinary scoreboard keeps its own baseline rules.

기본 탐색기가 해석하지 않는 구간을 별도 도구에서 읽기도 합니다. [선택 실행 감사](../analysis/debit_probe.py)는 `03F3 +122`를 읽고 [인덱스별 상태 검사](../decoder_v2/record_playback/indexed_state.py)는 세 배열을 대조합니다. 점수판은 자체 기준값 규칙을 유지합니다.

<a id="evidence"></a>
## Evidence · 검증 근거

**Final-screen comparison · 최종 화면 대조 (#32)**

The [screen comparison](FINAL_SCREEN_COMPARISON.md) covered eight replay screens (68 player rows) and seven tournament screens (70 rows). These 15 matches included three 3v3 and twelve 5v5 matches. Kills, deaths and assists each matched 138/138. CS matched 118/118 where visible. The 20 other cells showed a different icon, so they supplied no CS value. The 532/532 player cells and 30/30 team kills use separate denominators. Three mid-match observations and one mixed clock were excluded from the final-screen sample.

기존 재생 화면 8경기 68행과 대회 화면 7경기 70행을 대조했습니다. 15경기 중 3대3은 3경기, 5대5는 12경기입니다. 킬·데스·도움은 각각 138/138, 보이는 CS는 118/118이었습니다. 다른 아이콘을 표시한 20칸은 CS로 세지 않았습니다. 선수 532/532칸과 팀 킬 30/30칸은 별도 집계입니다. 경기 도중의 관찰 3건과 시계가 뒤섞인 1건은 최종 화면에서 제외했습니다.

The default display candidates matched 130/138 player gold cells and 29/30 team gold cells. Delaying right-side post-death updates raised tournament agreement from 62/70 to 70/70 but reduced earlier replay agreement from 68/68 to 62/68. Choosing a rule by screen type after seeing the same examples explains 138/138. That choice needs a new test set. End-clock seconds agreed in 11/14 mapped cases, with one unmapped. Independent winner evidence was missing in 13/15.

골드 표시 기본 후보는 개인 130/138칸, 팀 29/30칸이 일치했습니다. 오른쪽 진영의 사망 뒤 갱신을 늦추면 대회 화면은 62/70에서 70/70으로 늘고 기존 재생 화면은 68/68에서 62/68로 줄었습니다. 같은 자료를 본 뒤 화면 유형에 따라 규칙을 고르면 138/138을 설명할 수 있습니다. 이 가정은 새 표본에서 다시 검증해야 합니다. 마지막 기록과 화면 시계의 정수 초가 맞은 경우는 11/14였고 1경기는 시각을 연결하지 못했습니다. 15경기 중 13경기는 독립된 승패 근거가 없었습니다.

**Internal replay checks · 파일 내부 검산 (#74, #75)**

The [entity check](RECORD_PLAYBACK.md) compared 259,329 eligible adjacent header pairs in 18 of the 20 recordings. One recording had a gap. Another had a clock anchor reversal. Holding the initial bytes matched 159,870 pairs. Applying the last eligible write per index in record order matched all 24 bytes in 259,329/259,329 pairs, gaining 99,459 and losing zero. The comparison addresses stored bytes at the next boundary. Intermediate overwrites and visibility remain unresolved.

[개체 상태 검사](RECORD_PLAYBACK.md)는 20개 녹화 중 18개에서 인접한 두 구간의 헤더를 259,329쌍 대조했고, 구간 누락과 시각 기준점 역전으로 각각 1개씩 보류했습니다. 초기값을 유지하면 159,870쌍이 맞았습니다. 인덱스마다 기록 순서상 마지막 유효 값을 적용하자 259,329/259,329쌍의 24바이트 전체가 맞았습니다. 99,459쌍이 추가로 맞았고 기존 일치를 잃은 쌍은 없었습니다. 다음 구간 경계의 저장값으로 중간에 덮어쓴 값과 실제 시야는 검증할 수 없습니다.

The [installed viewer](REPLAY_VIEWER.md) checked sequential and indexed reads over 9,796,157 rows in 2,503 parts from these same 20 recordings. It limited one recording to structure. The separate timeline comparison checked 541,587 shared values and withheld 83. Both Python versions used the same inputs, and both lookup paths share the decoder. Repetition adds no matches to the sample.

[설치판 뷰어](REPLAY_VIEWER.md)는 같은 녹화 20개의 2,503개 조각에서 9,796,157행을 순차로 읽은 결과와 인덱스 조회 결과를 대조했습니다. 녹화 1개는 구조만 확인했습니다. 별도 타임라인과 공통 값 541,587개를 대조했고 83개는 보류했습니다. 두 Python 버전의 입력은 같고 두 조회 경로는 같은 판독기를 씁니다. 반복 실행은 경기 수에 더하지 않습니다.

**Earlier checks with different units · 별도 단위로 집계한 기존 검사**

- [Framing and state references / 기록 경계·선수 상태 집계](evidence/2026-10-04-accuracy/summary.json) — 56 recordings, 7,870 parts, 30,729,156 records. The separate [state check](PLAYER_STATE_ACCURACY_2026-10-04.md) used 8 recordings on one build. The 7 groups were name, hero, KDA, items, gold balance, net worth and CS at the recorded endpoint. All 259/259 groups across 37 players matched through each of three paths (777/777 repeated checks). These eight recording endpoints and the 68 final-screen player rows above measure different things. The three holdouts had 18 players and 126 groups.
- 기록 경계 자료는 56개 녹화, 7,870조각, 30,729,156건입니다. 별도의 선수 상태 검증은 한 빌드의 기존 녹화 8개에서 마지막 기록을 기준으로 이름·영웅·KDA·아이템·보유 골드·순자산·CS를 대조했습니다. 선수 37명의 259/259개 항목이 세 경로에서 각각 일치했습니다(중복 포함 777/777). 이 녹화 8개의 기록 끝에서 확인한 항목과 앞의 재생 화면 68행은 집계 기준이 다릅니다. 이 중 검증용 3개 녹화는 18명, 126개 항목입니다.
- [Resource 2 / 자원 2](RESOURCE_TWO.md) — Four of five earlier validation recordings qualified. One lacked a terminal marker. Of 4,706 adjacent same-owner header pairs, 672 were withheld. Ordinary and gated pairs matched 3,667/3,667 and changed pairs matched 6/367. The 36 unpaired terminal headers form no pairs. Rank-aware selector predictions on 5,040 negative inputs matched 3,130, missed 51 and abstained on 1,859.
- 기존 검증용 녹화 5개에서 종료 표식이 없는 1개를 보류했습니다. 같은 소유자의 인접 헤더 4,706쌍 중 672쌍을 보류했고, 일반·열림·닫힘은 3,667/3,667, 변경은 6/367 일치했습니다. 변경 구간 361쌍이 틀렸습니다. 마지막 헤더 36개는 짝이 없습니다. 음수 입력 5,040건의 등급 고려 예측은 3,130건 일치, 51건 오류, 1,859건 보류입니다.

These are separate earlier checks. No new game or independent screen was added. Stored inputs cannot establish activation, mana, cooldown, kill attribution, world coordinates or a winner.
기존 검증의 분모는 서로 다릅니다. 새 경기와 새 독립 화면은 추가되지 않았습니다. 저장된 입력만으로 발동, 마나, 쿨다운, 킬 귀속, 실제 좌표, 승패를 확정하지 않습니다.

<a id="layouts"></a>

## Inspector field tables · 탐색기 필드별 표

The [layout reader](../analysis/record_fields.py) and [inspection options](../decoder_v2/record_inspection.py) define **57 layouts for 50 opcodes** through `--transition-evidence`. There are 273 typed fields and 90 unparsed spans when each layout is counted once. Later reports can add comparisons. These counts describe the reader's schema.
[필드 판독기](../analysis/record_fields.py)와 [탐색 옵션](../decoder_v2/record_inspection.py)을 기준으로 `--transition-evidence`까지 포함했습니다. 코드 50개의 57개 형식을 하나씩 세면 판독 필드 273개와 남은 구간 90개입니다. 이 수치는 판독 명세의 크기입니다.

The last column gives the field name and first mode that exposes it. Each mode includes earlier modes. `V` covers reading the value. A `C` or `?` field can also have an exact numeric representation. Reference types in the table use recording-local IDs.
마지막 열은 코드의 필드명과 처음 읽을 수 있는 모드를 보여 줍니다. 뒤 모드는 앞 모드를 포함합니다. `V`는 값 판독 범위에 해당합니다. `C`와 `?`에도 정확히 읽을 수 있는 숫자가 있습니다. 참조는 녹화 안에서만 연결합니다.

| Mode · 모드 | Inspector option · 탐색기 옵션 | Layouts · 형식 | Fields · 필드 |
| --- | --- | ---: | ---: |
| 1 | Default / 기본 | 28 | 100 |
| 2 | `--field-evidence` | 53 | 172 |
| 3 | `--progression-evidence` | 54 | 186 |
| 4 | `--combat-evidence` | 55 | 252 |
| 5 | `--status-evidence` | 57 | 269 |
| 6 | `--transition-evidence` | 57 | 273 |

The offset and width columns cover the payload exactly once. Open a group or search for an opcode. A blank type shown as `—` means no typed field in this reader.
각 형식의 위치와 크기를 합치면 페이로드 전체가 됩니다. 묶음을 열거나 코드를 검색하세요. 형식 열의 `—`는 해당 구간을 이 탐색기에서 필드로 읽지 않는다는 뜻입니다.

<details>
<summary><strong>Roster, entities and clocks · 명단·개체·시계</strong> (9)</summary>

| Form · 형식 | Offset · 위치 | Bytes · 크기 | Read · 해독 | Meaning · 의미 | V/C/? | Field · 모드 |
| --- | --- | --- | --- | --- | --- | --- |
| `03EE/216` | `+0…159` | 160 | — | Unparsed / 미판독 | ? | — |
| `03EE/216` | `+160…163` | 4 | u32 | Actor reference / 개체 참조 | C | `actor` · 1 |
| `03EE/216` | `+164…167` | 4 | u32 | Definition key / 정의 키 | C | `definition` · 1 |
| `03EE/216` | `+168…209` | 42 | — | Unparsed / 미판독 | ? | — |
| `03EE/216` | `+210` | 1 | u8 | Team grouping / 진영 구분 | C | `team_byte` · 1 |
| `03EE/216` | `+211…215` | 5 | — | Unparsed / 미판독 | ? | — |
| `03EE/222` | `+0…159` | 160 | — | Unparsed / 미판독 | ? | — |
| `03EE/222` | `+160…163` | 4 | u32 | Actor reference / 개체 참조 | C | `actor` · 1 |
| `03EE/222` | `+164…167` | 4 | u32 | Definition key / 정의 키 | C | `definition` · 1 |
| `03EE/222` | `+168…209` | 42 | — | Unparsed / 미판독 | ? | — |
| `03EE/222` | `+210` | 1 | u8 | Team grouping / 진영 구분 | C | `team_byte` · 1 |
| `03EE/222` | `+211…221` | 11 | — | Unparsed / 미판독 | ? | — |
| `03F1/6` | `+0…3` | 4 | u32 | Team field, winner unknown / 팀 필드, 승리 팀 미확정 | ? | `requested_team` · 1 |
| `03F1/6` | `+4` | 1 | u8 | Reason byte / 사유 바이트 | ? | `reason` · 1 |
| `03F1/6` | `+5` | 1 | — | Unparsed / 미판독 | ? | — |
| `03F2/122` | `+0…3` | 4 | u32 | Definition key / 정의 키 | C | `definition` · 1 |
| `03F2/122` | `+4…7` | 4 | — | Unparsed / 미판독 | ? | — |
| `03F2/122` | `+8…11` | 4 | u32 | Actor reference / 개체 참조 | C | `actor` · 1 |
| `03F2/122` | `+12…15` | 4 | f32 | Vector component 1 / 벡터 성분 1 | ? | `component_1` · 2 |
| `03F2/122` | `+16…19` | 4 | f32 | Vector component 2 / 벡터 성분 2 | ? | `component_2` · 2 |
| `03F2/122` | `+20…23` | 4 | f32 | Vector component 3 / 벡터 성분 3 | ? | `component_3` · 2 |
| `03F2/122` | `+24…35` | 12 | — | Unparsed / 미판독 | ? | — |
| `03F2/122` | `+36…39` | 4 | f32 | Snapshot scalar / 기준 행 수치 후보 | C | `snapshot_operand` · 2 |
| `03F2/122` | `+40…43` | 4 | f32 | Adjacent scalar / 인접 수치 | ? | `entity_control_word` · 4 |
| `03F2/122` | `+44…115` | 72 | — | Unparsed / 미판독 | ? | — |
| `03F2/122` | `+116` | 1 | u8 | Motion tag / 이동 태그 후보 | C | `motion_key` · 2 |
| `03F2/122` | `+117` | 1 | — | Unparsed / 미판독 | ? | — |
| `03F2/122` | `+118` | 1 | u8 | Snapshot flag / 기준 행 플래그 | ? | `snapshot_flag` · 2 |
| `03F2/122` | `+119…120` | 2 | — | Unparsed / 미판독 | ? | — |
| `03F2/122` | `+121` | 1 | u8 | Side candidate / 진영 후보 | C | `side_byte` · 2 |
| `03F2/126` | `+0…3` | 4 | u32 | Definition key / 정의 키 | C | `definition` · 1 |
| `03F2/126` | `+4…7` | 4 | — | Unparsed / 미판독 | ? | — |
| `03F2/126` | `+8…11` | 4 | u32 | Actor reference / 개체 참조 | C | `actor` · 1 |
| `03F2/126` | `+12…15` | 4 | f32 | Vector component 1 / 벡터 성분 1 | ? | `component_1` · 2 |
| `03F2/126` | `+16…19` | 4 | f32 | Vector component 2 / 벡터 성분 2 | ? | `component_2` · 2 |
| `03F2/126` | `+20…23` | 4 | f32 | Vector component 3 / 벡터 성분 3 | ? | `component_3` · 2 |
| `03F2/126` | `+24…35` | 12 | — | Unparsed / 미판독 | ? | — |
| `03F2/126` | `+36…39` | 4 | f32 | Snapshot scalar / 기준 행 수치 후보 | C | `snapshot_operand` · 2 |
| `03F2/126` | `+40…43` | 4 | f32 | Adjacent scalar / 인접 수치 | ? | `entity_control_word` · 4 |
| `03F2/126` | `+44…115` | 72 | — | Unparsed / 미판독 | ? | — |
| `03F2/126` | `+116` | 1 | u8 | Motion tag / 이동 태그 후보 | C | `motion_key` · 2 |
| `03F2/126` | `+117` | 1 | — | Unparsed / 미판독 | ? | — |
| `03F2/126` | `+118` | 1 | u8 | Snapshot flag / 기준 행 플래그 | ? | `snapshot_flag` · 2 |
| `03F2/126` | `+119…120` | 2 | — | Unparsed / 미판독 | ? | — |
| `03F2/126` | `+121` | 1 | u8 | Side candidate / 진영 후보 | C | `side_byte` · 2 |
| `03F2/126` | `+122…125` | 4 | — | Unparsed / 미판독 | ? | — |
| `03F3/746` | `+0…3` | 4 | u32 | Definition key / 정의 키 | C | `definition` · 1 |
| `03F3/746` | `+4…7` | 4 | — | Unparsed / 미판독 | ? | — |
| `03F3/746` | `+8…11` | 4 | u32 | Actor reference / 개체 참조 | C | `actor` · 1 |
| `03F3/746` | `+12…14` | 3 | — | Unparsed / 미판독 | ? | — |
| `03F3/746` | `+15` | 1 | u8 | Side candidate / 진영 후보 | C | `side_byte` · 2 |
| `03F3/746` | `+16…17` | 2 | — | Unparsed / 미판독 | ? | — |
| `03F3/746` | `+18…21` | 4 | f32 | Vector component 1 / 벡터 성분 1 | ? | `component_1` · 2 |
| `03F3/746` | `+22…25` | 4 | f32 | Vector component 2 / 벡터 성분 2 | ? | `component_2` · 2 |
| `03F3/746` | `+26…29` | 4 | f32 | Vector component 3 / 벡터 성분 3 | ? | `component_3` · 2 |
| `03F3/746` | `+30…41` | 12 | — | Unparsed / 미판독 | ? | — |
| `03F3/746` | `+42…45` | 4 | f32 | Health candidate / 체력 후보 | C | `health_word` · 4 |
| `03F3/746` | `+46…49` | 4 | f32 | Base capacity / 기본 상한 후보 | C | `capacity_base` · 4 |
| `03F3/746` | `+50…53` | 4 | f32 | Extra capacity / 추가 상한 후보 | C | `capacity_bonus` · 4 |
| `03F3/746` | `+54…57` | 4 | f32 | Capacity scale / 상한 배율 후보 | C | `capacity_scale` · 4 |
| `03F3/746` | `+58…61` | 4 | f32 | Alternate pool candidate / 대체 자원 후보 | C | `alternate_pool` · 4 |
| `03F3/746` | `+62…285` | 224 | — | Unparsed / 미판독 | ? | — |
| `03F3/746` | `+286…289` | 4 | f32 | Spendable gold / 보유 골드 | C | `gold_balance` · 1 |
| `03F3/746` | `+290…293` | 4 | f32 | Net worth candidate / 순자산 후보 | C | `net_worth` · 1 |
| `03F3/746` | `+294…297` | 4 | f32 | Base level / 기준 레벨 | C | `base_level` · 1 |
| `03F3/746` | `+298…301` | 4 | f32 | Kills baseline / 킬 기준값 | C | `kills` · 1 |
| `03F3/746` | `+302…305` | 4 | f32 | Deaths baseline / 데스 기준값 | C | `deaths` · 1 |
| `03F3/746` | `+306…309` | 4 | f32 | Assists baseline / 도움 기준값 | C | `assists` · 1 |
| `03F3/746` | `+310…313` | 4 | f32 | Displayed CS baseline / 표시 CS 기준값 | C | `minion_kills` · 1 |
| `03F3/746` | `+314…317` | 4 | — | Unparsed / 미판독 | ? | — |
| `03F3/746` | `+318…321` | 4 | f32 | XP progress / 경험치 진행량 후보 | C | `xp_progress` · 1 |
| `03F3/746` | `+322…325` | 4 | f32 | XP requirement candidate / 필요 경험치 후보 | C | `base_required` · 1 |
| `03F3/746` | `+326…329` | 4 | u32 | Baseline condition / 기준값 채택 조건 | C | `gate` · 1 |
| `03F3/746` | `+330…337` | 8 | — | Unparsed / 미판독 | ? | — |
| `03F3/746` | `+338…341` | 4 | f32 | Pool 4 candidate / 자원 4 후보 | C | `pool_4` · 4 |
| `03F3/746` | `+342…345` | 4 | f32 | Pool 4 comparison / 자원 4 대조값 | C | `pool_4_mirror` · 4 |
| `03F3/746` | `+346…349` | 4 | f32 | Pool 5 candidate / 자원 5 후보 | C | `pool_5` · 4 |
| `03F3/746` | `+350…353` | 4 | u32 | Item count word / 아이템 개수 | C | `item_count` · 1 |
| `03F3/746` | `+354…553` | 200 | — | Unparsed / 미판독 | ? | — |
| `03F3/746` | `+554…557` | 4 | u32 | Selector slot 0 / 선택 번호 칸 0 | C | `selector_0` · 3 |
| `03F3/746` | `+558…561` | 4 | u32 | Selector slot 1 / 선택 번호 칸 1 | C | `selector_1` · 3 |
| `03F3/746` | `+562…565` | 4 | u32 | Selector slot 2 / 선택 번호 칸 2 | C | `selector_2` · 3 |
| `03F3/746` | `+566…569` | 4 | u32 | Rank slot 0 / 등급 칸 0 | C | `rank_word_0` · 3 |
| `03F3/746` | `+570…573` | 4 | u32 | Rank slot 1 / 등급 칸 1 | C | `rank_word_1` · 3 |
| `03F3/746` | `+574…577` | 4 | u32 | Rank slot 2 / 등급 칸 2 | C | `rank_word_2` · 3 |
| `03F3/746` | `+578…704` | 127 | — | Unparsed / 미판독 | ? | — |
| `03F3/746` | `+705…708` | 4 | u32 | Loop word / 반복값 | ? | `loop` · 1 |
| `03F3/746` | `+709…744` | 36 | — | Unparsed / 미판독 | ? | — |
| `03F3/746` | `+745` | 1 | u8 | Motion tag / 이동 태그 후보 | C | `motion_key` · 2 |
| `03F3/750` | `+0…3` | 4 | u32 | Definition key / 정의 키 | C | `definition` · 1 |
| `03F3/750` | `+4…7` | 4 | — | Unparsed / 미판독 | ? | — |
| `03F3/750` | `+8…11` | 4 | u32 | Actor reference / 개체 참조 | C | `actor` · 1 |
| `03F3/750` | `+12…14` | 3 | — | Unparsed / 미판독 | ? | — |
| `03F3/750` | `+15` | 1 | u8 | Side candidate / 진영 후보 | C | `side_byte` · 2 |
| `03F3/750` | `+16…17` | 2 | — | Unparsed / 미판독 | ? | — |
| `03F3/750` | `+18…21` | 4 | f32 | Vector component 1 / 벡터 성분 1 | ? | `component_1` · 2 |
| `03F3/750` | `+22…25` | 4 | f32 | Vector component 2 / 벡터 성분 2 | ? | `component_2` · 2 |
| `03F3/750` | `+26…29` | 4 | f32 | Vector component 3 / 벡터 성분 3 | ? | `component_3` · 2 |
| `03F3/750` | `+30…41` | 12 | — | Unparsed / 미판독 | ? | — |
| `03F3/750` | `+42…45` | 4 | f32 | Health candidate / 체력 후보 | C | `health_word` · 4 |
| `03F3/750` | `+46…49` | 4 | f32 | Base capacity / 기본 상한 후보 | C | `capacity_base` · 4 |
| `03F3/750` | `+50…53` | 4 | f32 | Extra capacity / 추가 상한 후보 | C | `capacity_bonus` · 4 |
| `03F3/750` | `+54…57` | 4 | f32 | Capacity scale / 상한 배율 후보 | C | `capacity_scale` · 4 |
| `03F3/750` | `+58…61` | 4 | f32 | Alternate pool candidate / 대체 자원 후보 | C | `alternate_pool` · 4 |
| `03F3/750` | `+62…285` | 224 | — | Unparsed / 미판독 | ? | — |
| `03F3/750` | `+286…289` | 4 | f32 | Spendable gold / 보유 골드 | C | `gold_balance` · 1 |
| `03F3/750` | `+290…293` | 4 | f32 | Net worth candidate / 순자산 후보 | C | `net_worth` · 1 |
| `03F3/750` | `+294…297` | 4 | f32 | Base level / 기준 레벨 | C | `base_level` · 1 |
| `03F3/750` | `+298…301` | 4 | f32 | Kills baseline / 킬 기준값 | C | `kills` · 1 |
| `03F3/750` | `+302…305` | 4 | f32 | Deaths baseline / 데스 기준값 | C | `deaths` · 1 |
| `03F3/750` | `+306…309` | 4 | f32 | Assists baseline / 도움 기준값 | C | `assists` · 1 |
| `03F3/750` | `+310…313` | 4 | f32 | Displayed CS baseline / 표시 CS 기준값 | C | `minion_kills` · 1 |
| `03F3/750` | `+314…317` | 4 | — | Unparsed / 미판독 | ? | — |
| `03F3/750` | `+318…321` | 4 | f32 | XP progress / 경험치 진행량 후보 | C | `xp_progress` · 1 |
| `03F3/750` | `+322…325` | 4 | f32 | XP requirement candidate / 필요 경험치 후보 | C | `base_required` · 1 |
| `03F3/750` | `+326…329` | 4 | u32 | Baseline condition / 기준값 채택 조건 | C | `gate` · 1 |
| `03F3/750` | `+330…337` | 8 | — | Unparsed / 미판독 | ? | — |
| `03F3/750` | `+338…341` | 4 | f32 | Pool 4 candidate / 자원 4 후보 | C | `pool_4` · 4 |
| `03F3/750` | `+342…345` | 4 | f32 | Pool 4 comparison / 자원 4 대조값 | C | `pool_4_mirror` · 4 |
| `03F3/750` | `+346…349` | 4 | f32 | Pool 5 candidate / 자원 5 후보 | C | `pool_5` · 4 |
| `03F3/750` | `+350…353` | 4 | u32 | Item count word / 아이템 개수 | C | `item_count` · 1 |
| `03F3/750` | `+354…553` | 200 | — | Unparsed / 미판독 | ? | — |
| `03F3/750` | `+554…557` | 4 | u32 | Selector slot 0 / 선택 번호 칸 0 | C | `selector_0` · 3 |
| `03F3/750` | `+558…561` | 4 | u32 | Selector slot 1 / 선택 번호 칸 1 | C | `selector_1` · 3 |
| `03F3/750` | `+562…565` | 4 | u32 | Selector slot 2 / 선택 번호 칸 2 | C | `selector_2` · 3 |
| `03F3/750` | `+566…569` | 4 | u32 | Rank slot 0 / 등급 칸 0 | C | `rank_word_0` · 3 |
| `03F3/750` | `+570…573` | 4 | u32 | Rank slot 1 / 등급 칸 1 | C | `rank_word_1` · 3 |
| `03F3/750` | `+574…577` | 4 | u32 | Rank slot 2 / 등급 칸 2 | C | `rank_word_2` · 3 |
| `03F3/750` | `+578…704` | 127 | — | Unparsed / 미판독 | ? | — |
| `03F3/750` | `+705…708` | 4 | u32 | Loop word / 반복값 | ? | `loop` · 1 |
| `03F3/750` | `+709…744` | 36 | — | Unparsed / 미판독 | ? | — |
| `03F3/750` | `+745` | 1 | u8 | Motion tag / 이동 태그 후보 | C | `motion_key` · 2 |
| `03F3/750` | `+746…749` | 4 | — | Unparsed / 미판독 | ? | — |
| `040B/6` | `+0…3` | 4 | u32 | Actor reference / 개체 참조 | C | `actor` · 1 |
| `040B/6` | `+4…5` | 2 | — | Unparsed / 미판독 | ? | — |
| `046F/69` | `+0…63` | 64 | — | Unparsed / 미판독 | ? | — |
| `046F/69` | `+64…67` | 4 | f32 | Clock anchor value / 시계 기준값 | C | `game_clock` · 1 |
| `046F/69` | `+68` | 1 | — | Unparsed / 미판독 | ? | — |

</details>

<details>
<summary><strong>Motion and references · 이동·참조</strong> (17)</summary>

| Form · 형식 | Offset · 위치 | Bytes · 크기 | Read · 해독 | Meaning · 의미 | V/C/? | Field · 모드 |
| --- | --- | --- | --- | --- | --- | --- |
| `03F8/9` | `+0` | 1 | u8 | Motion tag / 이동 태그 후보 | C | `motion_key` · 2 |
| `03F8/9` | `+1…4` | 4 | f32 | Vector component 1 / 벡터 성분 1 | ? | `component_1` · 2 |
| `03F8/9` | `+5…8` | 4 | f32 | Vector component 2 / 벡터 성분 2 | ? | `component_2` · 2 |
| `03F8/14` | `+0` | 1 | u8 | Motion tag / 이동 태그 후보 | C | `motion_key` · 2 |
| `03F8/14` | `+1…4` | 4 | f32 | Vector component 1 / 벡터 성분 1 | ? | `component_1` · 2 |
| `03F8/14` | `+5…8` | 4 | f32 | Vector component 2 / 벡터 성분 2 | ? | `component_2` · 2 |
| `03F8/14` | `+9…13` | 5 | — | Unparsed / 미판독 | ? | — |
| `03F9/14` | `+0` | 1 | u8 | Motion tag / 이동 태그 후보 | C | `motion_key` · 2 |
| `03F9/14` | `+1…4` | 4 | f32 | Vector component 1 / 벡터 성분 1 | ? | `component_1` · 2 |
| `03F9/14` | `+5…8` | 4 | f32 | Vector component 2 / 벡터 성분 2 | ? | `component_2` · 2 |
| `03F9/14` | `+9…12` | 4 | f32 | Vector component 3 / 벡터 성분 3 | ? | `component_3` · 2 |
| `03F9/14` | `+13` | 1 | — | Unparsed / 미판독 | ? | — |
| `03FA/22` | `+0…3` | 4 | u32 | First reference / 첫 참조 | C | `first_ref` · 2 |
| `03FA/22` | `+4…7` | 4 | u32 | Second reference / 둘째 참조 | C | `second_ref` · 2 |
| `03FA/22` | `+8…11` | 4 | f32 | Vector component 1 / 벡터 성분 1 | ? | `component_1` · 2 |
| `03FA/22` | `+12…15` | 4 | f32 | Vector component 2 / 벡터 성분 2 | ? | `component_2` · 2 |
| `03FA/22` | `+16…19` | 4 | f32 | Vector component 3 / 벡터 성분 3 | ? | `component_3` · 2 |
| `03FA/22` | `+20…21` | 2 | — | Unparsed / 미판독 | ? | — |
| `03FB/22` | `+0…3` | 4 | u32 | First reference / 첫 참조 | C | `first_ref` · 2 |
| `03FB/22` | `+4…7` | 4 | f32 | Vector component 1 / 벡터 성분 1 | ? | `component_1` · 2 |
| `03FB/22` | `+8…11` | 4 | f32 | Vector component 2 / 벡터 성분 2 | ? | `component_2` · 2 |
| `03FB/22` | `+12…15` | 4 | f32 | Vector component 3 / 벡터 성분 3 | ? | `component_3` · 2 |
| `03FB/22` | `+16…21` | 6 | — | Unparsed / 미판독 | ? | — |
| `0403/22` | `+0…3` | 4 | u32 | First reference / 첫 참조 | C | `first_ref` · 2 |
| `0403/22` | `+4…21` | 18 | — | Unparsed / 미판독 | ? | — |
| `0409/22` | `+0…3` | 4 | u32 | First reference / 첫 참조 | C | `first_ref` · 2 |
| `0409/22` | `+4…21` | 18 | — | Unparsed / 미판독 | ? | — |
| `040D/22` | `+0…3` | 4 | u32 | Pairing key / 연결 키 후보 | C | `pair_key` · 2 |
| `040D/22` | `+4…7` | 4 | u32 | Effect key / 효과 키 후보 | C | `effect_key` · 4 |
| `040D/22` | `+8…11` | 4 | f32 | Vector component 1 / 벡터 성분 1 | ? | `component_1` · 4 |
| `040D/22` | `+12…13` | 2 | u16 | Short word / 짧은 정수 | ? | `short_word` · 4 |
| `040D/22` | `+14` | 1 | u8 | Compact tag 1 / 축약 태그 1 | C | `compact_tag_1` · 4 |
| `040D/22` | `+15` | 1 | u8 | Compact tag 2 / 축약 태그 2 | C | `compact_tag_2` · 4 |
| `040D/22` | `+16` | 1 | u8 | Compact tag 3 / 축약 태그 3 | C | `compact_tag_3` · 4 |
| `040D/22` | `+17…21` | 5 | — | Unparsed / 미판독 | ? | — |
| `040E/30` | `+0…3` | 4 | u32 | Pairing key / 연결 키 후보 | C | `pair_key` · 2 |
| `040E/30` | `+4…7` | 4 | u32 | Effect key / 효과 키 후보 | C | `effect_key` · 4 |
| `040E/30` | `+8…11` | 4 | f32 | Vector component 1 / 벡터 성분 1 | ? | `component_1` · 4 |
| `040E/30` | `+12…15` | 4 | f32 | Vector component 2 / 벡터 성분 2 | ? | `component_2` · 4 |
| `040E/30` | `+16…19` | 4 | f32 | Vector component 3 / 벡터 성분 3 | ? | `component_3` · 4 |
| `040E/30` | `+20…23` | 4 | f32 | Vector component 4 / 벡터 성분 4 | ? | `component_4` · 4 |
| `040E/30` | `+24…25` | 2 | u16 | Short word / 짧은 정수 | ? | `short_word` · 4 |
| `040E/30` | `+26` | 1 | u8 | Compact tag 1 / 축약 태그 1 | C | `compact_tag_1` · 4 |
| `040E/30` | `+27` | 1 | u8 | Compact tag 2 / 축약 태그 2 | C | `compact_tag_2` · 4 |
| `040E/30` | `+28…29` | 2 | — | Unparsed / 미판독 | ? | — |
| `040F/46` | `+0…3` | 4 | u32 | Pairing key / 연결 키 후보 | C | `pair_key` · 2 |
| `040F/46` | `+4…7` | 4 | u32 | Effect key / 효과 키 후보 | C | `effect_key` · 4 |
| `040F/46` | `+8…11` | 4 | f32 | Vector component 1 / 벡터 성분 1 | ? | `component_1` · 4 |
| `040F/46` | `+12…15` | 4 | f32 | Vector component 2 / 벡터 성분 2 | ? | `component_2` · 4 |
| `040F/46` | `+16…19` | 4 | f32 | Vector component 3 / 벡터 성분 3 | ? | `component_3` · 4 |
| `040F/46` | `+20…23` | 4 | f32 | Vector component 4 / 벡터 성분 4 | ? | `component_4` · 4 |
| `040F/46` | `+24…27` | 4 | f32 | Vector component 5 / 벡터 성분 5 | ? | `component_5` · 4 |
| `040F/46` | `+28…31` | 4 | f32 | Vector component 6 / 벡터 성분 6 | ? | `component_6` · 4 |
| `040F/46` | `+32…35` | 4 | f32 | Vector component 7 / 벡터 성분 7 | ? | `component_7` · 4 |
| `040F/46` | `+36…39` | 4 | f32 | Vector component 8 / 벡터 성분 8 | ? | `component_8` · 4 |
| `040F/46` | `+40…41` | 2 | u16 | Short word / 짧은 정수 | ? | `short_word` · 4 |
| `040F/46` | `+42` | 1 | u8 | Compact tag 1 / 축약 태그 1 | C | `compact_tag_1` · 4 |
| `040F/46` | `+43` | 1 | u8 | Compact tag 2 / 축약 태그 2 | C | `compact_tag_2` · 4 |
| `040F/46` | `+44…45` | 2 | — | Unparsed / 미판독 | ? | — |
| `0410/22` | `+0…3` | 4 | u32 | Pairing key / 연결 키 후보 | C | `pair_key` · 2 |
| `0410/22` | `+4…7` | 4 | f32 | Vector component 1 / 벡터 성분 1 | ? | `component_1` · 4 |
| `0410/22` | `+8…11` | 4 | f32 | Vector component 2 / 벡터 성분 2 | ? | `component_2` · 4 |
| `0410/22` | `+12…15` | 4 | f32 | Vector component 3 / 벡터 성분 3 | ? | `component_3` · 4 |
| `0410/22` | `+16` | 1 | u8 | Control byte / 제어 바이트 | ? | `control_byte` · 4 |
| `0410/22` | `+17…21` | 5 | — | Unparsed / 미판독 | ? | — |
| `0419/30` | `+0…3` | 4 | — | Unparsed / 미판독 | ? | — |
| `0419/30` | `+4…7` | 4 | u32 | Second reference / 둘째 참조 | C | `second_ref` · 2 |
| `0419/30` | `+8…29` | 22 | — | Unparsed / 미판독 | ? | — |
| `0424/6` | `+0…3` | 4 | u32 | First reference / 첫 참조 | C | `first_ref` · 2 |
| `0424/6` | `+4` | 1 | u8 | Request flag / 요청 플래그 | ? | `request_flag` · 4 |
| `0424/6` | `+5` | 1 | — | Unparsed / 미판독 | ? | — |
| `0425/6` | `+0…3` | 4 | u32 | Target reference / 대상 참조 후보 | C | `target_ref` · 4 |
| `0425/6` | `+4…5` | 2 | — | Unparsed / 미판독 | ? | — |
| `042C/6` | `+0…3` | 4 | u32 | First reference / 첫 참조 | C | `first_ref` · 2 |
| `042C/6` | `+4…5` | 2 | — | Unparsed / 미판독 | ? | — |
| `0432/22` | `+0…3` | 4 | u32 | First reference / 첫 참조 | C | `first_ref` · 2 |
| `0432/22` | `+4…7` | 4 | f32 | Vector component 1 / 벡터 성분 1 | ? | `component_1` · 4 |
| `0432/22` | `+8…11` | 4 | f32 | Vector component 2 / 벡터 성분 2 | ? | `component_2` · 4 |
| `0432/22` | `+12…15` | 4 | f32 | Vector component 3 / 벡터 성분 3 | ? | `component_3` · 4 |
| `0432/22` | `+16…21` | 6 | — | Unparsed / 미판독 | ? | — |
| `043C/14` | `+0…3` | 4 | u32 | First reference / 첫 참조 | C | `first_ref` · 2 |
| `043C/14` | `+4…13` | 10 | — | Unparsed / 미판독 | ? | — |

</details>

<details>
<summary><strong>Counters, resources and state · 점수·자원·상태</strong> (7)</summary>

| Form · 형식 | Offset · 위치 | Bytes · 크기 | Read · 해독 | Meaning · 의미 | V/C/? | Field · 모드 |
| --- | --- | --- | --- | --- | --- | --- |
| `041C/22` | `+0…3` | 4 | u32 | Actor reference / 개체 참조 | C | `actor` · 1 |
| `041C/22` | `+4…7` | 4 | — | Unparsed / 미판독 | ? | — |
| `041C/22` | `+8…11` | 4 | f32 | Numeric operand / 수치 피연산자 | V | `operand` · 1 |
| `041C/22` | `+12` | 1 | u8 | Index / 인덱스 | V | `index` · 1 |
| `041C/22` | `+13` | 1 | u8 | Attribute layer / 능력치 층 | V | `layer` · 1 |
| `041C/22` | `+14` | 1 | u8 | Mode byte / 모드 바이트 | V | `mode` · 1 |
| `041C/22` | `+15…21` | 7 | — | Unparsed / 미판독 | ? | — |
| `041D/14` | `+0…3` | 4 | u32 | Actor reference / 개체 참조 | C | `actor` · 1 |
| `041D/14` | `+4…7` | 4 | f32 | Numeric operand / 수치 피연산자 | V | `operand` · 1 |
| `041D/14` | `+8` | 1 | u8 | Index / 인덱스 | V | `index` · 1 |
| `041D/14` | `+9` | 1 | u8 | Mode byte / 모드 바이트 | V | `mode` · 1 |
| `041D/14` | `+10` | 1 | u8 | Flag A / 표시 플래그 A | ? | `presentation_a` · 4 |
| `041D/14` | `+11` | 1 | u8 | Flag B / 표시 플래그 B | ? | `presentation_b` · 4 |
| `041D/14` | `+12…13` | 2 | — | Unparsed / 미판독 | ? | — |
| `041E/22` | `+0…3` | 4 | u32 | Actor reference / 개체 참조 | C | `actor` · 1 |
| `041E/22` | `+4…7` | 4 | u32 | Source candidate / 출처 참조 후보 | C | `source_ref` · 1 |
| `041E/22` | `+8…11` | 4 | f32 | Numeric operand / 수치 피연산자 | V | `operand` · 1 |
| `041E/22` | `+12…13` | 2 | u16 | Code word / 구분값 | ? | `code` · 1 |
| `041E/22` | `+14` | 1 | u8 | Flag A / 표시 플래그 A | ? | `presentation_a` · 4 |
| `041E/22` | `+15` | 1 | u8 | Flag B / 표시 플래그 B | ? | `presentation_b` · 4 |
| `041E/22` | `+16…21` | 6 | — | Unparsed / 미판독 | ? | — |
| `042B/14` | `+0…3` | 4 | u32 | Actor reference / 개체 참조 | C | `actor` · 1 |
| `042B/14` | `+4` | 1 | u8 | Index / 인덱스 | V | `index` · 1 |
| `042B/14` | `+5` | 1 | u8 | Indexed bits / 인덱스별 비트 | V | `bits` · 1 |
| `042B/14` | `+6` | 1 | u8 | First mask / 첫 마스크 | V | `mask_a` · 1 |
| `042B/14` | `+7` | 1 | u8 | Second mask / 둘째 마스크 | V | `mask_b` · 1 |
| `042B/14` | `+8…13` | 6 | — | Unparsed / 미판독 | ? | — |
| `0430/14` | `+0…3` | 4 | u32 | Affected actor reference / 영향받는 개체 후보 | C | `victim_ref` · 1 |
| `0430/14` | `+4…7` | 4 | u32 | Source candidate / 출처 참조 후보 | C | `source_ref` · 1 |
| `0430/14` | `+8…13` | 6 | — | Unparsed / 미판독 | ? | — |
| `0431/6` | `+0…3` | 4 | u32 | Actor reference / 개체 참조 | C | `actor` · 1 |
| `0431/6` | `+4…5` | 2 | — | Unparsed / 미판독 | ? | — |
| `0434/14` | `+0…3` | 4 | u32 | Actor reference / 개체 참조 | C | `actor` · 1 |
| `0434/14` | `+4…7` | 4 | u32 | Requested change / 요청한 증감 | C | `requested_delta` · 1 |
| `0434/14` | `+8…13` | 6 | — | Unparsed / 미판독 | ? | — |

</details>

<details>
<summary><strong>Selectors and time inputs · 선택 번호·시간 입력</strong> (8)</summary>

| Form · 형식 | Offset · 위치 | Bytes · 크기 | Read · 해독 | Meaning · 의미 | V/C/? | Field · 모드 |
| --- | --- | --- | --- | --- | --- | --- |
| `0415/14` | `+0…3` | 4 | u32 | First reference / 첫 참조 | C | `first_ref` · 2 |
| `0415/14` | `+4…7` | 4 | u32 | Second reference / 둘째 참조 | C | `second_ref` · 2 |
| `0415/14` | `+8` | 1 | u8 | Selector byte / 선택 번호 | V | `ability_index` · 4 |
| `0415/14` | `+9…13` | 5 | — | Unparsed / 미판독 | ? | — |
| `0416/22` | `+0…3` | 4 | u32 | First reference / 첫 참조 | C | `first_ref` · 2 |
| `0416/22` | `+4…7` | 4 | f32 | Vector component 1 / 벡터 성분 1 | ? | `component_1` · 4 |
| `0416/22` | `+8…11` | 4 | f32 | Vector component 2 / 벡터 성분 2 | ? | `component_2` · 4 |
| `0416/22` | `+12…15` | 4 | f32 | Vector component 3 / 벡터 성분 3 | ? | `component_3` · 4 |
| `0416/22` | `+16` | 1 | u8 | Selector byte / 선택 번호 | V | `ability_index` · 4 |
| `0416/22` | `+17…21` | 5 | — | Unparsed / 미판독 | ? | — |
| `041A/14` | `+0…3` | 4 | u32 | First reference / 첫 참조 | C | `first_ref` · 2 |
| `041A/14` | `+4…7` | 4 | u32 | Prior slot / 기존 칸 후보 | C | `original_slot` · 4 |
| `041A/14` | `+8…11` | 4 | u32 | Replacement slot / 교체할 칸 후보 | C | `replacement_slot` · 4 |
| `041A/14` | `+12` | 1 | u8 | Override byte / 교체 제어값 | ? | `override_control` · 4 |
| `041A/14` | `+13` | 1 | — | Unparsed / 미판독 | ? | — |
| `041B/14` | `+0…3` | 4 | u32 | First reference / 첫 참조 | C | `first_ref` · 2 |
| `041B/14` | `+4…7` | 4 | u32 | Prior slot / 기존 칸 후보 | C | `original_slot` · 4 |
| `041B/14` | `+8…13` | 6 | — | Unparsed / 미판독 | ? | — |
| `0428/14` | `+0…3` | 4 | u32 | Actor reference / 개체 참조 | C | `actor` · 1 |
| `0428/14` | `+4…7` | 4 | u32 | Lookup key / 조회 키 | C | `lookup` · 1 |
| `0428/14` | `+8…11` | 4 | f32 | Numeric operand / 수치 피연산자 | V | `operand` · 1 |
| `0428/14` | `+12` | 1 | u8 | Mode byte / 모드 바이트 | V | `mode` · 1 |
| `0428/14` | `+13` | 1 | — | Unparsed / 미판독 | ? | — |
| `0429/14` | `+0…3` | 4 | u32 | Actor reference / 개체 참조 | C | `actor` · 1 |
| `0429/14` | `+4…7` | 4 | u32 | Slot index / 칸 번호 후보 | C | `slot` · 1 |
| `0429/14` | `+8…11` | 4 | u32 | Unsigned input / 부호 없는 입력 | V | `unsigned_operand` · 1 |
| `0429/14` | `+12` | 1 | u8 | Mode byte / 모드 바이트 | V | `mode` · 1 |
| `0429/14` | `+13` | 1 | — | Unparsed / 미판독 | ? | — |
| `043A/14` | `+0…3` | 4 | u32 | Actor reference / 개체 참조 | C | `actor` · 3 |
| `043A/14` | `+4…7` | 4 | u32 | Selector word / 선택 번호 | V | `selector` · 3 |
| `043A/14` | `+8…13` | 6 | — | Unparsed / 미판독 | ? | — |
| `048A/22` | `+0…3` | 4 | u32 | Actor reference / 개체 참조 | C | `actor` · 1 |
| `048A/22` | `+4…7` | 4 | u32 | Lookup key / 조회 키 | C | `lookup` · 1 |
| `048A/22` | `+8…11` | 4 | f32 | Numeric operand / 수치 피연산자 | V | `operand` · 1 |
| `048A/22` | `+12…15` | 4 | f32 | Configuration word / 설정값 후보 | C | `config` · 1 |
| `048A/22` | `+16` | 1 | u8 | Charge input / 충전 입력 후보 | C | `charge_input` · 1 |
| `048A/22` | `+17` | 1 | u8 | Creation input / 생성 입력 후보 | C | `creation_input` · 1 |
| `048A/22` | `+18…21` | 4 | — | Unparsed / 미판독 | ? | — |

</details>

<details>
<summary><strong>Status changes · 상태 변화</strong> (8)</summary>

| Form · 형식 | Offset · 위치 | Bytes · 크기 | Read · 해독 | Meaning · 의미 | V/C/? | Field · 모드 |
| --- | --- | --- | --- | --- | --- | --- |
| `043E/22` | `+0…3` | 4 | u32 | First reference / 첫 참조 | C | `first_ref` · 2 |
| `043E/22` | `+4…7` | 4 | u32 | Second reference / 둘째 참조 | C | `second_ref` · 2 |
| `043E/22` | `+8…9` | 2 | u16 | Raw timer bits / 시간 후보 비트 | ? | `timer_bits` · 5 |
| `043E/22` | `+10…13` | 4 | u32 | Status key / 상태 키 후보 | C | `status_key` · 2 |
| `043E/22` | `+14…15` | 2 | u16 | Type word / 유형값 | ? | `type_word` · 5 |
| `043E/22` | `+16…21` | 6 | — | Unparsed / 미판독 | ? | — |
| `043F/34` | `+0…3` | 4 | u32 | First reference / 첫 참조 | C | `first_ref` · 1 |
| `043F/34` | `+4…7` | 4 | u32 | Second reference / 둘째 참조 | C | `second_ref` · 1 |
| `043F/34` | `+8…9` | 2 | u16 | Raw timer bits / 시간 후보 비트 | ? | `timer_bits` · 5 |
| `043F/34` | `+10…13` | 4 | u32 | Status key / 상태 키 후보 | C | `status_key` · 2 |
| `043F/34` | `+14…15` | 2 | u16 | Type word / 유형값 | ? | `type_word` · 5 |
| `043F/34` | `+16…17` | 2 | u16 | Count word / 수량 후보 | C | `quantity_word` · 5 |
| `043F/34` | `+18…21` | 4 | f32 | Scalar at +18 / +18 수치 | ? | `operand_18` · 6 |
| `043F/34` | `+22…25` | 4 | f32 | Scalar at +22 / +22 수치 | ? | `operand_22` · 6 |
| `043F/34` | `+26…33` | 8 | — | Unparsed / 미판독 | ? | — |
| `043F/38` | `+0…3` | 4 | u32 | First reference / 첫 참조 | C | `first_ref` · 2 |
| `043F/38` | `+4…7` | 4 | u32 | Second reference / 둘째 참조 | C | `second_ref` · 2 |
| `043F/38` | `+8…9` | 2 | u16 | Raw timer bits / 시간 후보 비트 | ? | `timer_bits` · 5 |
| `043F/38` | `+10…13` | 4 | u32 | Status key / 상태 키 후보 | C | `status_key` · 2 |
| `043F/38` | `+14…15` | 2 | u16 | Type word / 유형값 | ? | `type_word` · 5 |
| `043F/38` | `+16…17` | 2 | u16 | Count word / 수량 후보 | C | `quantity_word` · 5 |
| `043F/38` | `+18…21` | 4 | f32 | Scalar at +18 / +18 수치 | ? | `operand_18` · 6 |
| `043F/38` | `+22…25` | 4 | f32 | Scalar at +22 / +22 수치 | ? | `operand_22` · 6 |
| `043F/38` | `+26…37` | 12 | — | Unparsed / 미판독 | ? | — |
| `0441/14` | `+0…3` | 4 | u32 | First reference / 첫 참조 | C | `first_ref` · 2 |
| `0441/14` | `+4…7` | 4 | u32 | Status key / 상태 키 후보 | C | `status_key` · 2 |
| `0441/14` | `+8…11` | 4 | f32 | Timer operand / 시간 입력 후보 | C | `timer_operand` · 5 |
| `0441/14` | `+12…13` | 2 | — | Unparsed / 미판독 | ? | — |
| `0443/14` | `+0…3` | 4 | u32 | First reference / 첫 참조 | C | `first_ref` · 2 |
| `0443/14` | `+4…7` | 4 | u32 | Status key / 상태 키 후보 | C | `status_key` · 2 |
| `0443/14` | `+8…11` | 4 | u32 | Count word / 수량 후보 | C | `quantity_word` · 5 |
| `0443/14` | `+12…13` | 2 | — | Unparsed / 미판독 | ? | — |
| `0445/14` | `+0…3` | 4 | u32 | First reference / 첫 참조 | C | `first_ref` · 2 |
| `0445/14` | `+4…7` | 4 | u32 | Status key / 상태 키 후보 | C | `status_key` · 2 |
| `0445/14` | `+8…11` | 4 | u32 | Marker / 표식값 | ? | `marker_word` · 5 |
| `0445/14` | `+12…13` | 2 | — | Unparsed / 미판독 | ? | — |
| `0446/14` | `+0…3` | 4 | u32 | First reference / 첫 참조 | C | `first_ref` · 5 |
| `0446/14` | `+4…7` | 4 | u32 | Status key / 상태 키 후보 | C | `status_key` · 5 |
| `0446/14` | `+8…11` | 4 | u32 | Marker / 표식값 | ? | `marker_word` · 5 |
| `0446/14` | `+12…13` | 2 | — | Unparsed / 미판독 | ? | — |
| `0447/14` | `+0…3` | 4 | u32 | First reference / 첫 참조 | C | `first_ref` · 5 |
| `0447/14` | `+4…7` | 4 | u32 | Status key / 상태 키 후보 | C | `status_key` · 5 |
| `0447/14` | `+8…11` | 4 | u32 | Subtraction input / 차감 입력 후보 | C | `subtract_word` · 5 |
| `0447/14` | `+12…13` | 2 | — | Unparsed / 미판독 | ? | — |

</details>

<details>
<summary><strong>Items · 아이템</strong> (8)</summary>

| Form · 형식 | Offset · 위치 | Bytes · 크기 | Read · 해독 | Meaning · 의미 | V/C/? | Field · 모드 |
| --- | --- | --- | --- | --- | --- | --- |
| `043D/12` | `+0…3` | 4 | u32 | Actor reference / 개체 참조 | C | `actor` · 1 |
| `043D/12` | `+4…7` | 4 | u32 | Definition key / 정의 키 | C | `definition` · 1 |
| `043D/12` | `+8…11` | 4 | u32 | Item instance reference / 아이템 개체 참조 | C | `instance` · 1 |
| `043D/14` | `+0…3` | 4 | u32 | Actor reference / 개체 참조 | C | `actor` · 1 |
| `043D/14` | `+4…7` | 4 | u32 | Definition key / 정의 키 | C | `definition` · 1 |
| `043D/14` | `+8…11` | 4 | u32 | Item instance reference / 아이템 개체 참조 | C | `instance` · 1 |
| `043D/14` | `+12…13` | 2 | — | Unparsed / 미판독 | ? | — |
| `0444/12` | `+0…3` | 4 | u32 | Actor reference / 개체 참조 | C | `actor` · 1 |
| `0444/12` | `+4…7` | 4 | u32 | Item instance reference / 아이템 개체 참조 | C | `instance` · 1 |
| `0444/12` | `+8…11` | 4 | u32 | Count word / 수량 후보 | C | `quantity_word` · 1 |
| `0448/6` | `+0…3` | 4 | u32 | Item instance reference / 아이템 개체 참조 | C | `instance` · 1 |
| `0448/6` | `+4…5` | 2 | — | Unparsed / 미판독 | ? | — |
| `044B/10` | `+0…3` | 4 | u32 | Actor reference / 개체 참조 | C | `actor` · 1 |
| `044B/10` | `+4…7` | 4 | u32 | Item instance reference / 아이템 개체 참조 | C | `instance` · 1 |
| `044B/10` | `+8…9` | 2 | — | Unparsed / 미판독 | ? | — |
| `044B/14` | `+0…3` | 4 | u32 | Actor reference / 개체 참조 | C | `actor` · 1 |
| `044B/14` | `+4…7` | 4 | u32 | Item instance reference / 아이템 개체 참조 | C | `instance` · 1 |
| `044B/14` | `+8…13` | 6 | — | Unparsed / 미판독 | ? | — |
| `044C/22` | `+0…3` | 4 | u32 | Actor reference / 개체 참조 | C | `actor` · 1 |
| `044C/22` | `+4…7` | 4 | u32 | Item instance reference / 아이템 개체 참조 | C | `instance` · 1 |
| `044C/22` | `+8…19` | 12 | — | Unparsed / 미판독 | ? | — |
| `044C/22` | `+20` | 1 | u8 | Mode byte / 모드 바이트 | V | `mode` · 1 |
| `044C/22` | `+21` | 1 | — | Unparsed / 미판독 | ? | — |
| `044D/14` | `+0…3` | 4 | u32 | Actor reference / 개체 참조 | C | `actor` · 1 |
| `044D/14` | `+4…7` | 4 | u32 | Item instance reference / 아이템 개체 참조 | C | `instance` · 1 |
| `044D/14` | `+8…13` | 6 | — | Unparsed / 미판독 | ? | — |

</details>

<a id="other"></a>

## Other layouts · 별도 형식

The [historical width list](../analysis/record_reference.json) covers 85 opcodes and 93 observed opcode/length pairs. The inspector has fields for 54 of these pairs. Three additional inspector layouts (`043D/12`, `0444/12`, `044B/10`) were absent from that list. The remaining 39 historical pairs lack typed fields in this inspector. Some have narrow readers elsewhere.

[기존 길이 목록](../analysis/record_reference.json)에는 85개 코드와 93개 관측 형식이 있습니다. 탐색기 필드가 있는 형식과의 교집합은 54개입니다. `043D/12`, `0444/12`, `044B/10`은 당시 목록 밖의 세 형식입니다. 다음 39개는 이 탐색기에 지정된 필드가 없습니다. 일부는 별도 판독기에서 특정 부분만 읽습니다. 이 분류로 게임 의미의 전체 해독률을 산정할 수 없습니다.

| Form · 형식 | Offset · 위치 | Bytes · 크기 | State | Notes · 비고 |
| --- | --- | --- | --- | --- |
| `03E8/70` | `+0…69` | 70 | ? | No typed fields / 지정 필드 없음 |
| `03E9/101` | `+0…100` | 101 | ? | No typed fields / 지정 필드 없음 |
| `03ED/78` | `+0…77` | 78 | ? | No typed fields / 지정 필드 없음 |
| `03EF/6` | `+0…5` | 6 | ? | No typed fields / 지정 필드 없음 |
| `0401/22` | `+0…21` | 22 | ? | No typed fields / 지정 필드 없음 |
| `0402/22` | `+0…21` | 22 | ? | No typed fields / 지정 필드 없음 |
| `0404/22` | `+0…21` | 22 | ? | No typed fields / 지정 필드 없음 |
| `0406/38` | `+0…37` | 38 | ? | No typed fields / 지정 필드 없음 |
| `0407/22` | `+0…21` | 22 | ? | No typed fields / 지정 필드 없음 |
| `0414/6` | `+0…5` | 6 | ? | No typed fields / 지정 필드 없음 |
| `041F/14` | `+0…13` | 14 | ? | No typed fields / 지정 필드 없음 |
| `0421/25` | `+0…24` | 25 | ? | No typed fields / 지정 필드 없음 |
| `0421/30` | `+0…29` | 30 | ? | No typed fields / 지정 필드 없음 |
| `0422/24` | `+0…23` | 24 | ? | No typed fields / 지정 필드 없음 |
| `0422/30` | `+0…29` | 30 | ? | No typed fields / 지정 필드 없음 |
| `0423/6` | `+0…5` | 6 | ? | No typed fields / 지정 필드 없음 |
| `042F/6` | `+0…5` | 6 | ? | No typed fields / 지정 필드 없음 |
| `0438/6` | `+0…5` | 6 | ? | No typed fields / 지정 필드 없음 |
| `0440/14` | `+0…13` | 14 | ? | No typed fields / 지정 필드 없음 |
| `0449/14` | `+0…13` | 14 | ? | Separate +0…7 inputs / 요청 인자 별도 판독 |
| `044A/22` | `+0…21` | 22 | ? | Separate +0…15 prefix / 앞 16바이트 별도 판독 |
| `044F/22` | `+0…21` | 22 | ? | No typed fields / 지정 필드 없음 |
| `0452/6` | `+0…5` | 6 | ? | No typed fields / 지정 필드 없음 |
| `0458/6` | `+0…5` | 6 | ? | No typed fields / 지정 필드 없음 |
| `045C/102` | `+0…101` | 102 | ? | No typed fields / 지정 필드 없음 |
| `046D/6` | `+0…5` | 6 | ? | No typed fields / 지정 필드 없음 |
| `046E/6` | `+0…5` | 6 | ? | No typed fields / 지정 필드 없음 |
| `0470/1` | `+0` | 1 | ? | No typed fields / 지정 필드 없음 |
| `0470/6` | `+0…5` | 6 | ? | No typed fields / 지정 필드 없음 |
| `0471/6` | `+0…5` | 6 | ? | No typed fields / 지정 필드 없음 |
| `0478/14` | `+0…13` | 14 | ? | No typed fields / 지정 필드 없음 |
| `0481/6` | `+0…5` | 6 | ? | No typed fields / 지정 필드 없음 |
| `0484/6` | `+0…5` | 6 | ? | No typed fields / 지정 필드 없음 |
| `0485/6` | `+0…5` | 6 | ? | No typed fields / 지정 필드 없음 |
| `0488/6` | `+0…5` | 6 | ? | No typed fields / 지정 필드 없음 |
| `048B/30` | `+0…29` | 30 | ? | No typed fields / 지정 필드 없음 |
| `048C/14` | `+0…13` | 14 | ? | Optional compact tags / 선택적 축약 태그 검사 |
| `048D/1614` | `+0…1613` | 1614 | ? | No typed fields / 지정 필드 없음 |
| `048F/6` | `+0…5` | 6 | ? | Separate +0 byte, role open / 첫 바이트 의미 미확정 |

[Other field reader / 별도 필드 판독기](../analysis/native_event_fields.py) · [Compact reference checks / 축약 참조 대조](RECORD_PLAYBACK.md) · [Research dictionary / 기능별 연구 사전](re_dictionary/INDEX.ko.md)

## Cross-record checks · 행 사이의 관계

These checks compare stored rows. They do not change the [inspector schema](#layouts) or add [screen observations](#evidence).
A group is a run of equal record times in one section. “Immediate” means one physical row later. Arrows between codes indicate order only. Arrows between scores compare methods on the same cases.
Follow the same registration until removal. Stop at gaps and conflicting registrations. Byte ranges describe comparisons. Leading zeros alone cannot establish field widths.

아래는 저장된 행을 서로 대조한 결과입니다. [탐색기 필드](#layouts)와 [화면 검증](#evidence)의 분모는 그대로입니다.
본문 시작이 +0입니다. 같은 섹션에서 같은 기록 시각이 이어지면 한 묶음입니다. 직후는 물리 순번 하나 뒤입니다. 코드 사이의 화살표는 기록 순서, 점수 사이의 화살표는 같은 표본에서의 방법 비교를 뜻합니다.
참조는 등록이 유지되는 동안만 연결합니다. 제거·공백·등록 충돌이 생기면 중단합니다. 비교한 바이트 범위에서 앞자리가 늘 0이면 필드 폭까지 확정할 수 없습니다.

**Observed bytes and conditional hypotheses · 관측한 바이트와 조건부 가설**

| Form · 형식 | Observed structure · 구조 확인 | Working hypothesis · 조건부 가설 | Meaning · 의미 미확정 |
| --- | --- | --- | --- |
| `0478/14` · `042C/6` | `+0…3` key, `+4…7` f32 10 or 20, `+8 = 02`, `+9…13` zero / 반복 양수 형식 | Definitions 349–354. On repeats with a prior `042C` expect `042C +4…5 = 00 03`, otherwise `0478 +4…7` all zero with `+8 = 00` or `03`. / 반복 양수에서 앞선 042C 유무로 분기 | `?` timer vs mode constant / 시간값과 모드 상수 구별 불가 |
| `043E/22` → `0440/14` | `043E +14…15` = `00 CE` → `+4…5 = 00 08`, `03 26` → `00 0D`. Same `+0…3` and `0440 +6…13 = FF FF FF FF 00 00 00 00` / 첫 참조·꼬리 대조 | Expect an immediate match only on the first input per group, registration and type. / 같은 묶음·등록·유형의 첫 입력 직후만 일치 예상 | `?` effect or cooldown / 효과·쿨다운 |
| `0440/14` · `00 07` | `+4…5 = 00 07`, `+0…3` vs an earlier `03F3 +8…11` / 앞선 명단 키 | Aggregate intersection before `0452`, no adjacency rule. / 경계 앞 집계의 교집합만 확인 | `?` acting player / 실제 행동 주체 |
| `0421/30` → `0421/25` | `+4,+8` vs `03F2 +112,+8`. `+12,+16` = (5.5, −1) for 272 or (7, −1) for 377 / 정의별 참조·수치 | Compare `+0…19` of an open key at the next header. / 열린 키의 앞 20바이트만 비교 | `?` units or visible area / 단위·표시 영역 |
| `0422/30` → `0422/24` | `+4` matches new `03F2 +8`. Compare `+8…15` and `+16…23` to each registration’s `+12,+20` in order / 이전·새 등록 순 | For 433, check the pair within 1 s of record time and the open prefix `+0…23` at the next header. / 1초 내 수치 쌍과 다음 경계의 미종료 키를 구별 | `?` coordinates or effect / 좌표·효과 |
| `0423/6` vs `040B/6` | `0423 +0…3` matches a `0421/0422` key. `040B +0…3` uses a registration reference. / 종료 키와 개체 참조 분리 | For 377, an earlier matching `0445 +0…3` in the group predicts a same-group `040B`, otherwise one within the next second in a later group. / 0423보다 앞선 표식만 사용 | `?` visible disappearance / 화면 소멸 |
| `03FA/22` → `0415/14` | Stop at the first `0415` or `0416/22` with matching `+0…3`. Compare `+4…7` only on `0415`. / 같은 섹션의 두 등록 수명 안에서 둘째 참조 대조 | Use two distinct registered keys in one section. Withhold ambiguous responses. / 같은 시각과 뒤 시각을 분리 | `?` attack or target / 공격·대상 |
| Definitions · 정의 493/494 | `043D +4…7` = 493/494. Immediately after `044C/22`, `043E +14…15` = 283/284 respectively / 두 참조가 같은 직후 043E의 유형값 | Match `044C +0…7` to later `044B +0…7` in-group, split by `044C +20`. / 보유(02)와 가득 참(00)을 분리 | `?` purchase, use or owner / 구매·사용·소유자 |
| Initial value · 최초 수치 | `0443/14 +8…11` immediately after `043E`, then `043F/34 +16…17` / 같은 등록·종류·상태 키 | Keep the same registration, type and status key. Compare the initial value with a later level candidate at the first disagreement. / 두 후보가 처음 갈린 헤더에서 대조 | `?` level effect / 레벨 효과 |
| Later values · 후속 수치 | `041C/22 +8…11` f32, `+12` index / 수치·인덱스 | For matching keys, use initial `0443` value q and four-row blocks A, B, C. Test −qC then −B at the first eight-row response. / 같은 키의 최초 12행과 첫 후속 8행을 대조 | `?` stat change or expiry / 능력치 변화·효과 종료 |

**Evidence by unit · 단위별 검산**

D, E and R denote development, fixed evaluation and related or sensitivity recordings. Counts are matches per comparison unless marked otherwise. The studies reuse recordings.
D는 개발, E는 고정 검증, R은 관련·민감도 녹화입니다. 따로 밝힌 경우 외에는 일치 수/비교 수입니다. 행을 경기로 세거나 연구끼리 합산하지 않습니다.

Recordings · 배정 녹화 수(D/E/R)　`0478`, `043E` → `0440`, `0421–0423` 4/8/4 · tag 7 4/8/— · `03FA` 9/5/4 · 493/494 3/9/4 · later values / 후속 수치 4/6/4.

| Check · 대조 | D | E | R | Limits and next observation · 반례와 다음 관측 |
| --- | ---: | ---: | ---: | --- |
| `0478` repeats, format and lag / 반복 형식·기록 시차 ±0.5 s | 393/393 | 449/690 → 686/690 | 329/329 | E withheld 9/699, early 3, missing 1. First positives had immediate `042C 00 00` in 93/95. / 3대3 반복은 한 녹화 93/93. 최초 양수는 별도. 중간 행과 예상 시점의 미니맵 대조 |
| `043E` → `0440` tags 8/13, presence or absence / 직후 유무 | 253/254 | 140/152 → 145/152 | 59/59 | E +6, −1. Interval control 146/152. Only six 5v5 recordings contributed. / 3대3 보류. 같은 시각의 두 번째 일치 행도 보존하고 겹친 표시를 확인 |
| `0440` tag 7, roster overlap count / 명단 교집합 건수 | 230 | 517 | — | E bounds 401–517 → 517. 255–372 immediately followed `043E` in-group. / 집계상 최소 145건은 직전 043E 없음. 3대3 한 녹화는 19/31만 인접. 직전 코드·참조 교차표와 표시 주체 확인 필요 |
| `0421` and `0422` long rows / 긴 행 수, 각각 | 68 · 70 | 90 · 54 | 5 · 24 | E `0421` values 90/90, same group 89/90. Open prefixes 22/22 each. `0421 +20…23` changed 22/22. / 값과 시각 분리. 다음 경계 전후의 같은 대상을 확인 |
| `0422` expected sets per registration / 등록별 예상 집합 | 168/168 | 130/130 | 57/57 | Only one E recording. 54 present, 220 absent pairs. Swapping the two pairs of values matched 0/54. / 검증 녹화 1개. 여러 쌍이 보이는 장면과 비출현 대조 필요 |
| `0423` → `040B`, definition 377 / 제거 구간 | 23/23 | 13/32 → 31/32 | 5/5 | One same-group removal lacked the earlier marker. / 표식 없는 동시각 제거 1건. 연결 표시와 개체가 따로 사라지는지 확인 |
| `03FA` → `0415`, same group / 같은 묶음 | 24,554/24,554 | 10,859/10,861 | 10,453/10,453 | Both E exceptions changed reference. / 두 반례 유지. 같은 화면에서 선택 표시와 수신 대상을 독립 판독 |
| `03FA` → `0415`, later group / 뒤 묶음 | 3,836/3,871 | 1,615/1,634 | 1,926/1,930 | E withheld 928 of 13,423 inputs across both paths. / 뒤의 일치로 앞선 불일치를 고치지 않음 |
| 493/494 · immediate `0443` observed / 직후 수치 관측률 | 28/31 | 86/91 | 44/50 | E had matching `044B` rows in 40/40 mode 2 and 0/51 mode 0 cases. / 보유 40건, 가득 참 51건. 직후 수치 누락 5건. 전체 칸·수량·상태 아이콘 대조 |
| 493/494 · initial value at first divergence / 최초 갈림 | 6/6 | 28/28 | 19/19 | E had 58 more with no distinction. / 58건은 판별 불가. 레벨 표시와 상태 아이콘을 함께 확인 |
| 493/494 · later groups observed / 후속 묶음 관측률 | 34/44 | 29/50 | 29/44 | E had 21 incomplete windows. Initial model within one f32 step 29/29, bit-exact 4/29. Timing 150 ±0.25 s matched 26/29. / 5대5만 검증. 레벨 전환 전후의 수치와 아이콘 종료를 따로 확인 |

The three baselines ignore `042C +4`, always predict an immediate `0440`, or use definition 377 without the `0445` marker. For `0478`, take the first same-key `0478` or `042C` after skipping `042C` rows with nonzero `+4`. Only cross a section if the next `03F2/122` header preserves `+0…7`, `+112…115` and `+121`. A mode-specific constant tied the 10/20 s hypothesis.
Before `0452`, tags 8/13 accounted for 140 of 775 rows. Of those 140, 116 matched only the first input reference, and 24 could match either. The 152 predictions include absent responses. A malformed immediate `0440` fails both predictions.
For `0422`, test earlier live registrations with matching definition and `+112`. Require a two-value difference norm ≤ 8.00001 and no `0445` for the earlier registration before the new one. A later marker in the same group is unavailable at prediction time.
Subtracting tags 8/13 leaves `775 − 140 = 635` rows and `659 − 24 = 635` roster references. Removing the 118 other tags implies 517 roster references for tag 7. This counts rows by deduction. It gives no prediction score. For visual checks, use continuous 1× playback, controls and separate clocks. Withhold occluded or ambiguous events.

비교 기준은 차례로 `042C +4`를 무시하는 방법, 직후에 항상 `0440`이 온다고 보는 방법, `0445` 표식 없이 정의 377만 보는 방법입니다. `0478`은 같은 키의 0478 또는 +4가 0인 042C 중 첫 행만 채점했습니다. 다음 섹션 첫 묶음의 `03F2/122`에서 `+0…7`, `+112…115`, `+121`이 유지될 때만 연결합니다. 입력값을 기록 초로 본 결과와 모드별 상수가 동률입니다.
태그 8·13은 0452 앞 0440의 775건 중 140건입니다. 116건은 첫 참조만 맞았고 24건은 두 참조가 같았습니다. 예측 분모 152건에는 후속 행이 없는 입력도 포함됩니다. 직후 0440의 형식이 다르면 유무 예측 모두 실패입니다.
`0422`는 정의와 `+112`가 같은 앞선 유효 등록 중 두 수치 차이의 크기가 8.00001 이하이고 새 등록 전까지 `0445`가 없을 때만 예상했습니다. 같은 시각이어도 뒤의 표식을 미리 쓰지 않습니다.
태그 8·13을 빼면 전체 `775 − 140 = 635`건, 명단 참조 `659 − 24 = 635`건이 남습니다. 나머지 태그 118건을 빼서 얻은 517건은 태그 7의 명단 참조 건수입니다. 예측 정확도는 산출하지 않았습니다. 개별 행의 대응과 실제 의미는 미확정입니다. 화면은 1배속 연속 재생에서 대조 구간과 각 시계를 따로 기록하고, 가려지거나 여러 후보가 겹치면 보류합니다.

<a id="tools"></a>

## Tools and next steps · 실행과 추가 안내

Use the root installation instructions first. For the installed commands, keep all numbered parts together, pass the first part, and choose a new output path.
먼저 [설치 안내](../../README.ko.md#설치하고-점수판-열기)를 따르세요. 설치판 명령에는 같은 폴더에 모은 번호 조각의 첫 파일과 새 출력 경로를 지정합니다.

| Goal · 목적 | Entry point · 실행 | More · 관련 문서 |
| --- | --- | --- |
| Step through rows / 한 행씩 확인 | `vgr-viewer match.0.vgr --verify -o review.html` | [2D viewer / 뷰어](REPLAY_VIEWER.md) · [Row cursor / 기록 커서](RECORD_PLAYBACK.md) |
| Compare player fields / 선수 값 대조 | `vgr match.0.vgr`, `vgr-web` | [Scoreboard / 점수판](LOCAL_SCOREBOARD.md) · [Time / 시점](PLAYER_STATE_TIME_QUERY.md) · [Timeline / 변화](MATCH_TIMELINE.md) |
| Inspect byte ranges / 바이트 구간 확인 | `python -m vg.decoder_v2.inspect_records match.0.vgr --transition-evidence --format summary` | [Inspector / 탐색기](RECORD_INSPECTOR.md) · [Fields / 필드](RECORD_FIELD_EVIDENCE.md) |
| Verify changes / 변화 검산 | `python -m vg.decoder_v2.record_playback match.0.vgr --compact-refs --indexed-state --verify` | [Registration / 등록](SPAWN_LINKS.md) · [Progression / 성장](PROGRESSION_EVIDENCE.md) · [Combat / 전투](COMBAT_EVIDENCE.md) |
| Batch and compare / 일괄 처리와 비교 | `vgr-batch`, `vgr-index`, `vgr-compare`, `vgr-review` with `--help` | [Commands / 명령 안내](PRODUCT_RELIABILITY.md) · [Support matrix / 지원 범위](decoder_v2/README.md) |
| Search locally / 로컬 검색 | `python -m vg.decoder_v2.match_history --help`, `python -m vg.decoder_v2.history_db --help` | [Match history / 전적](MATCH_HISTORY.md) · [SQLite / 저장소](HISTORY_STORE.md) · [Heroes / 영웅](HERO_OBSERVATIONS.md) |

**Source checkout only / 소스 전용** · Run from the repository root. The first command makes a synthetic example with no recording. The second compares resource-2 values using an authorized recording.
저장소 루트에서 실행하세요. 첫 명령은 녹화 없이 합성 예제를 만듭니다. 둘째 명령은 허가받은 녹화에서 자원 2의 수치를 대조합니다.

```sh
python -B -m tests.viewer_example demo.html
python -B -m vg.analysis.debit_probe match.0.vgr
```

In the synthetic example, step twice from row 4 to row 6. The same timestamp contains the consecutive writes 4 and 5. This reproduces the README image. Compare [screens](FINAL_SCREEN_COMPARISON.md) only at independently matched boundaries. Keep reports private, even when names are omitted.

합성 예제의 4행에서 다음 행으로 두 번 이동하면 README의 6행 화면을 재현합니다. 같은 시각에 4와 5가 순서대로 기록됩니다. [화면 대조](FINAL_SCREEN_COMPARISON.md)는 독립적으로 맞춘 기록 경계에서만 수행하세요. 표시명이 없는 보고서도 개인용으로 보관하세요.

## Optional 0421 comparison · 선택형 0421 대조

[compare_0421](../analysis/prefix_0421.py) checks one zero-based record in an existing `AuditedFrames` prefix.
This source-only query leaves the inspector tables above unchanged. Its result is local numerical agreement.
[등록 비교](SPAWN_LINKS.md)의 기준을 참고해 이미 검사한 `AuditedFrames`에서 행 하나를 0부터 센 순번으로 대조합니다.
기본 탐색기 표와 점수판은 그대로입니다. `match`는 해당 구간의 수치 일치만 뜻합니다.

| Offset · 오프셋 | Hex bytes · HEX 바이트 | Decoded value · 해독값 | Meaning · 의미 | Notes · 비고 |
| --- | --- | --- | --- | --- |
| `0421/30 +0…3` | `xx × 4` | BE u32 | C · comparison key / 비교 키 | A prior close or collision blocks reuse / 앞선 키 종료·충돌 시 보류 |
| `+4…7`, `+8…11` | `xx × 4` each / 각각 | BE u32 × 2 | C · reference words / 참조 수치 | Compare earlier `03F2/126 +112`, `+8` in order / 앞선 등록의 두 워드와 순서대로 비교 |
| `+12…19` | `40 B0 00 00 BF 80 00 00` | BE f32 (5.5, −1) | C · definition 272 / 정의 272 대조 | Require registration `+0` and both references / 등록 정의와 참조 둘 모두 필요 |
| `+12…19` | `40 E0 00 00 BF 80 00 00` | BE f32 (7, −1) | C · definition 377 / 정의 377 대조 | Only `+13` differs here. Check all eight bytes / 차이는 한 바이트지만 8바이트 전체 검사 |
| `0421/25 +0…19` | `xx × 20` | byte copy / 바이트 대조 | C · prefix / 접두부 | Previous long row to next section's first group only / 직전 섹션 긴 행과 다음 첫 그룹만 대조 |
| `+20…23` | `xx × 4` | equality flag / 동일 여부 | ? | Compare separately. Remaining tails unknown / 별도 비교. 나머지 꼬리도 미확정 |

A repeated 20-byte prefix can have a different next word. The first differing byte in `+20…23` is unresolved.
Only the two listed patterns are covered. A different valid code can disagree with the prior registration.
Missing, reused or interrupted evidence stays withheld. A different timestamp alone does not break a link.
The numbers do not establish units, ownership, activation or cooldown. Those meanings remain `?`.

앞 20바이트가 같아도 다음 네 바이트는 다를 수 있습니다. `+20…23` 중 어디부터 달라지는지는 미확정입니다.
두 패턴만 지원합니다. 다른 유효 코드가 앞선 등록과 다르면 충돌이며 누락·재사용·단절은 보류합니다.
기록 시각이 달라진 사실만으로 연결을 끊지 않습니다. 단위·소유자·사용·쿨다운은 모두 `?`입니다.

```python
from vg.analysis.prefix_0421 import compare_0421
from vg.core.native_query import AuditedFrames

def check_record(sections, ordinal):
    return compare_0421(AuditedFrames(tuple(sections)), ordinal)
```

Run the [synthetic checks / 합성 검사](../../tests/test_prefix_0421.py) from the source root with
`python -B -m unittest discover -s tests -p test_prefix_0421.py`.
