# 원본 리플레이 한 경기 수집과 독립 판독

**공개 소스는 실행 대상이 비어 있습니다.** `job`으로 입력과 준비 상태를 검사할 수 있습니다.
실제 수집은 `recording_not_bound`로 차단됩니다. 요청 JSON, 환경 변수와 실행 옵션으로
대상 경기를 지정하거나 승인을 만들 수 없습니다. 설치용 wheel에는 이 연구 도구가 포함되지 않습니다.

아래는 비공개로 승인된 한 경기의 원본 재생을 지원하는 Linux 호스트 한 대에 `job`으로 한 경기만 요청하는 절차다. 처음부터 1배속으로 재생하고 지정한 초의 점수판과 처음 관측한 종료 화면을 보존한다. 이 도구는 클라이언트 시작·설치, 로그인, 통신, 제공자 제어 권한 발급, 임의 키 입력이나 파일 교체를 하지 않는다. 소스 체크아웃에서 실행한다.

**시작 조건**은 승인된 원본 프로그램의 오프라인 부팅, 기존 경기 열기 기능, 해당 화면에서 동작하는 판독기, 독립 중지 제어기다. 기존 Linux 조사 키트는 실행 환경 점검용이다. 그 키트의 `preflight` 성공, UI 없는 Wine 버전 확인, 합성 시험 통과만으로 실행 조건을 만족하지 않는다.

## 먼저 확인할 조건

- 명시적으로 승인된 원본 프로그램과 정상적인 읽기 전용 리플레이 열기 경로가 필요하다. 첫 조각과 모든 동반 조각, 실행 파일, 계획, 승인 기록, 제공자 대상, 전용 디스플레이와 창을 실행 전에 고정한다.
- 외부 접속이 차단된 별도 세션이어야 한다. 사용자 화면, 다른 앱 영역, 휴대전화, 디버깅 연결, 실시간 대전, 로그인, 연습 경기 생성, 연습 슬롯 교체 기능은 없다. Android에서 공식 공유나 내보내기로 획득한 파일의 제공 여부는 별도로 확인해야 한다.
- 제어기, 화면 호스트와 감시기는 같은 Linux 단조 시계를 써야 한다. 감시기는 재생 작업과 독립적으로 실행되고, 제어기·증거 저장소·제공자 중지 확인 경로는 대상 종료 후에도 살아 있어야 한다. 작업자 안의 타이머만 있거나 대상이 꺼질 때 증거도 사라지면 실행할 수 없다.
- 제공자 소유의 독립 상한, 정확한 대상 중지 권한, 유료 사용 차단, 유효한 잔여 무료 시간과 최신 상태 확인이 선행돼야 한다. 로컬 JSON이나 명령줄 플래그만으로는 실제 허가·신뢰성·무과금을 증명하지 못한다.
- 비공개 입력, 계획, 교환 디렉터리 및 결과 상위 폴더는 Git 밖에 둔다. 새 디렉터리 권한은 0700이다. 입력과 교환·결과는 분리한다. 출력 폴더는 아직 존재하지 않아야 하며 원본을 덮어쓰지 않는다. 교환·결과 각각 여유 공간 1 GiB 이상이 필요하다.
- 한 경기만 담은 전용 디렉터리에 원본과 바이트가 같은 사본을 두고 조각별로 0400을 적용한다. 기존 보관 원본의 권한이나 이름은 바꾸지 않는다. 심볼릭 링크·하드 링크·누락·비표준 번호는 거부한다. 파일 권한 점검과 별도로 호스트가 원본을 읽기 전용으로 격리해야 한다.
- 승인된 환경에서만 `/usr/bin/xprop`, `/usr/bin/xwininfo`, `/usr/bin/xdotool`, `/usr/bin/xwd`, Pillow와 Tesseract를 확인한다. 로컬 소켓 정책이 X11 또는 Wine을 차단하면 중단한다.

## 정상 UI 연결 조건

검증 주체가 독립적으로 고정한 한 경기와 판본의 승인이 모두 필요하다. 보관한 경기와 측정 기록이 있어도 `session=null`이면 검사만 한다. 현재 배포물에는 승인된 운영자 객체, 독립 제공자 제어기, Wine 점수판 좌표와 실행 허가가 없다.

- 승인 주체가 **별도 감시 프로세스**에서 `Watchdog(channel, plan, lease_sha, control)`을 관리한다. 시작 전부터 외부 차단이 유효해야 한다. `control`에는 독립적으로 승인·관측·중지·경보 기능이 있어야 한다. 별도 `cutoff.verified(lease_sha, session, target_sha, cutoff_utc_ns, supervisor_pid=..., timeout=...)`는 그 감시기와 같은 대상·시한의 독립 중지 권한과 외부 강제 상한을 검증해야 한다. 제공자 인증이나 네트워크 구현은 포함하지 않는다.
- 승인 주체가 `vg.tools.native_normal_binding.adapter_digest()`와 별도 검증한 `sha(encode(asdict(wine_panel)))`을 각각 `lease.adapter_sha256`, `lease.normal_panel_sha256`에 고정한다. `sha`와 `encode`는 `native_frames`에 있다. `lease.json`은 `encode(lease)`의 바이트 그대로여야 한다. 파일 12개의 판본이 섞이거나 승인 시 해시와 다르면 `normal_ui_release_conflict`로 중단한다. 이 대조만으로 신뢰를 부여할 수 없다.
- 호스트 프로세스에서 `vg.tools.native_normal_ui.serve_normal(channel, plan, lease_sha, replay=first, client=client, operator=operator, cutoff=cutoff, wine_panel=wine_panel)`로 기존 `serve_native`에 연결한다. `Operator`와 `Cutoff`의 실제 구현은 승인된 호스트가 제공한다. 작업 JSON에서 실행할 객체나 명령·클릭 좌표를 읽지 않는다.
- `operator.observe`는 같은 자식 창에서 실제 선택한 절대경로·읽기 전용·세션·세대·페이지·속도를 판독해야 한다. 새 승인 시점에는 첫 조각을 **정상 선택기에서 이미 선택**한 상태여야 한다. `host-ready.json.normal_ui`에는 `profile=vg.normal-ui-bound.v1`, `panel_sha256`, `cutoff_checked_ns`, `picker_observed_ns`가 들어간다. 준비 완료 직전 1초 안에 새로 읽은 선택 증거가 필요하다. 준비 확인은 열기 성공을 뜻하지 않는다.
- `bind`와 `open_file`에서 같은 선택을 다시 읽는다. 권한이 확인된 같은 창의 표준 AT-SPI 버튼 하나와 실제 열림 확인이 모두 필요하다. `visible_control`은 유일한 버튼을 해당 관측 세대에 연결해야 한다. 해당 기능이 없거나 렌더러가 버튼을 노출하지 않으면 중지한다. 경로 입력·임의 키·좌표·슬롯 교체 수단은 없다.
- `read_ui(image)`는 픽셀만 받는다. 화면 단계가 응용프로그램 판독과 달라지거나 HUD 두 시계가 불분명하면 차단한다. 점수판과 종료 화면은 `roster_matches`의 세대별 양 팀 검증에 성공해야 한다. 보관 사진의 `REPLAY`와 `FINISH`는 현재 세션의 종료 근거가 될 수 없다. 검증 전 판독은 `python3 -B -m vg.tools.native_normal_ui "$PRIVATE_IMAGE"`로 로컬 사진 한 장에 한정한다.
- 호스트가 준비 증거를 발행한 뒤에만 기존 `publish_request`와 단일 `job`을 사용한다. 예전 호스트의 준비 영수증이나 두 Python 파일만 있는 어댑터와 섞어 쓰지 않는다. 중단 후에는 새 작업을 내지 않고 독립 정지와 종료 확인만 수행한다.

## 작업자 진입점

실행 주체가 아래 절차로 `REQUEST`를 만들고 `REQUEST_SHA`를 별도의 신뢰 경로로 전달한다. 기본 동작은 계획 재계산과 준비 검사다. 검사에 성공해도 요청 수는 0이며 작업을 차지하지 않는다.

```bash
python3 -B -m vg.tools.native_capture job "$REQUEST" --sha256 "$REQUEST_SHA"
```

실제 1배속 수집에 대한 별도 승인이 있고 모든 실행 조건을 갖춘 경우에만 **아래 한 명령**을 한 번 사용한다. 별도의 사전 명령 호출은 필수가 아니다. 여기서도 같은 검사를 수행한다.

```bash
python3 -B -m vg.tools.native_capture job "$REQUEST" --sha256 "$REQUEST_SHA" --allow-controlled-replay
```

`job`에는 탐색, 배속, 합성 호스트, 자동 재시도 선택지가 없다. `run --synthetic`은 격리된 회귀 시험용이다. `plan`의 5배속과 시간 이동 선택지는 탐색 계획만 허용한다.

## 호스트 담당자의 사전 준비

1. 새 비공개 경로에 계획을 저장한다. `VGR`은 허가된 사본의 `.0.vgr` 절대경로다. 중간 점수판과 종료 화면을 함께 시도할 때의 예이다.

```bash
umask 077
python3 -B -m vg.tools.native_capture plan "$VGR" --target 0:45 --finish require --save "$PLAN"
```

2. 독립적으로 보관한 조각 순서 토큰과 계획을 대조한다. `policy`에는 `order_token`, `sections`, `team_size`, `lead`, `target`, `nominal_seconds`만 쓴다. 승인된 조각 수와 명목 길이가 정확히 일치해야 한다. 팀당 5명, 42초 열기와 45초 촬영만 허용한다. 순서 토큰은 `native_contract.order_token` 규격의 기존 독립 목록에서 가져온다. 실행하려는 입력으로 새 신뢰 기준을 만들지 않는다. 네 필드의 예상 안정 칸이 전부 있어야 한다.
3. 같은 호스트의 격리 점검 결과를 `CHANNEL/runtime.json`에 보관한다. `native_contract.measured_runtime`은 게임과 사용자 화면에 접근하지 않은 로컬 X11 1280×720×24 준비·종료와 Wine WoW64 콘솔 성공·임시 경로 정리를 확인한다. 실제 대상의 오프라인 부팅 및 정상 열기 검증은 별도로 필요하다. 과거 `vgr.linux_host.preflight.v1` 자료와 실행 불가로 표시된 `native_allowed=false` 런타임은 진단에만 사용한다. 이를 편집해 승인 자료로 사용하지 않는다.
4. 승인 주체가 실제 활동을 시작하기 전에 외부 중지 상한을 보장하고 정확한 대상과 시작 시각을 고정한다. 실제 창을 확인한 뒤 `CHANNEL/lease.json`을 발급한다. `native_bridge.check_lease`와 `native_contract.authorize_profile`이 필드와 범위를 정의한다. `policy`, `runtime_sha256`, 클라이언트·원본·계획·어댑터·제공자 대상, 새 세션과 전용 창이 모두 묶여야 한다. 단순 자기 선언만으로 승인되지 않는다.
5. 독립 감시기와 승인된 화면 호스트를 아래 API로 연결한다. 실제 클라이언트, 호스트, 감시기, 작업자의 프로세스 ID는 모두 달라야 한다. 호스트는 `host-ready.json`을 한 번만 발행하고 `host-alive.json`을 갱신한다. 이미 요청을 수락했거나 중단된 세션은 재사용하거나 재개하지 않는다.
6. 작업자 쪽 준비 프로세스에 검증된 승인 해시와 호스트 준비 해시를 따로 전달한다. 다음 API는 승인된 자료만 한 파일로 묶는다. 변수는 절대경로의 `pathlib.Path`와 별도로 수신한 해시 문자열이다. 요청 파일과 출력 폴더는 새 경로여야 한다.

```python
from vg.tools.native_job import publish_request

request_sha = publish_request(
    request, replay=vgr, client=app, plan_path=plan_file, channel=channel,
    out=out, lease_sha=verified_lease_sha, host_sha=verified_host_sha,
)
```

`vg.native-replay-job.v1`의 각 필드는 `first`, `policy`, `runtime`·`host`의 `path`와 `sha256`, `session`의 `plan`, `client`, `client_sha256`, `channel`, `lease_sha256`, `out`이다. 출력은 공유하지 않는다. 실행 불가 상태를 재현할 때만 `session`을 `null`로 두고 보관한 런타임 점검과 관찰 전용 호스트 목록을 지정한다. 이때 활성화 옵션을 주어도 열기 요청 없이 `blocked`로 끝난다.

## 42초부터 첫 종료 화면까지

처음 0~1초에 HUD와 하단 재생 위치, 전체 길이, 실제 속도와 탐색 세대를 확인한다. 별도 판독기가 동작할 때 조작부가 표시되어야 한다. 42초는 실제 화면을 보며 기다린다. 도달한 화면과 입력 직전 화면에서 두 시계가 모두 42초여야 한다. 이미 지났거나 입력 근거가 1초 이상 오래됐으면 중단한다.

점수판에서 150ms씩 기다리며 47초 또는 최대 48장까지 짧게 수집한다. 150ms는 수신 간격 보장이 아니다. 앞뒤 초와 두 시계가 모두 확인되는 45초의 첫 적격 화면만 판독 후보로 선정한다. 중복 픽셀·시계 역행·초 건너뜀·1초 초과 수신 간격·가려진 시계·명단 미확인을 해당 비교에서 보류한다. 다른 화면, 초점 변경, 원본 변경, 잘못된 배속이나 탐색, 15초 이상 진행 정지, 비정상 종료는 작업 실패다.

중간 촬영 후 실제 처리 속도로 남은 재생 시간을 다시 계산한다. 이미 사용한 시간에 남은 명목 초와 관측한 지연, 정리 120초를 더해 1,800초 미만일 때만 첫 종료 화면을 기다린다. 여유가 부족하면 종료 비교를 보류하고 닫는다. 종료 표지와 화면 시각을 직접 확인한 첫 관측 원본을 사용한다. 정답과 맞는 후속 화면을 고르지 않는다.

## 중지와 복구

시간은 첫 생성·시작·재개 요청 직전 또는 그보다 빠른 과금 시작에서 잰다. 준비 시간과 재연결 소요도 포함한다. 호스트 조작이 시작되기 전에도 외부 차단기는 켜져 있어야 한다. UTC와 단조 시계의 경과 중 큰 값을 사용한다. 역행과 준비·감시 신호 손실은 중지 사유다.

| 경과 | 제어 |
|---|---|
| 0초 | 시간 예산 2,100초 이상 확인. 60시간 한도 환경의 잔여량은 정규화한 사용 가능 초로 제공한다. |
| 540초 | 실제 재생 HUD가 검증되지 않았으면 중지한다. |
| 1,800초 | 추가 조작을 끊고 중지를 요청한다. 일찍 완료하면 즉시 중지한다. |
| 1,980초 | 중지 미확인 경보와 독립 제어기 재확인을 요청한다. |
| 2,100초 | 이 시각까지 대상 중지가 확인돼야 한다. 이후 확인은 지연으로 분류한다. 확인 전에는 중지 감시만 계속한다. |

중지 요청 접수, 창 닫힘, 로컬 프로세스 종료, 제공자의 중지 중 상태는 중지 완료 증거가 아니다. 승인된 제공자와 엔진 양쪽의 종료 상태를 확인한다. 감시기·호스트·작업자 신호의 유효 시간은 각각 5초다. 종료 재요청은 같은 대상에 한해 10초 간격과 경계 시각으로 제한한다.

작업자가 세션을 차지한 뒤 중단됐다면 동일한 디렉터리와 승인 해시로 중지 상태만 복구한다. 준비 단계에서 이미 실패해 `claimed.json`이 없다면 외부 제어기가 대상의 중지를 직접 확인한다. 검증 전의 경로나 묶이지 않은 대상에는 이 명령으로 중지 요청을 보내지 않는다.

```bash
python3 -B -m vg.tools.native_capture recover --channel "$CHANNEL" --out "$OUT" --lease-sha256 "$LEASE_SHA"
```

새 동작, 재시작, 자동 재시도, 미완료 화면 채점은 하지 않는다. 동작마다 새 번호와 승인 영수증을 기록한다. 연속 캡처 도중 중단된 경우에도 교환 폴더에는 완료된 각 장의 원본과 영수증이 남는다.

## 보존과 독립 판독

- `samples.tsv`는 기존 1배속 기록과 같은 네 열을 사용한다. 순번, 경과 정수 초, 잔여 KiB, UTC 수신 밀리초이다. `sample-NNN.xwd.gz` 원문, 복원한 XWD와 RGB 픽셀의 해시를 각각 대조한다. #55의 `wine_practice_control.read_sample`을 재사용한다. 전용 자식 창만 캡처한다. 전체 화면을 대신 저장하지 않는다.
- 프레임마다 창과 프로세스, 획득 전후 단조 시각, 표시 초, 하단 재생 위치와 전체 길이, 속도, 탐색 요청 번호, 화면 단계, 종료 표지와 기록 커서 출처를 남긴다. 실제 커서가 없으면 `observed_record_us=null`, `record_basis=not_exposed`다. 계획의 기록 구간은 투영값이며 실제 렌더 시각이나 서버 틱으로 승격하지 않는다.
- 중지 확인 뒤 원본 재검사, 실제 HUD의 두 시계 영역 OCR, 고정된 디코더 예측과 빈 양식 생성을 진행한다. OCR은 합성 호스트에서는 생략한다. 중간·종료 화면의 이름, 진영, 수치, 시각은 예측값으로 채우지 않는다. OCR은 독립 정답이 아니다.
- 별도 판독자가 `mid_scoreboard.png` 또는 `final_screen.png`를 원본과 대조하고 같은 이름의 `.review.json`에 직접 입력한다. 양쪽 명단과 진영, 단계, 시계, 종료 단서와 독립 판독 사실을 확인해야 한다. 보이지 않는 값은 `null`로 둔다. 원래 `handoff.json`의 SHA-256은 판독 전에 따로 고정한다. 판독 완료 후 별도 경로로 양식의 SHA-256을 고정한다.

```bash
python3 -B -m vg.tools.native_capture review "$VGR" --out "$OUT" \
  --stage mid_scoreboard --plan-sha256 "$PLAN_SHA" \
  --handoff-sha256 "$HANDOFF_SHA" --review-sha256 "$REVIEW_SHA"
```

종료 화면은 `--stage final_screen`과 해당 판독 해시를 사용한다. 전후 프레임까지 재검사한 후 기존 `screen_audit` 비교기를 호출한다. 5대5는 필드별 10칸, 총 40칸이고 3대3은 각 6칸, 총 24칸이다. 일치·불일치·미판독·미지원·거부를 분리한다. 검토 완료만으로 새 독립 경기나 공개 근거로 자동 등록하지 않는다.

종료 코드 0은 계획·사전 검사·검토 인계·중지 확인·일치 중 해당 명령의 성공이다. 1은 일부 보류, 전체 보류 또는 불일치, 2는 차단·실패·판독 거부 또는 중지 확인 실패다. `pending_independent_review`는 검증 완료를 뜻하지 않는다. 개인 자료나 원시 경로·해시를 출력하지 않는 집계만 공유한다.

## 원본 실행 주체와 연결하는 API

기존 #55는 자체 생성한 연습 경기의 실행 이력이다. 네트워크를 허용하는 연습 실행기, 연습 슬롯, 화면 전체의 캡처 경로를 외부 파일 열기에 전용하지 않는다. 이 모듈은 승인된 실행 주체가 제공하는 아래 두 객체를 받는다. 작업 JSON에서 스크립트, 함수나 실행 파일을 불러오지 않는다.

`vg.tools.native_watchdog`의 `Watchdog(channel, plan, lease_sha, control).supervise()`는 별도 제어기에서 동작한다. `control.authorized(lease, plan)`은 독립 승인을 검사한다. `observe(timeout=...)`는 같은 세션의 최신 `session, pinned_target, state, engine_alive, healthy, meter_ok, engine_closed, provider_confirmed`를 반환한다. `request_stop(timeout=...)`와 `alert(reason, timeout=...)`는 같은 대상만 다루고 제한 시간을 지킨다. 새 대상 생성·재개 API는 없다. 외부 강제 차단 없이 이 감시 루프 하나만으로 상한을 보장할 수 없다.

`vg.tools.native_capture_host.serve_native`는 `serve_normal`이 호출하는 공통 호스트 루프다. 이 판본의 실제 호스트는 `NormalUI`만 허용한다. 감시기와 별도 프로세스에서 실행한다. 승인된 실행 주체가 이미 제공한 원본 세션에만 연결한다.

- `engine.authorized(lease, plan)`은 로컬 계약 외부에서 실제 세션, 어댑터 해시, 원본 프로그램과 허용된 기능을 확인한다. `engine.stop()`은 이 세션만 멱등적으로 닫는다.
- `engine.open_readonly(path, permit)`는 프로그램에서 지원하는 방법으로 지정 파일을 연다. 실제 선택한 `observed_first` 절대경로, `observed_open_ns` 단조 시각, `open_basis`의 `confirmed_file_selection`, 실제 확인한 `opened_order_sha256`, `opened_scope`, `opened_sections`와 `source_read_only=true`를 공통 상태에 추가한다. 경로는 메모리에서 대조하고 영수증에는 남기지 않는다. 파일 존재나 계획 재전송만으로는 열기를 증명할 수 없다.
- `engine.perform(op, args, number, permit)`는 `bind`, `play_1x`, `open_scoreboard`, `close_scoreboard`, `close_replay`만 담당한다. 입력 직전과 대기 중 `permit()`을 확인하고 반환된 초 이내에만 동작한다. 점수판을 여는 입력 직전의 단조 시각을 `input_ns`에 추가한다. 입력을 지연시키거나 다시 보내지 않는다. 공통 상태는 `state, ready, window, speed, seek_id, source_open`이다. 이 경로에서는 `speed=1`, `seek_id=0`을 유지한다.
- `engine.read_ui(image)`는 해당 화면의 픽셀만 받는다. 예상 단계·시간·점수는 전달하지 않는다. 결과에는 `source_open, stage, ready, hud_second, playhead_second, scrubber_total, result_second, terminal_cue, in_play_controls, rosters_checked, speed, seek_id, observed_record_us, record_basis`만 담는다. 실제 기록 커서가 따로 노출되지 않은 경우 `null`과 `not_exposed`를 쓴다. 디코더 시간이나 파일 끝을 화면 시계로 복사하지 않는다.
- 호스트는 `progress`, `burst`, `wait_result`의 재생 상태와 실제 화면 시각을 직접 감시한다. X11에서 전후 PID·클래스·부모·크기·가시성·초점을 확인한 1282×722 외곽의 1280×720 자식 창만 사용한다. 화면을 강제 전환하지 않는다. 호스트 원시 로그는 실행 주체가 보관하며 검토 자료에는 런타임 점검 해시와 판정만 넣는다.

| 동작 | 확인할 상태와 인수 | 최대 초 |
|---|---|---:|
| `bind` | `isolated_window` | 10 |
| `open_file` | `loaded`, 원본 순서 해시·범위·조각 수·읽기 전용 확인 | 240 |
| `play_1x` | `replay_hud`, 처음부터 재생, 첫 화면 0초 또는 1초 | 180 |
| `progress` | `replay_hud`, 지정한 직전 초까지 진행하여 조작부 표시 | 시간 예산과 진행 거리로 제한 |
| `open_scoreboard` | `mid_scoreboard` | 8 |
| `burst` | `mid_scoreboard`, 150ms 대기 후 다음 장, 목표+2초 또는 48장까지 | 12 |
| `close_scoreboard` | `replay_hud` | 8 |
| `wait_result` | `final_screen`, 실제 첫 종료 표지와 시간 | 남은 시간에서 정리 시간 확보 |
| `close_replay` | `closed`, `source_open=false` | 10 |

## 기존 무료 호스트를 고려할 때

1. 기존 대상의 소유권·상태와 명시적 재사용 승인을 먼저 확인한다. 새 인스턴스나 로그인, 유료 사용 없이 독립 중지 권한을 검증할 수 있어야 한다. 월 총량 대신 실제 잔여량을 기종·코어별 소모율에 맞게 환산하고 다른 사용량도 반영한다.
2. 제공자 상태·중지 경로가 불통이거나 대상이 꺼지면 감독자와 영수증도 함께 사라지는 구성은 배제한다. 단독 Codespace 내부 프로세스만으로는 이 조건이 충족되지 않는다. 외부 강제 종료와 종료 후 확인, 호스트와 같은 단조 시계를 공유하는 작업자·감시기, 별도 지속 저장 경로를 모두 검증해야 한다.
3. 게임의 외부 접속이 차단된 Linux 호스트에서 기본 보안 정책으로 측정하고 승인된 오프라인 부팅과 파일 열기 지원 여부를 확인한다. 과거 Windows 종료 화면 OCR, 관찰용 Linux 키트, 모의 종료 응답은 이 증거를 대신할 수 없다.
4. 모든 조건을 충족하면 한 경기만 진행한다. 1배속 시작, 42초의 두 관측, 45초 앞뒤 구간, 첫 종료 화면, 외부 중지 확인 순으로 검증한다. 하나라도 보류되면 그 사유와 실제 관측분을 남기고 재개하지 않는다. 별도 판독은 종료 확인 뒤에만 허용한다.

## 무상 오프라인 확인

```bash
python3 -B -m unittest tests.test_native_job tests.test_native_capture tests.test_native_watchdog \
  tests.test_screen_audit tests.test_screen_trace_check tests.test_wine_practice_control \
  tests.test_native_normal_binding
```

테스트는 임시 합성 VGR·화면과 모의 제공자만 사용한다. 실제 X11, 원본 클라이언트, 새 경기 수집, 제공자 인증과 강제 차단은 이 명령의 확인 범위에 포함되지 않는다.
