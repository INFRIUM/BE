# SHOCK 실측 연동 결과 확인 (HW → AI① → AI② → BE → FE)

- 작성일: 2026-12-10
- 대상: HW 담당, AI① 담당, AI② 담당, FE 담당
- 게시: [INFRIUM/AI-2#27 BE 확인](https://github.com/INFRIUM/AI-2/issues/27#issuecomment-7561961741)
- 받은 내용
  - [AI② SHOCK 등급·BE 전달 구현](https://github.com/INFRIUM/AI-2/issues/27#issuecomment-7560900074): `score_ratio` ≤1 정상, ≤2 주의, ≤3 경고, >3 위험. `shock_event_id` → `impact_event_id`, `start_at` → `impact_at`, `ai1_model: SHOCK`, `display.mode: GRADE`
  - [AI① 구간별 정리](https://github.com/INFRIUM/AI-2/issues/27#issuecomment-7560668978): SHOCK·B2 동시 발생 시 알림 수 합의 필요, SHOCK `start_at`은 1초 감지 창 기준
  - [HW 충격 자동 검출·B2 파형 품질](https://github.com/INFRIUM/AI-2/issues/27#issuecomment-7560810033), [AI① 답변](https://github.com/INFRIUM/AI-2/issues/27#issuecomment-7560862753): S1 150mm 유지 요청, 404는 AI① 재시작
  - FE 화면: SHOCK 위험 알림 표시 확인(메신저 캡처)
- 근거: BE 개발 DB(이벤트·알림·처리 이력), ngrok 요청 기록
- 관련: [SHOCK 결과 BE 전달 요청](2026-12-10-shock-event-to-be.md)

## 게시 내용


AI② SHOCK 등급·BE 전달(7560900074) 이후 BE 개발 DB, 요청 기록, FE 화면 기준 확인 결과입니다.

### 1. 결과
| 항목 | 결과 |
| --- | --- |
| BE 저장 | SHOCK 15건 (`DANGER` 6, `CAUTION` 9). 모두 `demo: false`, `ai1_model: SHOCK`, `display_mode: GRADE`, 사유·충격 ID 보존 |
| 알림 | `DANGER` 6건에만 생성(알림 id `6`~`11`), `CAUTION`은 이력만 |
| FE 알림 | 알림 표시, 읽음 저장 확인 |
| FE 처리 상태 | 알림 `6` `UNCONFIRMED` → `INSPECTING`, 이력에 `changed_by`(FE 로그인 사용자) 기록 확인 |
| FE 이벤트 상세 | 03:10:21 건(`45cad50a…`) 상세·전후 5분 1초 기록 조회 확인 |
| 전후 5분 1초 기록 | 15건 모두 550~598행, `COMPLETE` |
| 시각 정합 | 03:05:16 SHOCK와 같은 초의 BE 1초 기록에 최대 변화폭 8.5g 확인 |

### 2. 확인이 필요한 점 (발표 전)
1. **충격 → BE 도착 지연:** 02:39 충격은 25분 뒤, 03:10 충격은 7분 30초 뒤 BE에 도착했습니다(점점 줄어드는 중). 같은 시각 HW → BE 1초 기록은 0~8초 지연이었습니다. 발표에서 충격 직후 알림이 뜨려면 SHOCK 1초 요약 송신(HW → AI①), AI① 판정, AI② 전달 중 어디에서 밀렸는지 확인 부탁드립니다. (HW·AI①·AI②)
2. **한 번 타격에 여러 건:** 03:05:13~03:05:31 18초 사이에 4건(`CAUTION` 1, `DANGER` 3)이 생겨 알림이 3개 떴습니다. 03:10:21·03:10:32도 2건입니다. 1타격 = 1알림이 되려면 묶음 기준(현재 2초) 조정이 필요해 보입니다. (AI①)
3. **작은 `CAUTION` 9건:** 배수 1.0~1.9로 임계값 근처입니다. 실제 타격인지 주변 진동인지 확인 부탁드립니다. 알림은 없지만 FE 이력에 남습니다. (AI①)
4. **포화:** 03:05:16 1초 기록에서 포화 샘플 8개(±8g)가 있었습니다. (HW)
5. **03:18 이후 수신 중단:** `AI_STATUS`(마지막 03:18:48)와 HW 1초 기록(마지막 03:19:02)이 함께 끊겼습니다. BE와 FE 조회는 정상입니다. 시험을 마치고 끈 것인지 확인 부탁드립니다. (HW·AI②)
