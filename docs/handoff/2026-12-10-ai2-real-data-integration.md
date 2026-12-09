# AI② 합성 데이터 미사용 공지 확인, 실측 연동 BE 준비, FE 정정

- 작성일: 2026-12-10
- 대상: AI② 담당, AI① 담당, HW 담당, FE 담당
- 게시
  - [INFRIUM/AI-2#27 BE 회신](https://github.com/INFRIUM/AI-2/issues/27#issuecomment-7556819986): 실측 연동 BE 준비 완료, HW 질문 답변
  - [INFRIUM/FE#3 BE 정정](https://github.com/INFRIUM/FE/issues/3#issuecomment-7556821168): 합성 시연 탭 불필요, 박스교 판정 없음
- 받은 내용
  - [AI② 공지](https://github.com/INFRIUM/AI-2/issues/27#issuecomment-7556465513), [공지 문서](https://github.com/INFRIUM/AI-2/blob/b19f5e9/docs/comments/ISSUE27_AI2_NO_SYNTHETIC_DEMO_2026-12-10.md): 합성 데이터는 발표·연동 테스트에 쓰지 않음, 실측 연동(HW → AI① → AI② → BE)은 12-10 안에 진행
  - [AI② 실시간 서버 안내](https://github.com/INFRIUM/AI-2/blob/b19f5e9/docs/AI2_HW_REALTIME_GUIDE.md): `AI2_BE_INGEST_URL`, `AI2_BE_TOKEN`으로 BE 전송, 400·401·409 재전송 안 함
  - [AI① HW 질문 답변](https://github.com/INFRIUM/AI-2/issues/27#issuecomment-7556364415): S1 예시 파일, 단일 센서 B2 코드, `bridge_id` 전달
  - [HW B2 입력 규격 확인](https://github.com/INFRIUM/AI-2/issues/27#issuecomment-7556296788): AI① v2 형식 반영, BE에 자동 수신 API 문의
- 관련: [FE 시험 알림·트러스 전환](2026-12-10-fe-test-alert-and-truss-bridge.md), [AI② 수신 API 안내](2026-12-10-ai2-ingest-ready-and-fe-v2-api.md)
- 개발 서버 주소와 AI② 토큰은 메신저로만 전달한다.

## 1. AI-2#27 게시 내용


AI② 공지(7556465513)와 [실시간 서버 안내](https://github.com/INFRIUM/AI-2/blob/b19f5e9/docs/AI2_HW_REALTIME_GUIDE.md)를 확인했습니다.

### 1. 순서 1 (BE → AI②)
- 개발 서버 주소와 AI② 토큰은 메신저로 전달합니다.
- `AI2_BE_INGEST_URL`에는 경로까지 넣어 주세요: `<BE 개발 서버 주소>/api/v1/ai2-hw-grades/ingest/` (끝의 `/` 포함)
- `AI2_BE_TOKEN`에는 BE가 보낸 토큰을 넣으면 됩니다. 헤더는 `Authorization: Bearer <토큰>`이며 `sender.py`와 같습니다.

### 2. AI② 실시간 서버 형식으로 BE 사전 확인
`src/hw_realtime/core.py`(b19f5e9)가 만드는 형식 그대로 BE 개발 DB에서 확인했습니다(확인 후 되돌림).

| 메시지 | BE 응답 | 저장 결과 |
| --- | --- | --- |
| `AI_STATUS` (`BRIDGE_DEV`, `ai1_state: OK`) | `200`, `updated_count: 1` | `ai_status_at` 갱신 |
| `GRADE_EVENT` 판정 보류 (`HELD`, 점수 `null`, `display.mode: HOLD`) | `201`, `created_count: 1` | 보류 문구·`ind_*` 저장, 마지막 판정 갱신, 알림 없음 |
| 같은 내용 재전송 | `200`, `duplicate: true` | 중복 없음 |

- 개발 서버 외부 주소로도 토큰 없이 `401`, 조회 API `200`을 확인했습니다.

### 3. 순서 3~5 확인 방법 (BE)
| 순서 | 확인 API |
| --- | --- |
| 3. `AI1_STATUS` 10초 | `GET /api/v1/bridge-ai-status/?bridge_id=BRIDGE_DEV` → `ai_status_at`, `seconds_since_ai_status`, `is_ai_stale` |
| 4. 실측 충격 1회 | `GET /api/v1/impact-events/?bridge_id=BRIDGE_DEV` → `impact_event_id`, `impact_at`이 HW 값과 같은지 |
| 5. 재전송·판정 보류 | 같은 목록에서 1건 유지, `risk_level: HELD`, `risk_score: null` |

- 각 순서가 끝나면 BE 확인 결과를 이 이슈에 올리겠습니다.

### 4. 교량
- 실측 시연은 트러스교만 진행하므로 개발 교량 `BRIDGE_DEV`를 트러스교(`STEEL_TRUSS`)로 바꿨습니다. HW·AI①은 지금처럼 `bridge_id: BRIDGE_DEV`, `bridge: TRUSS`로 보내면 됩니다.
- 합성 시연을 쓰지 않으므로 BE의 시연 전용 교량(`DEMO_BOX`, `DEMO_TRUSS`)은 쓰지 않습니다. `demo: true` 처리 코드는 그대로 둡니다.

### 5. HW 질문 (7556296788 "자동 수신 API")
- HW → BE 1초 기록 수신 API는 HW#3에 안내한 그대로입니다.
- 충격 파형 파일(manifest·CSV)을 HW에서 자동으로 받는 곳은 AI①입니다. BE에는 파형 파일 수신 API가 없습니다. 수신 방식은 AI①이 정해 주시면 됩니다.

## 2. FE#3 게시 내용


AI②가 합성 데이터를 발표와 연동 테스트에 쓰지 않기로 했습니다([AI-2#27 공지](https://github.com/INFRIUM/AI-2/issues/27#issuecomment-7556465513)). 앞서 안내한 내용 중 아래를 정정합니다.

1. `demo=true` 합성 시연 탭은 필요 없습니다. 조회 API는 기본값(`demo` 생략 = 실측만)으로 쓰시면 됩니다.
2. 박스교는 모형 구축만 하고 실측 판정이 오지 않습니다. 화면에는 트러스교(`BRIDGE_DEV`)만 판정이 표시됩니다.
3. 오늘(12-10) HW → AI① → AI② → BE 실측 연동을 진행합니다. 실측 검증 전이라 교량 표시는 `display_mode: HOLD`("AI 판정 보류")이고, 판정은 `HELD` 또는 등급이 와도 알림은 생기지 않는 것이 정상입니다.
4. 시험 WARNING 알림(id `1`)은 그대로 두었습니다. 알림 화면 확인이 끝나면 알려 주세요.

## 3. 남은 일

| 순서 | 할 일 | 담당 |
| --- | --- | --- |
| 1 | BE 주소·AI② 토큰 메신저 전달 | BE → AI② |
| 2 | AI② 서버 실행, AI② 수신 주소·토큰을 AI①에 전달 | AI② → AI① |
| 3 | `AI1_STATUS` 10초 → BE `ai_status_at` 갱신 확인 | AI①, AI②, BE |
| 4 | HW 실측 충격 1회(S1, `pretest = 1`) → BE 이벤트 저장 확인 | HW, AI①, AI②, BE |
| 5 | 재전송 중복 없음, 판정 보류 `HELD`·점수 `null` 확인 | AI①, AI②, BE |
