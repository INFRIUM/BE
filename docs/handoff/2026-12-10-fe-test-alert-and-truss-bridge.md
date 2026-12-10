# FE 시험 WARNING 알림 준비, 알림 등급 상향 정정, 개발 교량 트러스 전환

- 작성일: 2026-12-10
- 대상: FE 담당 (교량 전환은 HW·AI② 참고)
- 게시: [INFRIUM/FE#3 BE 회신](https://github.com/INFRIUM/FE/issues/3#issuecomment-7556579065)
- 받은 내용: FE 답변(메신저). 로그인 토큰은 `Authorization: Token`으로 이미 전송, 비로그인 목록 조회 후 로그인 시 정수 `id`로 읽음 호출, 처리 상태는 별도 동작, 비로그인 알림 목록 `200`(빈 배열) 확인, `after_id`로 새 알림 수신, 같은 id의 등급 상향·읽음 초기화는 주기 조회로 확인 예정
- 관련: [FE 알림 API 변경](2026-12-10-fe-alert-auth-change.md), [AI② 수신·FE 판정 조회 API](2026-12-10-ai2-ingest-ready-and-fe-v2-api.md), BE PR #7 커밋 `b006106`

## 1. FE#3 게시 내용


FE 답변 확인했습니다. 로그인 토큰 처리, 비로그인 목록 조회, 로그인 후 정수 `id`로 읽음 호출, 처리 상태 분리 모두 BE 구현과 같습니다.

### 1. 시험 알림
- 개발 서버에 시험 `WARNING` 알림 1건을 넣었습니다. AI② 수신과 같은 코드로 저장했고, `reason`에 `[BE 시험]`이 붙어 있습니다.

| 항목 | 값 |
| --- | --- |
| 알림 `id` / `alert_id` | `1` / `adc55df9-6779-49a4-8823-8b714f5844e9` |
| `impact_event_id` | `772fadfa-3920-46f3-a55d-4f41cebaa94f` |
| 교량 | `BRIDGE_DEV` |
| 등급 / 점수 | `WARNING` / `62.4` |

- 시험용이라 충격 전후 1초 기록은 없습니다. `measurements`는 빈 배열이고 `context.collection_status`는 시각이 지나면 `INCOMPLETE`가 됩니다. 이벤트 상세 화면과 그래프 연결 경로만 확인해 주시면 됩니다.
- `DANGER`, 판정 보류(`HELD`), 검증 전 참고(`HOLD`, 알림 없음) 시험 데이터도 요청하시면 바로 넣겠습니다.

### 2. 확인 순서
1. `GET /api/v1/alerts/` (비로그인) → `id: 1`, `is_read: false`
2. 로그인 후 `POST /api/v1/alerts/1/read/` → `is_read: true`, `read_at`
3. `POST /api/v1/alerts/1/status/` 본문 `{"status":"INSPECTING","note":"..."}` → `status` 변경
4. `GET /api/v1/alert-histories/?alert_id=adc55df9-6779-49a4-8823-8b714f5844e9` → `from_status`, `to_status`, `changed_by`(사용자 정수 id), `changed_at`
5. `GET /api/v1/impact-events/772fadfa-3920-46f3-a55d-4f41cebaa94f/` → 이벤트 상세, `alert` 요약

### 3. 등급 상향과 읽음 초기화 (정정)
- 계약 v2에서는 같은 알림의 등급이 바뀌지 않습니다. 알림은 충격 이벤트 1건에 1건이고, 같은 `impact_event_id`의 내용은 바뀌지 않습니다(다른 내용이 오면 BE가 `409`로 거절).
- 더 높은 등급은 새 충격 이벤트로 오고 새 `id`의 알림이 생기므로 `after_id`로 받으시면 됩니다. 이전에 안내드린 "등급 상향 시 미읽음으로 되돌리기"는 v1 기준이라 구현하지 않았습니다.
- 주기적인 목록 조회는 다른 사용자가 바꾼 읽음·처리 상태를 맞추는 용도로만 쓰시면 됩니다.

### 4. 시연 교량
- 실측 시연은 트러스교만 진행하고 박스교는 모형 구축만 합니다. 실측 판정은 트러스교에서만 오고, 박스교는 AI② 합성 시연(`demo=true`, `DEMO_BOX`)으로만 보입니다.
- 시험이 끝나면 알려 주세요. 시험 알림과 이력을 정리하겠습니다.

## 2. BE 변경

- 시험 이벤트 명령 `python manage.py create_test_impact_event` 추가(`--level`, `--display HOLD`, `--minutes-ago`, `--cleanup`). 시험 이벤트는 `ai1_model=BE_TEST`로 구분한다.
- 실측 시연은 트러스교만 하고 박스교는 모형 구축만 한다. 이에 맞춰 개발 DB의 `BRIDGE_DEV`를 `STEEL_BOX`에서 `STEEL_TRUSS`로 바꾸고, 개발 서버 환경 변수에 `AI2_BRIDGE_ID_MAP=TRUSS=BRIDGE_DEV`를 설정했다. AI②가 `bridge_id` 없이 `bridge: "TRUSS"`만 보내도 `BRIDGE_DEV`로 저장된다.
- 시험 알림(id `1`)은 교량 전환 전에 넣어 원본 `bridge` 값이 `BOX`다. FE 시험이 끝나면 `--cleanup`으로 지운다.

## 3. 남은 일

| 항목 | 담당 | 상태 |
| --- | --- | --- |
| 시험 알림으로 목록 → 읽음 → 상태 변경 → 이력 확인 | FE | 진행 예정 |
| 시험 종료 후 시험 알림·이력 정리 | BE | FE 완료 알림 대기 |
| 알림 안 A 최종 확인 | FE | 회신 대기 |
