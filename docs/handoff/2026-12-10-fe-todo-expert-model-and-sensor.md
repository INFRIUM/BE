# FE 전문 모델 화면 연동 및 오늘 변경 사항 안내

- 작성일: 2026-12-10
- 대상: FE 담당
- 게시: [INFRIUM/FE#3 BE 안내](https://github.com/INFRIUM/FE/issues/3#issuecomment-7572308399)
- 받은 내용
  - [AI① SHOCK 실측 연동 확인 답변](https://github.com/INFRIUM/AI-2/issues/27#issuecomment-7571956139), [HW 센서 부착 결과](https://github.com/INFRIUM/AI-2/issues/27#issuecomment-7572015621): S1 X = 300mm(L/2), T2 X = 350mm·Z = +60mm, 충격 X = 225mm, S2 미설치, SHOCK 재학습 시작
- 근거: BE 개발 DB(전문 모델·알림·AI 상태, 2026-12-10 10:45 KST), FE 저장소 `FE-JUNGSU`(마지막 커밋 2026-11-26)의 `src/data/sensorPlacement.ts`
- 관련: [FE 전문 모델 관리 조회 API 안내](2026-12-10-fe-expert-model-api.md), [AI① SHOCK 답변 확인](2026-12-10-ai1-shock-answer-check.md)

## 게시 내용


### [BE → FE] 전문 모델 화면 연동 및 오늘 변경 사항 안내

오늘 BE·AI·HW 변경으로 FE에서 반영·확인할 내용을 정리했습니다. 상세는 [FE#3 전문 모델 API 안내](https://github.com/INFRIUM/FE/issues/3#issuecomment-7571892666), [AI-2#27 BE 확인](https://github.com/INFRIUM/AI-2/issues/27#issuecomment-7572164944)에 있습니다.

#### 1. 전문 모델 관리 화면 연동 (조회 API 반영 완료)
1. **경로** (로그인 없이 조회 가능)
   - 모델 목록: `GET /api/v1/expert-models/`
   - 모델 단건: `GET /api/v1/expert-models/B2/`
   - 교량별 적합성 평가: `GET /api/v1/model-evaluations/?bridge_id=BRIDGE_DEV`
   - 현재 적용 모델: `GET /api/v1/bridges/` 각 교량의 `applied_model_id` (`BRIDGE_DEV` = `"B2"`)
2. **화면 표시 기준**
   - 추천 모델 = 평가 응답 첫 건의 `recommended_model_id`, 적용 모델 = 교량의 `applied_model_id`
   - 평가 응답이 `[]`이면 'AI 평가 결과 대기'
   - 평가는 최신순으로 내려가므로 첫 건이 최신 결과입니다.
   - `source`가 `"BE_REGISTERED"`이면 'AI 선택 (BE 등록)'처럼 AI가 직접 보낸 결과와 구분해 주십시오. 현재 `BRIDGE_DEV` 평가 1건이 이 경우입니다.
   - `version`, `validation_summary`가 빈 문자열이면 '미정'으로 표시해 주십시오(A~D 후보 모델은 버전 미정).
   - `validation_status`가 `null`이면 '미확인'으로 표시해 주십시오.
   - `role`: `PRIMARY` 주 모델, `AUXILIARY` 보조 모델 (SHOCK는 B2의 보조 모델)
   - `status`: `DEVELOPING` 개발 중 / `VALIDATED` 검증 완료 / `OPERATING` 운영 적용 / `EXCLUDED` 적용 제외
3. **현재 등록 모델 (6개)**
   - `B2`(주, 운영 적용, `BRIDGE_DEV` 적용), `SHOCK`(보조, 운영 적용, `BRIDGE_DEV` 적용)
   - `A_TRUSS`, `B_TRUSS`, `C_TRUSS`, `D_BOX`(개발 중, 적용 교량 없음)
4. **오늘 수정한 값:** HW 센서 부착 결과에 맞춰 B2·SHOCK 필요 센서를 `3축 가속도 1개 (S1, 300mm L/2)`로 고쳤습니다(기존 150mm). 이미 화면에 받아 두셨다면 다시 조회해 주십시오.

#### 2. 디지털 트윈 센서 위치 확인 (HW 부착 결과)
| 항목 | 위치 |
| --- | --- |
| 교량 | TRUSS, `BRIDGE_DEV`, 경간 600mm |
| 가속도 S1 | X = 300mm (L/2), 폭 방향 중앙, 상판 하부 |
| 온도 T2 | X = 350mm, Z = +60mm |
| 충격 위치 | X = 225mm (3L/8) |
| S2 | 미설치 |

HW는 "FE와 협의한 기준"이라고 했지만, GitHub의 FE 코드(`FE-JUNGSU`, 11/26)는 150·300mm 기준이라 현재 화면과 맞는지 확인 부탁드립니다.

#### 3. 늦게 도착한 알림 `12` (확인 요청)
- 03:13 KST 충격의 SHOCK `WARNING` 판정이 09:33 KST에 BE에 도착해 알림 `12`가 생성됐습니다(약 6시간 20분 지연, 원인은 AI①·AI② 확인 중).
- 화면에서 새 알림처럼 보였을 수 있습니다. 알림 목록·상세에 알림 생성 시각(`occurred_at`)과 함께 충격 시각(`impact_at`)을 표시해 주시면 늦게 도착한 건을 구분할 수 있습니다.
- 알림 `12`는 현재 `UNCONFIRMED`·미읽음입니다. 처리 상태는 FE 판단대로 바꾸셔도 됩니다.

#### 4. SHOCK 재학습 중 화면 상태
- AI①이 센서 재부착으로 SHOCK 기준을 초기화해 `GET /api/v1/bridge-ai-status/?bridge_id=BRIDGE_DEV`의 `ai1_state`가 `BASELINE_COLLECTING`입니다.
- 약 5분(유효 300건) 학습이 끝나면 `OK`로 바뀌고, 그 뒤에 HW가 타격 시험을 합니다. 그 전까지 새 판정은 없는 것이 정상입니다.
- '기준 학습 중' 같은 문구로 표시하면 시연 때 혼동이 없을 것 같습니다.

#### 5. 타격 시험 때 FE 확인 요청
재학습 후 HW가 타격하면 아래를 확인해 캡처와 함께 알려 주십시오. BE 기록과 맞춰 AI-2#27에 정리하겠습니다.
1. 타격 1회에 알림이 1개만 뜨는지 (AI① 수정 반영 확인)
2. 알림이 뜬 시각 (충격 → 화면 표시까지 걸린 시간)
3. 이벤트 상세의 전후 5분 1초 기록 그래프 표시

#### 6. 요청 사항 (선택)
- FE 최신 코드를 GitHub(`FE-JUNGSU` 등)에 올려 주시면 BE에서 API 사용 부분을 같이 확인하겠습니다.
