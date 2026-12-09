# AI② 연동 순서 3 확인 (AI1_STATUS → BE)

- 작성일: 2026-12-10
- 대상: AI② 담당, AI① 담당, HW 담당
- 게시: [INFRIUM/AI-2#27 BE 확인](https://github.com/INFRIUM/AI-2/issues/27#issuecomment-7557264520)
- 관련: [AI② 실측 연동 준비](2026-12-10-ai2-real-data-integration.md), [HW 1초 기록 송신 요청](2026-12-10-hw-measurement-send-for-integration.md)
- BE 개발 서버 주소와 AI② 토큰은 메신저로 전달 완료.

## 게시 내용


AI② 공지(7556465513) 순서 3의 BE 확인 결과입니다.

| 항목 | 결과 |
| --- | --- |
| 교량 | `BRIDGE_DEV` (TRUSS) |
| `ai_status_at` 갱신 | 10초 간격 확인 (`2026-12-09T15:59:50.246Z` → `16:00:00.464Z`) |
| `ai1_state` | `BASELINE_COLLECTING` |
| `is_ai_stale` | `false` |

- 확인 API: `GET /api/v1/bridge-ai-status/?bridge_id=BRIDGE_DEV`
- 다음은 순서 4입니다. HW 실측 충격 이벤트가 BE에 저장되면 `impact_event_id`, `impact_at`, 판정 보류 저장 결과를 이 이슈에 올리겠습니다.
- HW 1초 기록은 보관분이 수신되고 있습니다(현재 2,011행, `2026-12-09 14:05~14:40Z`). 충격 그래프용으로 시험 시각 전후 5분 송신 유지 부탁드립니다(HW#3 7557107912).
