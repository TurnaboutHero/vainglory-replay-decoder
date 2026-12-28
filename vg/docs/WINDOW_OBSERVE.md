# 창 리플레이의 로컬 상태 관측기

소스 체크아웃에서 쓰는 선택형 연구 도구다. 공개 패키지와 기존 호스트의 인증·녹화·승인 정책은 그대로 유지한다. 실행 명령은 로컬 파일만 읽는다. 실제 클라이언트 실행, 로그인, 키·마우스 입력, 포커스 이동, 슬롯 교체, 시점 이동과 배속 변경 기능은 없다.

## 첫 실행

Python 3.12 이상과 Pillow를 사용한다. 빈 출력 경로를 지정한다. 상위 디렉터리 기호와 심볼릭 링크는 허용하지 않는다.

```sh
python -m vg.tools.window_observe demo observe-example
python -m vg.tools.window_observe run observe-example/series.json review-example --profile observe-example/profile.json --open-at 42 --capture-at 45
python -m vg.tools.window_observe benchmark
python -m vg.tools.window_observe benchmark --manifest observe-example/series.json --profile observe-example/profile.json --rounds 3
python -m unittest -v tests.test_window_observe
```

`demo`는 합성 PNG 81장, 보정용 PNG 7장, 입력 목록과 보정 규칙을 만들고 `review/trace.json`에 결과를 기록한다. 같은 자료로 `run`을 실행하면 별도 폴더의 `trace.json`에 기록한다. 예제의 0번 기준 중간 후보는 50번, 종료 후보는 72번이다. 실제 입력과 증거 영수증은 없다. 시간은 가상의 100ms 간격이며 프로그램이 대기하면서 실행하지 않는다.

`benchmark` 단독 실행은 같은 합성 일정에서 두 방식이 상태를 알아차리는 시각을 비교한다. `desktop_auto.py`에 문서화된 한 번의 2초 대기, `screen_ingest.capture_series`의 기본 3초 지연과 1초 간격을 적용한다. 한 번의 촬영이 너무 이르면 `null`이다. 모델이나 사람의 확인 시간은 더하지 않는다. `--manifest`가 있는 측정은 실제 로컬 단조 시계로 판독기 초기화와 디코딩 후 판독 시간을 분리한다. 창 수집, 디스크, 해시, PNG 해제, 실행 중 FPS는 이 측정에 들어가지 않는다. 최대 128장, 총 9천만 픽셀이다.

## 기존 창 캡처를 다시 읽는 방법

```sh
python -m vg.tools.window_observe run private-window/series.json review-new --profile calibration/profile.json --limit-ms 30000
```

- 기존 `screen_ingest.capture_series`의 `vg.window-sample-series.v1`에서 완료된 목록만 읽는다. 기존 형식은 PID만 보관하므로 조작 제안을 차단한다. 창과 경기의 소유권을 자동 확정하지 않는다.
- `demo`가 생성한 `vg.window-observer-series.v1`은 같은 시간과 파일 필드를 유지한다. 최상위 `kind`는 `fixture` 또는 `retained_window`다. 각 행에는 0부터 증가하는 `index`, `foreground`, `alive`와 고정된 `pid`, `hwnd`, `generation`, `replay_scope`가 필요하다. 뒤 네 항목은 최상위 값과 일치해야 한다. `generation`은 Windows 프로세스 생성 FILETIME의 정수다. 신뢰할 수 있는 수집기에서 관측한 값만 써야 한다. 없는 메타데이터를 만들어 채우지 않는다.
- 원본 PNG와 목록은 같은 폴더에 둔다. 단일 8비트 RGB PNG, 160×90 이상, 4096×2400 및 840만 픽셀 이하, 장당 24MiB 이하를 받는다. 단순 파일명과 원본 SHA-256을 확인한다. 임의 크기 변경과 데스크톱 대체 캡처는 하지 않는다.
- `--open-at`과 `--capture-at`은 표시된 초 단위의 선택형 한 쌍이다. 시각이 지나도 보간하거나 뒤늦게 조작하지 않는다. 둘을 생략하면 첫 안정된 점수판을 보존 대상으로 고르고 조작을 제안하지 않는다.
- `--replay private-input/match.0.vgr`는 보관 화면과의 대조를 위한 선택 옵션이다. 실제 원본 번호열의 범위를 `screen_validation._scope`로 재확인한다. 합성 예제에는 사용할 수 없다. 범위만으로 실제 화면과 해당 경기의 연관성을 증명할 수 없다.

## 판독기와 보정

기본 판독기는 기존 `native_replay_pixels.Pixels`의 1280×720 영어 화면 규칙을 쓴다. 해당 Linux libtesseract 및 eng 데이터가 필요하다. 시계의 같은 영역·배율·처리 옵션에서 밝기 픽셀이 완전히 같을 때만 이전 판독을 재사용한다. 1x와 EXIT REPLAY 두 고정 글자에는 추가로 밝기 마스크 일치, 원본 대비 최대 8단계 차이, OCR 점수 90 이상과 최대 네 번의 재사용 한도를 적용한다. 보정된 패널이 없으면 이 판독기로 종료를 확인할 수 없다. 프로그램 안에서 검증한 기존 `Panel`을 주입할 수 있다. 기본 판독기는 점수판 전용 버튼을 확인하지 못하므로 조작 제안을 만들지 않는다.

`--profile`은 운영체제에 의존하지 않는 Pillow 방식이다. `demo`의 `profile.json`은 형식 예시이며 실제 게임 보정값으로 쓸 수 없다. 허가된 로컬 PNG에서 독립적으로 읽은 라벨과 관심 영역을 등록한다.

1. `schema`는 `vg.window-templates.v1`, `size`는 실제 창 너비와 높이다. `boxes`에는 역할별로 왼쪽·위 포함, 오른쪽·아래 제외의 사각형을 지정한다. 이 값은 읽기에만 쓴다. 단일 역할에 여러 기준 화면을 등록할 수 있다.
2. `references`의 각 기준에는 같은 디렉터리의 `filename`, 원본 `sha256`, 실제로 보이는 항목만 적은 `labels`가 필요하다. 정적 표시에는 `true`, 시계에는 사람이 읽은 총 초를 준다. 서로 다른 역할의 영역은 겹치지 않아야 한다. 동일 위치에 교대로 표시되는 두 배속, 두 승패 배너, 평가·다시보기 쌍에는 같은 영역을 허용하되 템플릿은 달라야 한다.
3. 기본은 각 영역의 밝기 픽셀이 정확히 같을 때만 인식한다. `digit_columns`에서 개별 시계 역할에 4 또는 5를 지정하면 고정 폭 `M:SS` 또는 `MM:SS`의 문자별로 대조한다. 너비가 글자 수로 나누어져야 한다. 시계별 사전은 독립이다. 낯선 숫자, 겹친 영역, 배경 변화와 불분명한 문자는 보류하거나 입력을 거절한다. `hud_second`, `playhead_second`, `scrubber_total`, `panel_second`의 값을 서로 복사하지 않는다.
4. `home_brand`와 `home_menu`, `load_caption`과 `load_track`, `crash_dialog`와 `crash_title`은 각각 한 쌍이다. 재생은 `speed_1x`, `pause`, `exit_replay`에 시계 일치가 필요하다. 중간 판은 양쪽 `board_left`, `board_right`, `close`와 별도 패널 시계가 추가로 필요하다. 종료 후보에는 양쪽 판, `close`, `rate`, 승패 배너 중 하나, 결과 시각, 재생 제어와 `replay_button`의 부재가 필요하다. 종료 전에 안정된 재생 화면도 있어야 한다. 배속 위반이나 다시보기 버튼이 감지되면 중지한다.
5. 이 도구가 제안하는 `open_scoreboard`에는 별도의 `show_board` 표시가 필요하다. 이후 점수판을 관측하고 목표 초와 닫기 표시를 재확인한 경우에만 `close_scoreboard`를 제안한다. 원래 열려 있던 판은 닫도록 제안하지 않는다. 권한·선수 명단·버튼 의미를 화면 유사성으로 인증할 수 없다.

## 상태와 증거

`engine.Observer.run`은 `Source.take(deadline_ms)`, `Clock.now_ms()`, `Reader.inspect(image)`를 주입받는다. `Advice.recommend`는 기본 `MockAdvice`와 같은 기록 전용 인터페이스다. 명령 전송과 수락이라는 개념은 없다. `observed_after_advice`는 관측 순서만 기록한다.

두 개 이상의 서로 다른 픽셀 해시와 최소 120ms가 필요하다. 목표 시각도 다시 확인한다. 저신뢰·불명확 상태에서는 즉시 제안을 막고 1.5초 후 중지한다. 효과 미관측은 2.5초, 시계 정체는 5초, 새 화면 허용 나이는 350ms, 허용 표본 간격은 1초다. 기본 전체 한도는 30초와 1,200장이다. 파일 재생의 한도는 기록된 단조 시각에 적용한다. 실제 연산 시간은 `runtime_us`로 따로 표시한다. 화면 시각의 역행, 1초 초과 점프, 두 시계 불일치, 다른 창, 포커스 상실, 프로세스 소실, 출처 변경은 중지 사유다. 종료·충돌 원인을 확인할 수 없는 프로세스 소실은 `crash_or_exit`로 남긴다.

종료 코드 0은 명시적 종료 화면 **후보** 확인을 뜻한다. 그 외 관측 중지는 2다. 파일 끝, 시간 슬라이더 끝, 충돌은 종료 판정의 근거가 되지 않는다. `trace.json`의 행에는 원본 PNG와 RGB 픽셀 SHA-256, 관측 순번, UTC, 단조 경과 시간, 표시 시각들, 상태, 판독 비용과 보류 사유가 있다. 기록 시각과 서버 틱은 확인하지 않는다. 원본 파일은 복사하지 않는다.

명시한 원본 범위가 일치하고 안전 중지가 없을 때만 선택된 단계에 대해 기존 `screen_validation.prepare`와 `_validate`로 `vg.screen-capture-receipt.v1`을 작성·재검증한다. 종료 없이 파일이 끝나도 앞서 확인한 중간 후보는 검토할 수 있다. `trace.json`에 있는 영수증 해시와 해당 원본 PNG를 같이 보관한다. 선언된 시각과 단계의 독립 검토, 명단과 팀 매핑, 기존 별도 전사와 비교 절차가 여전히 필요하다. `accepted_for_index`는 항상 거짓이다. 원본 및 식별 가능한 출력은 공개 저장소에 넣지 않는다.

## Windows 경계

`window.WindowSource`는 별도 승인된 호스트용 캡처 전용 API다. 이 CLI에서 실행할 수 없다. 실제 소유자가 미리 고정한 PID, 프로세스 생성 시각, HWND, 크기, 경기 범위, 중지 이벤트, 전용 PNG 수신기와 관측 간격이 필요하다. `screen_validation._foreground`의 기본 데스크톱과 실행 파일 검사를 양쪽에 사용한다. 창이 보이고 가려진 가상 데스크톱에 없으며 동일한 사각형인지 재검사한다. `windows_window_capture.normalize_window_rect`만 재사용하고 실제 픽셀은 `ImageGrab.grab(window=hwnd)`로만 받는다. 창 전용 모드를 지원하는 Pillow가 필요하다.

관측 간격은 50–1,000ms 범위에서 현장 측정 후 지정한다. 대기는 취소 가능한 다음 관측 시각 또는 마감까지다. 네이티브 호출 자체가 반환되지 않는 상황은 이 루프에서 선점할 수 없다. 독립 중지 감독과 실제 창의 정상 실행·파일 선택·세션 일치 확인은 외부 호스트가 맡아야 한다. 이 구현은 기존 `native_normal_ui`의 승인·소스·단계·명단·정지 검사를 대체하거나 우회하지 않는다.
