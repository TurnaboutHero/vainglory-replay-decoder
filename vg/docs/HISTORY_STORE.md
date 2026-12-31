# 로컬 전적 DB

여러 번에 걸쳐 완료된 녹화본을 추가하고, 원본을 다시 읽지 않고도
[전적 검색과 상세 분석](MATCH_HISTORY.md)을 만듭니다. 모든 작업은 로컬에서 실행됩니다.
Python 3.12 또는 3.13과 STRICT 테이블을 지원하는 SQLite 3.37 이상을 사용하세요.

[영웅별 관측 통계와 보유 조합](HERO_OBSERVATIONS.md)은 같은 DB를 읽고 시점별 보유와 성장 근거를 비교합니다.

## 내보낸 한 경기 복구하기

설치 후 `vgr-history recover --help`로 옵션을 확인하세요. 저장소에서는
`vgr-history` 대신 `python -m vg.decoder_v2.history_db`를 쓸 수 있습니다.

압축을 풀어 한 경기의 `.0.vgr`부터 번호가 이어지는 파일만 `inbox`에 두세요.
한 경기의 `.0.vgr` 경로를 직접 지정해도 됩니다. 원본을 섞거나 번호를 바꾸지 마세요.
파일을 직접 지정한 경우에도 그 파일이 있는 폴더와 하위 폴더에는 사본·DB·HTML을 저장할 수 없습니다.
`inbox` 밖에 개인 폴더 `private`을 먼저 만드세요. `--spool`에는 원본 조각 사본이
그대로 남으므로 다른 파일이 없는 전용 위치를 쓰세요. 이 명령은 이미 가지고 있는
일반 파일만 읽습니다. 공식 모바일 내보내기 지원 여부는 확인되지 않았습니다.

- **독립적인 기준이 있을 때** 해당 녹화의 신뢰할 수 있는 별도 `snapshot.json`에서
  `source_scope`를 확인해 아래 `TRUSTED_SCOPE`에 지정하세요. 검사할 폴더에서 새로 만든
  값이나 `--spool`의 자체 체크섬을 기준으로 쓰지 마세요. 값이 다르면 원본부터 다시 대조하세요.
- **기준이 없을 때** 별도로 보관한 원래 내보내기 한 건과 각 파일을 직접 대조할 수 있을 때만
  아래 마지막 옵션과 값을 `--reviewed-export`로 바꾸세요. 같은 이름·명단·시계만으로 판단하면
  안 됩니다. 출처가 불분명하면 파일을 분리해 보관하세요. 어느 쪽도 선택하지 않으면
  `source_review_required`로 중단하며 사본·DB·보고서를 만들지 않습니다.

```sh
vgr-history recover inbox --db private/history.sqlite3 --spool private/copies -o private/report.html --expected-source-scope "$TRUSTED_SCOPE"
```

생성된 `private/report.html`을 로컬에서 열고 **입력 내역**을 확인하세요.
터미널의 `recording`은 이번 입력, `counts`는 DB 전체입니다. `ordered_bytes_match`는
기준과 조각 번호·길이·바이트가 일치한다는 뜻입니다. `manual_review_only`는 사용자가
직접 대조했다고 표시한 경우입니다. `db_verified`는 로컬 무결성 검사 결과입니다.
어느 표시도 공식 경기 ID, 완전한 경기 종료나 승패를 증명하지 않습니다.

| 종료 코드 | 결과와 다음 조치 |
| --- | --- |
| 0 | 별칭 HTML이 만들어졌습니다. 같은 바이트를 다시 가져오면 사본과 DB 항목을 재사용합니다. |
| 3 | 보고서는 만들어졌지만 이번 입력은 제외됐습니다. `missing_end`이면 같은 내보내기가 끝날 때까지 기다리세요. |
| 2 | `error`와 `next_step`을 확인하세요. 기존 보고서를 덮어쓰지 않습니다. 출력 단계에서 실패하면 사본과 DB가 이미 저장됐을 수 있습니다. |

보완한 파일을 다시 대조한 뒤 **기존 DB와 사본 폴더, 새 HTML 이름**으로 실행하세요.
이전의 짧은 사본은 보류한 채 보존합니다. 이미 같은 경로를 직접 `ingest`해 발생한
`unresolved_overlap`은 자동으로 해제하지 않습니다.

## 한 번 가져오고 여러 번 보기

저장소 루트에서 실행합니다. 예시의 `private`과 `private/reports`는 원본 폴더 밖에 만든 개인용 디렉터리입니다.
기본 설정은 선수 표시명을 저장하지 않습니다. 지원되는 표시명 검색이 필요할 때만
가져오기와 내보내기 양쪽에 `--private-names`를 추가합니다.

```sh
python -X utf8 -B -m vg.decoder_v2.history_db ingest --db private/history.sqlite3 --private-names replays
python -X utf8 -B -m vg.decoder_v2.history_db verify --db private/history.sqlite3
python -X utf8 -B -m vg.decoder_v2.history_db summary --db private/history.sqlite3
python -X utf8 -B -m vg.decoder_v2.history_db search --db private/history.sqlite3
python -X utf8 -B -m vg.decoder_v2.history_db export --db private/history.sqlite3 --private-names -o private/reports/local.html
python -X utf8 -B -m vg.decoder_v2.history_db export --db private/history.sqlite3 --format zip -o private/reports/linked.zip
python -X utf8 -B -m vg.decoder_v2.history_db export --db private/history.sqlite3 --format json -o private/reports/index.json
```

- 검색어를 생략하면 표준 입력 한 줄을 읽습니다. 한두 글자도 가능합니다. NFKC 정규화, 소문자 변환, 공백 정리 후 SQL 매개변수로 문자 그대로 검색합니다. `%`와 `_`는 와일드카드로 쓰지 않습니다. 검색 결과는 현재 내보내기의 경기·선수 번호, 팀과 관측 tick입니다.
- HTML은 단독으로 열 수 있습니다. ZIP은 모두 풀고 `index.html`을 여세요. 검색 결과에서 선수를 고르면 해당 시점의 타임라인, 경기 흐름, 성장과 관측 아이템으로 이동합니다. JSON은 기존 `decoder_v2.match_history.v1` 형식을 따릅니다.
- 내보내기는 형식에 맞는 새 파일에만 허용합니다. 기본 내보내기는 DB에 저장된 이름도 숨깁니다. 이미 보관된 이름을 지우지는 않습니다. 별칭만 저장한 녹화본에 이름을 추가하려면 같은 원본과 기존 대조 자료를 함께 다시 가져오세요.
- DB, 보관 대기 폴더, 이미지 대조 자료와 모든 내보내기는 개인 보관용입니다. 파일은 암호화되지 않습니다. 보호된 로컬 디렉터리와 일반 파일을 사용하세요. 새 DB와 보고서를 만들 때 하드 링크를 지원하는 파일 시스템이 필요합니다. 공유·동기화 폴더와 앱 전용 캐시는 피하세요.

## 저장소에서 감시기 사본을 전달하는 경우

아래 예시는 설치 패키지에 없는 감시기까지 사용할 때만 저장소 루트에서 실행합니다.
별개로 신뢰한 한 경기의 `source_scope`를 `TRUSTED_SCOPE`에 지정하세요.
이 기준이 없다면 위의 복구 안내를 따르세요.
`inbox`는 내보낸 조각 전용 폴더입니다. 원본과 겹치지 않는 개인 폴더 `private`을 먼저 준비하세요.
Linux 셸 예시에서 마지막 인수는 새 HTML 파일 이름입니다.

```sh
python -B - inbox private/archive private/history.sqlite3 private/report.html "$TRUSTED_SCOPE" <<'PY'
from pathlib import Path
import sys
from vg.core.vgr_watcher import VGRWatcher
from vg.decoder_v2.history_db import main

inbox, archive, db, output, trusted = sys.argv[1:]
if not trusted:
    raise SystemExit("source_review_required")
watcher = VGRWatcher(archive, inbox, expected_source_scope=trusted)
watcher.scan_once()
rows = watcher.last_scan_report
if not rows or any(r["status"] not in ("success", "unchanged") for r in rows):
    for r in rows:
        if r["error_code"]:
            print(r["error_code"], r.get("retry_section", ""))
    raise SystemExit(1)
if any(r.get("source_check") != "ordered_bytes_match" for r in rows):
    raise SystemExit("source_review_required")
starts = [str(Path(r["path"]) / Path(r["replay"]).name) for r in rows]
for args in (["ingest", "--db", db, *starts], ["verify", "--db", db],
             ["export", "--db", db, "--format", "html", "-o", output]):
    code = main(args)
    if code:
        raise SystemExit(code)
PY
```

수집기는 이번에 확인한 사본 경로만 디코더에 전달합니다. 복사 중인 폴더를 포함할 수 있는
보관함 전체를 다시 탐색하지 않습니다. 수집 오류가 있으면 같은 내보내기 파일을 보완한 뒤
다시 실행하세요. 검증된 사본은 재사용됩니다. DB 저장 뒤 출력에 실패한 경우에도
기존 보고서를 보존하고 새 파일 이름으로 재시도할 수 있습니다.
이 예시는 DB 전체의 별칭 보고서를 만듭니다. 누락 등으로 보류된 녹화본은 제외 사유만 남습니다.
수집 성공만으로 모든 조각이 확보됐는지 알 수 없습니다. 별도의 원본 목록이 있으면 먼저 대조하세요.

## 원본 대조와 재시도

```sh
python -X utf8 -B -m vg.decoder_v2.history_db ingest --db private/review.sqlite3 --observations private/labels.json --screens private/screens replays
python -X utf8 -B -m vg.decoder_v2.history_db ingest --db private/partial.sqlite3 --allow-partial replays
```

`ingest`에는 디렉터리 또는 하나 이상의 명시적인 `.0.vgr` 경로를 전달합니다.
대조 자료는 [비교 도구의 관측 명세](COMPARE_MATCHES.md)에 맞춘 JSON과 이미지 폴더를 한 쌍으로 지정합니다.
화면 자료로 검토한 그룹만 보고 싶다면 별도 DB를 사용하세요. 가져오기는 기존 소장 목록에 추가됩니다.
기존 화면 근거를 비워서 덮어쓰지 않습니다. 같은 원본에 상충하는 검토를 적용하면 작업을 중단하므로,
검토가 바뀌었다면 새 DB에서 다시 대조하세요. 대조 화면 파일만 빠진 경우 같은 명세와 이미지로 재시도할 수 있습니다.

| 상황 | 동작 |
| --- | --- |
| 처음 가져오기 또는 새 위치의 복사본 | 조각 번호와 길이와 내용을 순서대로 해시합니다. 처음 본 스냅샷만 해석합니다. 위치별로 경로의 SHA-256 지문을 하나씩 남깁니다. |
| 잘못된 조각, 빈 조각, 번호 중복·누락, 해석할 수 없는 입력 | 기본은 일괄 롤백하고 종료 코드 2와 입력 순번·사유를 돌려줍니다. |
| 명시적 부분 가져오기 | `--allow-partial`은 개별 원본 오류만 건너뜁니다. 일부를 보관하면 코드 3, 모두 실패하면 2입니다. 원인을 고쳐 같은 명령을 다시 실행합니다. |
| 입력 변경, DB 오류, 명세 충돌 | 최종 재검사나 트랜잭션에서 실패하면 부분 가져오기에서도 전체 롤백합니다. |
| 구조는 읽히나 혼합 기록·종료 근거 부족·화면 불일치 | 제외 사유와 조각 명세를 남깁니다. 해당 값은 검색과 항목별 집계에 들어가지 않습니다. |
| 일부 지표만 유효 | `partial`은 선택된 녹화본의 부분집합입니다. 지표 누락은 null로 두고 측정된 0은 유지합니다. |

입력 단위 오류와 녹화본의 근거 부족은 구분합니다. 정상 처리 시 종료 코드는 0이며
`summary`에서 `counts`, `reasons`, `screen_paired`, `decoder_only`, `coverage`를 확인합니다.
완료된 파일에도 실제 경기 종료 화면이 없을 수 있습니다.

`screen_paired`는 선택된 녹화본 중 관측 자료가 연결된 `final`과 `mid`의 합계이며 `partial`도 포함할 수 있습니다.
파일 해시로 이미지를 연결하고 검토자가 입력한 선수별 수치를 기록과 비교합니다. 이 수로 OCR 성공, 독립 판독, 승패나 순위를 확인할 수 없습니다.
독립 대조에는 디코더 결과를 보기 전에 원본 화면을 따로 읽은 근거가 필요합니다. 진영 근거가 불명확하면 승리 진영을 비워 두세요.

## 식별과 집계

- 영속 식별자는 `recordings.scope`의 번호 포함 전체 바이트 해시입니다. `sections`는 조각 번호, 바이트 수와 SHA-256만 저장합니다. 파일명, 경로와 선수명은 스냅샷을 식별하지 않습니다. `sightings`는 같은 내용의 다른 로컬 출처를 구분합니다. 경로 지문도 개인 정보로 취급하세요.
- 선수 키는 해당 스냅샷의 내부 행과 로스터 순번 조합입니다. M·P 번호는 내보내기 안에서만 해석합니다. 같은 표시명과 다른 이름의 존재로 계정을 연결하지 않습니다.
- 동일한 기록 변화, 확인한 동일 화면 또는 문서화한 동일 경기 참조는 기존 비교 도구의 중복·충돌 검사를 통과해야 합니다. 사본끼리 필드를 보충하지 않습니다. 같은 이미지에 반대 승리 진영이 붙으면 팀 번호로 변환하기 전에 보류합니다.
- 조각을 추가하면 새로운 스냅샷이 됩니다. 첫 조각이 동일하거나 로컬 경로가 재사용되면 대조되지 않은 후보를 `unresolved_overlap`으로 분리합니다. 화면 해시가 연결된 한쪽은 보존합니다. 서로 다른 검토본의 동일성 근거도 불확실하면 보류합니다.
- 첫 조각을 공유하는 후보 중 디코더가 읽을 수 있는 관측 기록이 하나뿐이고 나머지가 화면 대조 없는 `missing_end`이면, 각 보관 명세의 체크섬과 조각 번호·크기·SHA-256을 대조합니다. 짧은 사본들이 모두 그 기록의 앞부분과 정확히 일치할 때만 긴 기록의 관측값을 표시합니다. 짧은 사본은 계속 제외하며 필드를 합치지 않습니다. 같은 경로의 재사용, 도중의 차이, 여러 종료 후보는 계속 검토가 필요합니다. 이 비교로 경기 종료나 승패를 확정할 수 없습니다.
- 첫 조각과 위치가 모두 바뀐 편집본을 모두 판별할 수는 없습니다. 모든 분모는 선택된 녹화본 또는 그 안에서 기대되는 행 수입니다. `unique_match_count`는 미확정입니다. 개별 승률·서버 순위는 계산하지 않습니다.

## 저장되는 근거

`parsed_at`은 최초 파싱의 UTC 시각입니다. 경기 날짜 `match_date`와 패치, 서버 결과, 승리 팀, 정확한 종료 시간은 미확정입니다.
검토자가 최종 화면의 근거와 함께 입력한 승리 진영은 `screen_winner_team`으로만 구분합니다. 명시된 버전과 녹화본 모드도 별도 관측입니다.
`observations`는 녹화본별 관측 경계에서 대상·항목·tick·값·출처·검증 단계를 기록합니다.

| 단계 | 의미 |
| --- | --- |
| `recorded` | 원본에서 지원되는 기록. 누적 골드는 resource 7, 아이템은 관측 보유 상태입니다. 구매·판매나 화면 축약 금액을 뜻하지 않습니다. |
| `screen_checked` | 검토자 입력과 기록이 일치한 개별 항목입니다. 슬롯 수 대조만으로 아이템 종류·수량을 검증하지 않습니다. |
| `derived` | 구성원 합계, 시계 투영 등 계산값입니다. 팀 합계는 팀 단위의 독립 화면 검증으로 승격하지 않습니다. |
| `documented` | 검토자가 명시한 관측 단계, 시각, 근거 있는 화면 진영 등입니다. |
| `missing` | 근거가 없거나 안전하게 측정할 수 없는 값입니다. |

기록 시간 `record_time`, 추정 경기 시간 `projected_game_time`, 화면 요청 시각 `requested_game_time`은 각각 초 단위입니다.
중간 화면은 적용된 tick까지만 저장합니다. 공백 뒤에 새 관측이 없으면 과거 수치를 재사용하지 않습니다.
`timelines`에는 가명 처리된 타임라인 JSON을 압축해 저장하며 원본 VGR이나 화면 바이트는 저장하지 않습니다.

### 기존 전적을 현재 규칙으로 확인하기

`recordings.decoder`에는 타임라인 형식(`decoder_v2.match_timeline.v1`)이 저장됩니다.
DB 스키마 번호와 최초 파싱 시각, 게임 버전으로는 K/D/A·CS·골드를 계산한 해독기 규칙 버전을 확인할 수 없습니다.
`verify` 성공은 저장 내용의 일관성을 뜻합니다. 프로그램 업데이트와 보고서 내보내기는 저장값을 다시 계산하지 않습니다.
같은 DB로 가져올 때 `reused`에 집계된 녹화본에는 기존 결과가 쓰입니다.
`recover`의 `db_verified`와 `source_check`도 각각 DB 일관성과 입력 확인 방식을 나타냅니다. 두 값으로 해독 규칙을 식별할 수 없습니다.

현재 규칙으로 재검증하려면 기존 DB와 보고서를 그대로 두고, 보관한 원본과 같은 관측 조건으로 **별도 새 DB**에 가져오세요.
두 결과를 비교할 때는 각 보고서의 경기 번호 대신 동일한 원본 범위(`scope`)를 확인하세요.
원본이 없으면 재해독 여부는 미확인으로 남겨 두세요. 저장된 타임라인은 원본을 대체하지 못합니다.

### 녹화본별 판독기 지문 확인하기

```sh
vgr-history rules --db private/history.sqlite3
vgr-history rules --installed
```

첫 명령은 해당 DB의 녹화본 번호와 상태를 기준으로 저장된 지문만 보여 줍니다(`scope=stored`).
두 번째 명령은 DB를 열지 않고 이 설치본의 비교값만 보여 줍니다(`scope=installed`).
녹화본 번호는 DB마다 달라질 수 있습니다. 보고서를 만든 DB에서 확인하세요.

- `recorded`는 새 판독과 저장에 성공하면서 K/D/A·CS(`kda_cs`)와 골드(`gold`) 지문을 함께 남긴 경우입니다.
  `partial`은 계속 부분 결과입니다. 지문으로 점수, 승패, 독립 화면 대조 성공을 판단할 수 없습니다.
- `unknown`은 이전 기록이거나 지문 쌍을 확인할 수 없는 경우입니다. 설치본에서 함수 정의와 실행 코드가 맞지 않거나
  소스를 읽을 수 없을 때도 지문은 `null`입니다. `withheld`는 제외된 녹화본으로 지문을 표시하지 않습니다.
- 재사용(`reused`)과 복구 중 기존 결과를 쓰는 경우, 조회·검증·내보내기는 지문을 채우거나 교체하지 않습니다.
  처음 해독한 결과 또는 실제로 다시 해독한 결과가 저장될 때만 해당 결과의 지문이 기록됩니다.

`reader_ast_sha256_v1`은 DB 내부 `descriptor`의 선택 항목입니다. 두 SHA-256 값은 각각
`read_native_stats`와 `_integer`, `read_native_gold`와 `_float32` 함수 정의의 구문 트리를 기준으로 합니다.
전체 빌드, 외부 의존 코드, 쿼리 시각과 입력이 같다는 보장은 없습니다. 지문이 달라도 계산 결과는 같을 수 있습니다.
배포본별로 신뢰할 수 있는 소스 버전과 함께 보관한 `rules --installed` 출력이 있어야 특정 버전과 대조할 수 있습니다.
저장된 지문은 로컬 일관성 검사에 포함되며 발행자 서명은 없습니다. 원본과 같은 조건에서의 재검증 절차는 위와 같습니다.

## 완료 파일을 별도로 보관하기

```sh
python -X utf8 -B -m vg.decoder_v2.history_db stage --spool private/queue --complete replays/example.0.vgr
python -X utf8 -B -m vg.decoder_v2.history_db ingest --db private/history.sqlite3 --spool private/queue
```

사용자가 접근 권한을 가진 파일을 모두 내보낸 뒤, 원본이 사라지기 전에 직접 실행합니다.
`--complete`는 파일 복사가 끝났다는 확인입니다. 마지막 조각이 애초에 누락됐는지는 독립 목록 없이는 알 수 없습니다.
한 묶음은 256 MiB와 65,536개 조각까지 허용합니다. 비공개 전용 폴더에 각 조각과 봉인 목록을 기록하고 동기화한 뒤
내용 해시 이름으로 게시합니다. 도중에 멈춘 `.pending-` 디렉터리는 자동 처리하지 않습니다.
재시도 때 봉인과 실제 바이트를 대조합니다. 성공한 원본과 사본도 자동 삭제하지 않습니다.

추후 수집기는 `history_sources.stage_sections(spool, sections, expected_scope=...)`를 호출할 수 있습니다.
완료 확인을 거친 `(번호, bytes)`를 0부터 순서대로 전달하고, 별도로 계산한 `vg.core.stat_evidence.frame_scope`를 함께 넘깁니다.
신규 게시 시 True, 이미 검증된 사본이면 False입니다. 실패 시 원본을 보존하고 같은 묶음을 다시 보냅니다.
모바일 캐시 접근, 클라이언트 변경, 백그라운드 감시, 네트워크 업로드는 구현하지 않습니다.

## DB 업그레이드와 확장 경계

```sh
python -X utf8 -B -m vg.decoder_v2.history_db init --db private/history.sqlite3
```

먼저 쓰기 작업을 마치고 개인 백업을 보관하세요. `init`과 `ingest`는 한 트랜잭션에서 이 도구의 스키마만 생성하거나 업그레이드합니다.
v1의 녹화본과 압축 보기를 바탕으로 v2에서 로컬 선수·항목·출처를 색인합니다. v3는 기존 행을 보존하고
시각·모드·명시 버전과 메타데이터 체크섬을 추가합니다. 읽기 명령은 이전 DB에 쓰지 않습니다.
미래 버전, 다른 SQLite 앱과 기존 `vgr_database.py` 파일은 거부합니다.
`verify`는 SQLite 상태, 조각 명세와 저장 항목, 체크섬, 관측 시점과 연결을 검사합니다.
검증에는 원본의 진위나 화면 판정의 정확도를 새로 증명하는 기능이 없습니다.

향후 기록 검사기는 이 스키마와 분리해 버전이 있는 테이블로 추가할 수 있습니다.

| 확장 대상 | 연결과 경계 |
| --- | --- |
| 기록 | `recording_id`와 형식·판독기 버전, 조각 번호, 해당 조각의 순번으로 구분합니다. 바이트 오프셋, 길이, 기록 시각, opcode와 상태를 보존합니다. 동일 시각의 서로 다른 순번은 합치지 않습니다. |
| 관측 | 원천 기록 참조, 해석 버전, 녹화본 안의 대상, 단위, 관측값과 신뢰 단계를 연결합니다. 추정 시각에는 별도 매핑 버전과 지원 상태를 둡니다. |
| 이벤트와 상태 | 전후 관측 참조와 유효 구간, 독립 화면 근거, 불명·충돌 사유를 따로 둡니다. 카운터 동시 변화로 대상이나 원인을 단정하지 않습니다. |

이 확장 테이블과 전체 레코드 해독은 현재 구현에 포함하지 않습니다. 추후 원문이 필요하면 권한이 있는 원본으로
번호와 해시를 재검사한 뒤 읽습니다.
