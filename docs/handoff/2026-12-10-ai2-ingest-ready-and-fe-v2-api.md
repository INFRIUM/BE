# AI② 수신 API 구현 완료 안내, FE 판정 조회 API 안내 (계약 v2 확정본)

- 작성일: 2026-12-10
- 대상: AI② 담당, AI① 담당(참고), FE 담당
- 게시
  - [INFRIUM/AI-2#27 BE 안내](https://github.com/INFRIUM/AI-2/issues/27#issuecomment-7556332779): AI② 수신 API 구현 완료, 연동 테스트 요청
  - [INFRIUM/FE#3 BE 안내](https://github.com/INFRIUM/FE/issues/3#issuecomment-7556333870): AI 판정 조회 API, 알림 안 A 최종 확인 요청
- 기준 계약: [AI② 계약 v2 확정본](https://github.com/INFRIUM/AI-2/blob/5a1a5b5/docs/AI2_BACKEND_JSON_CONTRACT_v2.md) (`schema_version: ai2-hw-grade-v2`)
- 관련: [계약 v2 수정안 회신](2026-12-10-ai2-contract-v2-and-measured-at.md), [FE 알림 API 변경](2026-12-10-fe-alert-auth-change.md), BE PR #7 커밋 `bbda0fa`, `899ee52`
- 개발 서버 주소와 AI② 전용 토큰은 메신저로 따로 전달한다(이 문서에는 적지 않는다).

## 1. AI-2#27 게시 내용


BE PR #7 커밋 `bbda0fa`, `899ee52`. 개발 서버 주소와 AI② 전용 토큰은 메신저로 전달합니다.

### 1. 수신
- `POST /api/v1/ai2-hw-grades/ingest/`, 헤더 `Authorization: Bearer <AI② 토큰>`
- `GRADE_EVENT`, `AI_STATUS` 모두 같은 경로입니다. `schema_version`은 `ai2-hw-grade-v2`(초안 값 `-draft`도 받음).

### 2. 응답 (계약 4-3과 같음)
| 경우 | 응답 본문 |
| --- | --- |
| 새 판정 | `201` `{"status":"received","message_type":"GRADE_EVENT","received_count":1,"created_count":1,"duplicate_count":0,"duplicate":false,"alert_count":0}` |
| 같은 ID + 같은 내용 | `200` (`created_count: 0`, `duplicate: true`) |
| 같은 ID + 다른 내용 | `409` `{"status":"error","code":"EVENT_CONFLICT","errors":{"impact_event_ids":[...]}}` |
| 형식 오류 | `400` `code: VALIDATION_ERROR`, `errors`에 필드 위치(예: `events[0].risk_score`) |
| 교량 식별 불가 | `400` `code: UNKNOWN_BRIDGE` (등록되지 않은 `bridge_id`) |
| 토큰 오류 | `401` |
| `AI_STATUS` | `200` `{"status":"received","message_type":"AI_STATUS","received_count":1,"updated_count":1}` |

- `events[]`가 여러 건이면 한 건이라도 오류·충돌이 있을 때 요청 전체를 저장하지 않습니다.
- `AI_STATUS`는 저장된 `ai_status_at`보다 이른 시각이면 갱신하지 않습니다(`updated_count: 0`).

### 3. BE 처리
- 교량: `bridge_id`로 찾습니다. 개발 교량은 `BRIDGE_DEV`입니다.
- 합성 시연(`demo: true`): `bridge_id`와 관계없이 `bridge` 값으로 시연 전용 교량(`DEMO_BOX`, `DEMO_TRUSS`)에 따로 저장합니다.
- 알림: `demo: false` + `display.mode: GRADE` + `WARNING`·`DANGER`일 때만 1건 생성합니다(계약 7절 1번).
- 마지막 판정은 `impact_at`이 더 늦을 때만 바꿉니다.
- `hold_text`, `hold_reason`, `ind_*` 6개는 저장해 FE 상세 화면에 제공합니다.

### 4. 연동 테스트
- 토큰을 받으시면 2·3·4·5·6번을 진행할 수 있습니다. 결과는 BE에서 `GET /api/v1/impact-events/?demo=all`, `GET /api/v1/bridge-ai-status/?demo=all`로 함께 확인하겠습니다.
- 4번(BE 중단 후 재전송)은 일정을 메신저로 맞춰 주세요.

## 2. FE#3 게시 내용


AI② 계약 v2 확정본([AI-2 문서](https://github.com/INFRIUM/AI-2/blob/5a1a5b5/docs/AI2_BACKEND_JSON_CONTRACT_v2.md) 5~7절)에 맞춰 BE 조회 API를 만들었습니다. 모두 로그인 없이 조회됩니다. AI②가 실제로 보내기 전이라 지금은 빈 목록입니다.

### 1. 경로
| 용도 | API |
| --- | --- |
| 교량별 AI 상태·마지막 판정 | `GET /api/v1/bridge-ai-status/?bridge_id=BRIDGE_DEV` |
| 이벤트 목록 | `GET /api/v1/impact-events/?bridge_id=&risk_level=&from=&to=&after_id=&limit=` |
| 이벤트 단건 | `GET /api/v1/impact-events/{impact_event_id}/` |
| 충격 전후 1초 기록 | `GET /api/v1/impact-events/{impact_event_id}/measurements/` |
| 합성 시연 탭 | 위 목록·상태 API에 `demo=true` (기본은 실측만, `demo=all`은 전체) |

### 2. 화면 규칙과 필드 대응
| 화면 | 필드 |
| --- | --- |
| 교량 등급 배지 | `bridge-ai-status`의 `display_mode`(`GRADE`/`HOLD`/`DEMO`), `latest_event.risk_level`·`risk_score` |
| 판정 이력 없음 | `latest_event`가 `null` |
| 판정 오래됨 (24시간) | `latest_event.impact_at` 기준으로 FE에서 계산 |
| AI 연결 끊김 (60초) | `is_ai_stale`이 `true` (상태를 받은 적이 없어도 `true`), 참고 `seconds_since_ai_status` |
| 판정 보류 | `risk_level: HELD`, `risk_score: null`, 문구 `hold_text` (예: "자유 진동이 짧아 판정 보류") |
| 검증 전 참고 표시 | 이벤트의 `display_mode`가 `HOLD` |
| 상세 지표 | `indicators` (`ind_f1_hz` 등), `reason`, `hold_reason` |
| 수집 중 표시 | 단건 `context.collection_status`: `COLLECTING` / `COMPLETE` / `INCOMPLETE`, `received_rows` |
| 알림과 연결 | 이벤트의 `alert`(`id`, `alert_id`, `status`, `is_read`), 알림 목록의 `impact_event_id` |

- 충격 전후 1초 기록은 `measured_at`(없으면 `received_at`) 기준 ±5분이며, 늦게 들어온 기록도 다시 조회하면 포함됩니다.
- 합성 시연 이벤트에는 알림이 생기지 않고 충격 전후 1초 기록도 없습니다(빈 배열, `collection_status: NOT_APPLICABLE`).

### 3. 확인 요청
- **알림 안 A 최종 확인:** 실측 검증 전(`display_mode: HOLD`)에는 `WARNING`·`DANGER`여도 알림을 만들지 않고 이력에만 "검증 전 참고"로 보여 주는 방식입니다. 계약 v2 9절에 FE 최종 확인 항목으로 남아 있습니다. 이대로 진행해도 되는지 답변 부탁드립니다.
- AI② 합성 시연 120건(연동 테스트 6번)이 들어오면 `demo=true` 탭으로 표시를 함께 확인하겠습니다.

## 3. 남은 일

| 항목 | 담당 | 상태 |
| --- | --- | --- |
| AI② 토큰 발급(`python manage.py issue_service_token --name AI2`)과 메신저 전달 | BE | 대기 |
| 연동 테스트 2~6번 | AI②, BE | 토큰 전달 후 |
| 알림 안 A 최종 확인 | FE | 회신 대기 |
| HW 30분 연속·장애 테스트 결과 확인(`check_measurements`) | HW, BE | HW#3 게시 대기 |
| 1초 기록 보관 정리 작업(24시간, 충격 구간 보호) | BE | 미착수 |
