# FE 회신: 알림·이벤트 상세 연동과 #27 3~5번 FE 의견

- 작성일: 2026-12-10
- 대상: FE 담당, AI② 담당
- 게시
  - [INFRIUM/FE#3 BE 답변](https://github.com/INFRIUM/FE/issues/3#issuecomment-7555295720)
  - [INFRIUM/AI-2#27 3~5번 FE 의견 전달](https://github.com/INFRIUM/AI-2/issues/27#issuecomment-7555294849)
- 관련: [FE 공지](2026-12-09-fe-measurement-api.md), [시각 기준과 충격 이벤트 식별자](2026-12-09-impact-time-and-id.md)

## 1. FE 답변 (메신저)

FE 연동 현황:
- `/measurements/`, `/devices/`를 연결했다. `BRIDGE_DEV` 실측 데이터를 조회하는 것까지 확인했다.
- 1초 집계값을 Pi4 수신 시각 기준으로 표시한다.
- 기존 알림 목록과 클릭 이동이 있다. 여기에 AI② v2 이벤트 상세와 충격 전후 그래프를 붙일 예정이다.

FE 제안:
- 알림: `WARNING`, `DANGER`만 띄운다. `CAUTION`은 대시보드와 이력에 표시하고, `HELD`는 "AI 판정 보류"로 표시한다. 알림은 10초 간격으로 조회한다.
- 상세 그래프: `impact_at` 전후 5분의 1초 집계값을 그린다. 뒤쪽 구간이 덜 들어왔으면 받은 데이터만 그리고 "수집 중"으로 표시한다. 나중에 도착한 기록도 같은 이벤트에서 조회한다.
- #27 3~5번:
  - 판정 오래됨: 마지막 판정 후 24시간
  - 등급 색: 정상 초록, 주의 노랑, 경고 주황, 위험 빨강, 보류 회색
  - 디지털 트윈: 교량 이름 옆에 등급 표시
  - 합성 시연: 별도 탭과 배지로 구분
- 최소 테스트:
  - `after_id`로 11건 이어 받기. 지금 FE는 시간 범위로 다시 조회하는 방식이라 추가 작업이 필요하다.
  - 통신 끊김 30초 기준. 상태 전환 기준인지 화면 표시 기준인지 정할 필요가 있다.
  - `WARNING` 시험 이벤트로 알림 → 상세 → 읽음과 처리 상태 분리 확인

FE 요청:
- 알림의 `alert_id`, `event_id`
- 이벤트 단건과 보존 계측 조회 경로
- 수집 완료 필드
- 처리 상태 변경 API
- 읽음을 서버에 저장할지 여부

## 2. BE 회신: FE#3

### 알림
- BE는 `WARNING`, `DANGER`일 때만 알림을 만든다. 같은 충격에는 알림을 1건만 만든다.
- 판정이 `WARNING`에서 `DANGER`로 올라가면 같은 알림의 등급을 올리고 미읽음으로 되돌린다.

### 현재 구현된 알림 API (코드 확인)

| 용도 | API |
| --- | --- |
| 목록 | `GET /api/v1/alerts/?bridge_id=&status=&risk_level=&is_read=` (최신순) |
| 건수 | `GET /api/v1/alerts/summary/` |
| 읽음 | `POST /api/v1/alerts/{id}/read/`, `POST /api/v1/alerts/read-all/` |
| 처리 상태 | `POST /api/v1/alerts/{id}/status/` (`UNCONFIRMED` → `CONFIRMED` → `INSPECTING` → `RESOLVED`, 이력 저장) |
| 처리 이력 | `GET /api/v1/alert-histories/?alert_id=<UUID>` |

- 읽음과 처리 상태는 따로 바뀐다.
- 읽음은 서버에 저장하도록 권했다. 지금은 알림 단위로 저장되며 사용자별 구분이 없다.

### 구현 예정
- 알림 응답에 `impact_event_id`, `impact_at`, `risk_score`, `display_mode`, `bridge_id`를 추가한다. `after_id` 조회를 추가한다.
- 이벤트 조회 API:
  - `GET /api/v1/impact-events/`: `demo`는 기본 제외
  - `GET /api/v1/impact-events/{impact_event_id}/`
  - `GET /api/v1/impact-events/{impact_event_id}/measurements/`: 전후 5분, 조회할 때마다 시간 범위로 찾음
- 수집 완료 필드: `context.collection_status`
  - `COLLECTING`: 아직 구간 끝 이후 기록이 오지 않음
  - `COMPLETE`: `impact_at`+5분 이후 기록이 도착함
  - `INCOMPLETE`: `impact_at`+15분이 지나도 구간이 닫히지 않음
  - 함께 주는 필드: `window_from`, `window_to`, `received_rows`

### 최소 테스트 기준
1. `after_id=0&limit=5`로 id 1~5를 받고, `after_id=5`로 id 6~11을 받는다. 지금 바로 할 수 있다.
2. 통신 끊김: BE 상태 전환은 30초, 화면 표시는 전송 중단 후 40초 안이면 통과로 정했다. 지금 바로 할 수 있다.
3. `WARNING` 시험 이벤트: BE가 이벤트 API를 구현한 뒤 시험 이벤트를 넣는 명령을 준비한다.

## 3. BE 회신: AI-2#27 3~5번 (FE 의견 전달)

- 3번: 마지막 `impact_at`에서 24시간이 지나면 "판정 오래됨"으로 표시한다. 마지막 등급, 점수, 시각은 그대로 둔다.
- 4번: `NORMAL` 초록, `CAUTION` 노랑, `WARNING` 주황, `DANGER` 빨강, `HELD` 회색("AI 판정 보류"). 디지털 트윈에서는 교량 이름 옆에 표시한다. 알림은 `WARNING`, `DANGER`만 띄운다.
- 5번: 합성 시연은 별도 탭에 "합성 시연 (검증 아님)" 배지를 붙여 표시한다. BE는 `demo: true`를 기본 조회에서 뺀다.

## 4. 이후 BE 작업

- 이상 이벤트 모델, AI② 결과 수신 API, 이벤트 조회 API(위 경로)
- 알림을 이벤트에 연결하고 `after_id` 추가, 등급 상향 시 미읽음으로 되돌리기
- `WARNING` 시험 이벤트를 넣는 관리 명령
