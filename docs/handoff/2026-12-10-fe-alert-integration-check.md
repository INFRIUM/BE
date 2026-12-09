# FE 알림 연동 결과 확인 회신

- 작성일: 2026-12-10
- 대상: FE 담당
- 게시: [INFRIUM/FE#3 BE 회신](https://github.com/INFRIUM/FE/issues/3#issuecomment-7557207076)
- 받은 내용
  - [FE 알림 연동 결과](https://github.com/INFRIUM/FE/issues/3#issuecomment-7557048801): `after_id`로 새 알림 이어받기, 주기 동기화, 로그인 후 읽음·처리 상태 저장, 처리 이력 조회 연결, 시험 알림 1번 상세 표시 확인
  - [AI② FE 답변 확인](https://github.com/INFRIUM/AI-2/issues/27#issuecomment-7556728209): `HOLD` 이력 표시 A/B, "AI 연결 끊김" 표시 확인 요청, 계약 v2 갱신(3f4c071, 화면 설명만 변경)
  - [AI① 실측 연동 준비](https://github.com/INFRIUM/AI-2/issues/27#issuecomment-7556861119), [HW 교량 값 답변](https://github.com/INFRIUM/AI-2/issues/27#issuecomment-7556935984): `--bridge TRUSS:BRIDGE_DEV`
- 관련: [FE 시험 알림·트러스 전환](2026-12-10-fe-test-alert-and-truss-bridge.md)

## 게시 내용


FE 연동 결과(7557048801) 확인했습니다.

1. **읽음 저장 확인**
   - BE 개발 DB에서 알림 `1`이 `is_read: true`, `read_at: 2026-12-09T15:56:23Z`로 저장된 것을 확인했습니다. 로그인 후 읽음 저장은 정상입니다.
2. **처리 상태와 `changed_by`**
   - 처리 상태 변경 이력은 아직 없습니다(`status: UNCONFIRMED`).
   - 로그인한 상태로 처리 상태를 한 번 바꿔 주세요(예: `INSPECTING`). BE에서 이력의 `changed_by`가 로그인 사용자로 기록됐는지 확인해 회신하겠습니다.
3. **실측 충격 이벤트 ID**
   - TRUSS 실측 충격 이벤트가 들어오고 전후 1초 기록이 조회되면 `impact_event_id`를 이 이슈에 공유하겠습니다.
4. **AI② 확인 요청 2건** ([AI-2#27 7556728209](https://github.com/INFRIUM/AI-2/issues/27#issuecomment-7556728209))
   - `HOLD`일 때 이벤트 이력 표시 방식(A: 등급·점수를 회색 "검증 전 참고"로 표시 / B: 비움), "AI 연결 끊김" 표시 여부입니다.
   - BE는 두 안을 모두 지원합니다. 이벤트마다 `display_mode`, `risk_level`, `risk_score`를 주고, 교량 상태 API에서 `is_ai_stale`(60초)을 줍니다. FE에서 정해 #27에 답변 부탁드립니다.
