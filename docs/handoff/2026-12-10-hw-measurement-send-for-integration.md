# HW 실측 연동 시 1초 기록 송신 요청

- 작성일: 2026-12-10
- 대상: HW 담당
- 게시: [INFRIUM/HW#3 BE 요청](https://github.com/INFRIUM/HW/issues/3#issuecomment-7557107912)
- 관련: [AI② 실측 연동 준비](2026-12-10-ai2-real-data-integration.md), [AI② 공지](https://github.com/INFRIUM/AI-2/issues/27#issuecomment-7556465513), BE PR #7 커밋 `fc955e2`(1초 기록 보관 정리 `prune_measurements`)

## 게시 내용


오늘(12-10) AI② 공지([AI-2#27 7556465513](https://github.com/INFRIUM/AI-2/issues/27#issuecomment-7556465513)) 순서 4의 S1 사전 계측 충격 때 요청드립니다.

1. **1초 기록 송신 함께 켜기**
   - 충격 시험 동안 Pi4 → BE 1초 기록 송신(`POST /api/v1/measurements/batch/`)도 켜 주세요.
   - BE는 충격 `impact_at` 전후 5분의 1초 기록을 FE 그래프로 제공합니다. 이 구간 기록이 없으면 그래프가 비고 수집 상태가 `INCOMPLETE`로 표시됩니다.
   - 충격 시각 전후 5분 이상 송신이 이어지도록 해 주세요.
2. **보관 중인 기록 재전송**
   - BE 개발 DB의 1초 기록은 현재 11행이고, 마지막 수신은 2026-12-09 14:05 UTC입니다.
   - 보관 중인 833행도 가능하면 보내 주세요. 같은 `event_id`로 보내면 중복 저장되지 않습니다.
3. **교량과 장치**
   - 실측 시연은 트러스교만 진행하므로 `BRIDGE_DEV`를 트러스교로 바꿨습니다.
   - 장치 `20:E7:C8:65:D8:FC`와 토큰은 그대로 쓰시면 됩니다. manifest의 `bridge_id`도 `BRIDGE_DEV`입니다.
4. **`measured_at` (선택)**
   - 넣어 주시면 충격 시각과 1초 기록의 정렬이 더 정확해집니다.
5. **시험 결과**
   - 30분 연속·장애 시험 결과를 이 이슈에 올려 주시면 BE에서 누락·중복·지연을 점검해 회신하겠습니다.
6. **"자동 수신 API" 질문(7556296788)**
   - [AI-2#27 7556819986](https://github.com/INFRIUM/AI-2/issues/27#issuecomment-7556819986) 5절에 답변했습니다. 충격 파형 파일은 AI①이 받습니다.
