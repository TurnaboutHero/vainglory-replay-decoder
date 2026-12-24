# 오프라인 전적 검색

한 폴더에 있는 경기들을 한 번에 열고 선수 표시명에서 해당 경기의 기록으로 이동합니다.
Python 표준 라이브러리와 브라우저만 사용합니다. 계정 조회, 통신, 서비스 설치는 필요하지 않습니다.
표시명을 빼도 자세한 경기 수치는 개인을 드러낼 수 있습니다. 생성한 파일은 개인 보관용으로 관리하세요.

여러 번에 나눠 보관하거나 같은 녹화본을 다시 가져오려면 [로컬 전적 DB](HISTORY_STORE.md)를 이용하세요.
새 원본을 읽지 않고 같은 검색 화면과 상세 분석을 만들 수 있습니다.

## 처음 열기

저장소 루트에서 실행합니다. 원본 폴더에는 경기별로 첫 조각과 같은 이름의 나머지 조각을 함께 두세요.
결과는 원본과 분리된 기존 출력 폴더에 저장합니다.

```sh
python -X utf8 -B -m vg.decoder_v2.match_history "replays" -o "reports/history.html"
python -X utf8 -B -m vg.decoder_v2.match_history "replays" --private-names -o "reports/private.html"
python -X utf8 -B -m vg.decoder_v2.match_history "replays" --private-names --format zip -o "reports/private.zip"
```

- 기본값은 경기 안에서만 쓰는 P1, P2 등의 번호입니다. 표시명이 필요할 때만 `--private-names`를 추가합니다. 판독이 불확실하거나 제어 문자가 섞인 이름은 번호로 표시합니다.
- 단독 HTML은 검색에 필요한 정보와 경기별 분석을 담습니다. 분석을 누르면 해당 경기만 풀어 무결성을 확인하고 격리된 창에서 엽니다. 최신 브라우저의 gzip 압축 해제와 Web Crypto 지원이 필요합니다.
- ZIP은 먼저 전체를 풀고 `index.html`을 여세요. 분석은 `matches/` 아래의 로컬 파일로 새 탭에서 열립니다. JSON과 체크섬도 ZIP에 들어갑니다. 체크섬은 파일 간 일관성을 검사하며 제공자의 신원이나 경기 결과를 인증하지 않습니다.
- 이름, HTML 또는 ZIP 출력에는 `-o`가 필요합니다. 동시에 여러 입력 폴더나 특정 `.0.vgr` 경로를 넘겨도 됩니다. 출력 파일은 기존의 입력 보호 및 원자적 교체 절차를 따릅니다.

## 검색에서 분석으로

1. 전체, 3v3, 5v5 중 하나를 고르고 관측 단계와 승리 진영 근거를 필터링합니다. `/` 키로 검색창으로 이동할 수 있습니다. 한 글자부터 유니코드 NFKC 정규화, 영문 소문자화, 연속 공백 정리 후 문자 그대로 부분 일치시킵니다.
2. 검색창에서 Enter로 첫 경기를 열거나 아래 화살표로 목록을 탐색하세요. 경기 사이를 위아래 화살표와 Home, End로 이동합니다. 좁은 화면에서는 경기 목록과 상세가 차례로 보입니다. 목록 버튼 또는 Escape로 돌아갑니다.
3. 같은 이름이 여럿이면 각 팀과 선수 번호, K/D/A를 따로 보여 줍니다. 이름 변경이나 동명이인을 계정별로 연결하지 않습니다. P 번호도 경기를 넘어 지속되지 않습니다.
4. 선수 행을 선택하면 보유 아이템명, 수량, 화면 대조 항목이 펼쳐집니다. 아이콘은 식별을 돕는 일반 그림입니다. 누적 골드는 기록의 자원 7입니다. 화면에 축약된 금액이나 현재 소비 가능한 골드와 값이 다를 수 있습니다.
5. 관측 시점, 성장 구간, 보유 변화 중 하나를 고른 뒤 타임라인, 경기 흐름, 선수 성장 또는 빌드를 엽니다. 네 화면은 같은 경기의 같은 선수와 tick을 사용합니다. 분석 시점을 바꿔도 원래 명단의 관측 수치는 그대로 유지합니다.

## 관측 범위

기본 입력에서는 유효한 단일 종료 요청이 있는 기록의 마지막 시점을 보여 줍니다.
기록 끝으로 승리 진영이나 실제 종료 시간을 판정하지 않습니다.
기존 [경기 비교](COMPARE_MATCHES.md)의 대조 자료가 있으면 두 옵션을 함께 사용하세요.

```sh
python -X utf8 -B -m vg.decoder_v2.match_history "replays" --observations "review/labels.json" --screens "review/screens" --private-names -o "reports/reviewed.html"
```

- 관측 자료 형식은 `vg.comparison-observations.v1`입니다. 리플레이 범위와 화면 해시, 명단별 대조 수치의 일치 여부를 확인합니다. 이미지를 자동 판독하지 않습니다. 독립 관측과 진영 근거를 준비하는 책임은 기록 제공자에게 있습니다.
- 중간 화면은 요청한 경기 시각에 해당하는 마지막 유효 tick에서 자릅니다. 이후의 이벤트와 종료 요청은 분석에서 제외합니다. 공백을 가로질러 값을 이어 붙이거나 앞으로 보간하지 않습니다.
- 최종 화면과 신뢰할 수 있는 진영 연결이 있는 경우에만 화면 승리 팀을 표시합니다. 킬 격차로 승패를 판단하지 않습니다. 서버 결과, 실제 경기 날짜, 패치, 정확한 종료 시각은 모두 미확정입니다. 가져온 시각을 경기 날짜로 쓰지 않습니다.
- 중복과 제외는 기존 비교 명령과 같은 규칙입니다. 동일 조각 묶음, 관측 열의 보수적 일치, 동일 화면 또는 문서화된 동일 경기 참조는 중복일 수 있습니다. 정보가 부족해 서로 다른 경기를 구별할 수 없는 경우가 있습니다. 충돌하는 표기는 보류하며 각각의 사유는 입력 내역에서 확인할 수 있습니다.
- —는 미확정이고 0은 실제 관측한 0입니다. 일부 항목이 비어 있으면 팀 합계도 보류합니다. 아이템 목록은 보유 관측입니다. 보유 변화만으로 구매, 판매, 사용, 슬롯 순서를 단정할 수 없습니다.

## 로컬 JSON 교체

```sh
python -X utf8 -B -m vg.decoder_v2.match_history "replays" --format json -o "reports/history.json"
python -X utf8 -B -m vg.decoder_v2.match_history --from-index "reports/history.json" -o "reports/list.html"
```

이름이 포함된 개인용 JSON은 생성 시와 다시 열 때 모두 `--private-names`를 추가하세요.
교체한 JSON만으로도 검색과 상세는 동작합니다. 원본이 없으므로 화면 근거를 재확인하거나 외부 링크를 열지 않습니다.
Python에서는 `history_contract.validate_index(data)`와 `history_export.render_index(data)`를 사용합니다.

| v1 필드 | 의미 |
| --- | --- |
| `schema_version`, `name_mode` | `decoder_v2.match_history.v1` 및 `aliases`, `private`, `synthetic` |
| `inputs`, `counts` | 입력 순서와 포함·일부 누락·중복·제외 상태 및 사유. 일부 누락은 포함 수의 부분집합 |
| `games[].id`, `players[].key` | 이 내보내기 안의 경기 번호와 해당 경기 안의 선수 번호. 두 값을 함께 사용 |
| `size`, `stage`, `clock`, `gaps` | 팀 인원, `final`·`mid`·`recorded`, 시각 매핑 상태, 5초 초과 공백 수 |
| `at`, `requested_game_time` | 실제 적용한 tick과 기록 초·추정 경기 초. 중간 화면 요청 초는 별도 보관 |
| `metrics`, `screen_fields` | 선수·팀의 킬, 데스, 어시스트, CS, 누적 골드, 보유 칸 수. 대조된 유효 필드만 나열. 팀 목록은 전원 대조된 필드 |
| `display_name`, `hero`, `items`, `item_state` | 근거가 있는 표시명·영웅·아이템과 관측 상태. 같은 종류의 여러 보유 건은 각각의 수량을 유지. 빈 배열은 관측한 빈 가방, null은 미확정 |
| `moments` | 선수별 이동 가능한 tick과 사유, 최신순. 각 항목에 기록 초와 추정 경기 초를 별도로 제공 |
| `screen_winner_team`, `screen_winner_basis` | 진영이 문서화된 결과 화면만 허용. 실제 승자와 서버 판정 필드는 별도로 null 유지 |

검증기는 지원하지 않는 버전, 추가 필드, 중복 키, 잘못된 참조 및 합계, 근거 없는 승리 필드를 거부합니다.
형식 검사는 외부 데이터의 진위를 보증하지 않습니다. 신뢰할 수 있는 로컬 파일만 여세요.

## 합성 테스트

```sh
python -X utf8 -B -m unittest discover -s tests -p 'test_history*.py'
node tests/history_browser.cjs
```

브라우저 검사는 선택 사항입니다. Playwright와 Chromium이 있는 환경에서 실행합니다.
필요한 경우 `PYTHON`, `CHROMIUM_PATH`로 실행 파일을 지정합니다. 합성 기록만 생성하고 오프라인 모드에서 동작합니다.
