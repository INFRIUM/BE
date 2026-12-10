# SHOCK 충격 감지 결과의 BE 전달 요청 (FE 알림용)

- 작성일: 2026-12-10
- 대상: AI② 담당, AI① 담당, FE 담당
- 게시: [INFRIUM/AI-2#27 BE 요청](https://github.com/INFRIUM/AI-2/issues/27#issuecomment-7560533692)
- 받은 내용
  - [AI① SHOCK 감지 추가](https://github.com/INFRIUM/AI-2/issues/27#issuecomment-7559200775): 1초 요약값 5분 학습 후 임계 초과를 충격으로 감지, AI②에 `SHOCK_EVENT` 형식 제안
  - [HW SHOCK 연동 질문](https://github.com/INFRIUM/AI-2/issues/27#issuecomment-7559359214), [AI① 답변](https://github.com/INFRIUM/AI-2/issues/27#issuecomment-7559463465), [HW ±8g 적용](https://github.com/INFRIUM/AI-2/issues/27#issuecomment-7559614427)
  - [AI② SHOCK_EVENT 형식 동의](https://github.com/INFRIUM/AI-2/issues/27#issuecomment-7559390636), [AI② 수신 구현(로컬 검증, 운영 반영 전)](https://github.com/INFRIUM/AI-2/issues/27#issuecomment-7559934914)
  - [HW SHOCK 실측 결과](https://github.com/INFRIUM/AI-2/issues/27#issuecomment-7560306461): 02:39:00 KST 충격 AI① `anomaly=true`, B2 파형은 QC 실패로 격리
- 관련: [AI② 연동 순서 3](2026-12-10-ai2-integration-step3.md), [FE 조회 경로 변경 확인](2026-12-10-fe-path-change-check.md)

## 게시 내용


AI① SHOCK 감지(7559200775), AI② 수신 구현(7559934914), HW 실측 결과(7560306461)를 확인했습니다.

### 1. 현재 BE 상태 (2026-12-10 02:43 KST)
| 항목 | 결과 |
| --- | --- |
| HW 1초 기록 | 정상 수신 중 |
| `AI_STATUS` | 10초 간격 정상 (`BASELINE_COLLECTING`) |
| 실측 판정 이벤트(`GRADE_EVENT`) | 0건 |
| FE 알림 조회 | 정상 (`/alerts/?after_id=1`, `/bridge-ai-status/` 10초 주기) |

- 02:39:00 KST 충격은 AI① SHOCK에서 `anomaly=true`로 감지됐지만, B2는 QC 실패로 격리돼 `B2_RESULT`가 없습니다. SHOCK_EVENT는 AI② 운영 수신기 반영 전이라 AI①에 기록되고 있고, AI② → BE로 보내는 형식도 아직 없어 FE에 표시되거나 알림이 생길 경로가 없습니다.

### 2. 요청: SHOCK 결과를 기존 `GRADE_EVENT`로 BE에 보내 주세요
BE 수정 없이 바로 FE 알림까지 연결되는 방법입니다.

| `GRADE_EVENT` 필드 | SHOCK 값 |
| --- | --- |
| `impact_event_id` | `shock_event_id` |
| `impact_at` | `start_at` |
| `judged_at` / `graded_at` | AI① `judged_at` / AI② 판단 시각 |
| `bridge`, `bridge_id` | `TRUSS`, `BRIDGE_DEV` |
| `ai1_model`, `ai1_model_version` | `SHOCK`, `1.0` |
| `score_ratio` | `score_ratio` |
| `risk_score`, `risk_level` | AI②가 `score_ratio`로 정한 점수·등급 |
| `reason` | 예: `SHOCK S1 peak 1.47g / 임계 0.037g` |
| `bridges[].display.mode` | `GRADE` (알림 대상이 되려면 필요) |

- BE는 `demo: false` + `display.mode: GRADE` + `WARNING`·`DANGER`일 때 알림을 만들고, FE는 `/alerts/?after_id=`로 받습니다. `NORMAL`·`CAUTION`은 이력에만 남습니다.
- `impact_event_id`가 같으면 BE는 중복 저장하지 않습니다. B2 판정과 ID가 겹치지 않도록 `shock_event_id`를 그대로 써 주세요.
- 충격 전후 5분 1초 기록은 BE가 `impact_at`으로 찾아 FE 그래프에 함께 제공합니다.

### 3. 확인 부탁
1. **AI②:** 위 방식으로 보낼 수 있는지, SHOCK `score_ratio` → 등급 기준(경고·위험 경계)을 어떻게 둘지 알려 주세요.
2. **FE:** 알림이 오면 기존 화면 그대로 표시됩니다. 이벤트 상세의 `ai1_model: SHOCK`으로 B2 판정과 구분할 수 있습니다.

AI② 전송이 시작되면 BE에서 저장·알림 생성을 확인해 이 이슈에 올리겠습니다.
