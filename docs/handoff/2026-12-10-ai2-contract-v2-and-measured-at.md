# AI② 계약 v2 수정안 회신, `measured_at` 추가, FE 남은 질문 전달

- 작성일: 2026-12-10
- 대상: AI② 담당, AI① 담당, HW 담당, FE 담당
- 게시
  - [INFRIUM/AI-2#27 BE 회신](https://github.com/INFRIUM/AI-2/issues/27#issuecomment-7555775253): 계약 v2 수정안 동의, BE 요청
  - [INFRIUM/HW#3 `measured_at` 안내](https://github.com/INFRIUM/HW/issues/3#issuecomment-7555893335)
  - [INFRIUM/FE#3 AI② 남은 질문 전달](https://github.com/INFRIUM/FE/issues/3#issuecomment-7555894081)
- 받은 내용
  - [AI② 답변](https://github.com/INFRIUM/AI-2/issues/27#issuecomment-7555347539): [답변 문서](https://github.com/INFRIUM/AI-2/blob/f543fe4/docs/comments/ISSUE27_AI2_INTEGRATION_REPLY_2026-12-10.md), [계약 v2 초안](https://github.com/INFRIUM/AI-2/blob/f543fe4/docs/AI2_BACKEND_JSON_CONTRACT_v2_DRAFT.md)
  - [HW의 AI① 질문 답변](https://github.com/INFRIUM/AI-2/issues/27#issuecomment-7555403338), [AI① 파트별 답변](https://github.com/INFRIUM/AI-2/issues/27#issuecomment-7555501347)
  - [HW#3 후속 계획](https://github.com/INFRIUM/HW/issues/3#issuecomment-7555417928)
- 관련: [시각 기준과 충격 이벤트 식별자](2026-12-09-impact-time-and-id.md), [FE 알림 API 변경](2026-12-10-fe-alert-auth-change.md), BE PR #7 커밋 `507f62e`

## 1. 받은 내용 요약

### 확정된 공통 규칙 (AI①·AI② 동의)

- 충격 이벤트 키는 `impact_event_id`다. Pi4가 UUID로 만들고, AI① → AI② → BE까지 값을 바꾸지 않는다.
- 공통 시계는 Pi4 UTC다. `impact_at`은 HW가 만들고, AI①과 AI②는 그대로 넘긴다. 시각은 ISO 8601 UTC `Z` 형식에 밀리초까지 쓴다.
- 정렬 기준은 `impact_at`이다. 교량의 마지막 판정은 `impact_at`이 더 늦은 결과가 들어올 때만 바꾼다.
- `AI1_STATUS`(10초 주기)는 AI②를 거쳐 BE로 온다. BE는 교량별 마지막 상태 시각만 갱신한다.
- AI①은 BE와 직접 주고받지 않는다.

### AI② → BE 형식 (계약 v2 수정안 3-3, 3-4절)

| 메시지 | 내용 |
| --- | --- |
| `GRADE_EVENT` | 판정 1건마다 `POST /api/v1/ai2-hw-grades/ingest/`를 1회 보낸다. `events[]`에 1건이 들어 있다. |
| `AI_STATUS` | 10초마다 보낸다. `events`는 비어 있고 `bridges[]`에 `ai_status_at`, `ai1_state`가 있다. |

- `GRADE_EVENT`의 이벤트 필드: `impact_event_id`, `bridge`, `ai1_model`, `ai1_model_version`, `impact_at`, `judged_at`, `graded_at`, `score_ratio`, `risk_score`, `risk_level`, `risk_level_ko`, `hold_code`, `reason`
- `GRADE_EVENT`에는 교량별 `display`, `models`도 함께 온다.
- `ai1_state` 값: `OK` / `BASELINE_COLLECTING` / `ERROR`
- BE가 응답하지 않거나 `5xx`를 주면 AI②는 1, 2, 4, 8…초 간격으로 다시 보낸다(최대 60초 간격). 보내지 못한 결과는 AI②가 보관한다.

### HW 답변

- `measured_at`은 ESP32 1초 계측 구간이 끝난 시각을 UTC로 바꾼 값으로 정의한다.
- 전송 대기 기록은 100건씩 처리하고, 그다음 10초 자동 전송으로 넘어간다. 이어서 30분 시험과 장애 시험을 하고 결과를 HW#3에 공유한다.
- 원시 파형은 ESP32 순환 버퍼에서 잘라 Pi4가 CSV로 만든다. 감지 기준은 실측 데이터를 보고 정한다.
- 현재 센서 설정: MPU6050, 약 195Hz, ±2g, `DLPF_CFG` 3(약 44Hz). AI①은 500Hz, `DLPF_CFG` 1, ±4g를 권장했다.

## 2. BE 회신: AI-2#27

- 수정안 3-3, 3-4에 동의했다. 수신 경로는 `POST /api/v1/ai2-hw-grades/ingest/`로 확정했다.
- BE 응답 규칙:

| 경우 | 응답 |
| --- | --- |
| 처음 받은 `impact_event_id` | `201` |
| 같은 키, 같은 내용 | `200` (`duplicate: true`) |
| 같은 키, 다른 내용 | `409` |
| 형식 오류 | `400` |
| 토큰 오류 | `401` |
| `AI_STATUS` | `200` |

- BE 요청:
  1. 실측 메시지에 BE `bridge_id`를 함께 넣는다. 합성 시연의 `BOX`/`TRUSS`는 BE가 시연 전용 교량에 연결한다.
  2. 상세 화면용 값(`hold_reason`, `ind_*`)을 선택 필드로 넘긴다.
  3. AI② 전용 토큰(`Authorization: Bearer`)은 BE가 메신저로 전달한다.
- 알림은 안 A 기준으로 구현한다. FE가 최종 결정한다.
- `ai_status_at`, `is_ai_stale`(60초)를 조회 API로 제공한다.
- 연동 테스트 2~6번에 참여한다.

## 3. BE 구현과 회신: `measured_at` (HW#3)

- HW 정의대로 1초 기록에 선택 필드 `measured_at`을 추가했다. 커밋은 `507f62e`, 마이그레이션은 `0008`이다. 개발 DB에도 적용했다.
- 시간대가 포함된 ISO 8601 문자열이어야 한다. 생략하거나 `null`이면 비워 둔다. 조회 응답에도 포함된다.
- 이미 보낸 기록에 나중에 `measured_at`을 붙여 다시 보내면 `409`가 된다. 그래서 `measured_at`은 새 기록부터 넣도록 안내했다.
- 충격 메타데이터에 BE `bridge_id`를 넣어 달라고 HW에 요청했다.

## 4. FE 전달: AI② 남은 질문 2개 (FE#3)

1. 실측 검증 전(`display.mode: HOLD`)에 들어온 `WARNING`·`DANGER`의 알림 여부. 안 A는 알림 없이 이력에만 표시하고, 안 B는 알림에 문구를 붙인다. BE는 안 A로 구현할 예정이다.
2. `ai_status_at`이 60초 넘게 갱신되지 않으면 "AI 연결 끊김"으로 표시할지.

- 정정: 같은 `impact_event_id`는 다시 처리하지 않으므로 판정은 바뀌지 않는다. 이벤트 1건에 알림은 최대 1건이다. "판정이 바뀌면 같은 알림을 갱신한다"던 이전 안내를 철회했다.

## 5. 이후 BE 작업

- 이상 이벤트 모델과 `POST /api/v1/ai2-hw-grades/ingest/` 구현: `GRADE_EVENT`, `AI_STATUS`, AI② 전용 토큰
- 교량별 AI 상태(`ai_status_at`, `ai1_state`, `is_ai_stale`)와 마지막 판정(`impact_at` 기준) 조회
- 이벤트 조회 API, 충격 전후 1초 기록 연결(`measured_at` 우선, 없으면 `received_at`), 알림 생성(안 A)
- 합성 시연 교량 연결(`BOX`/`TRUSS` → 시연 전용 교량)
- 기다리는 회신: AI②의 `bridge_id`·선택 필드 반영 여부, FE의 질문 1·2 답변
