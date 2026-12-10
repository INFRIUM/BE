# AI① 전문 모델 정보·적합성 평가 전달 요청

- 작성일: 2026-12-10
- 대상: AI① 담당 (AI② 담당 참고)
- 게시: [INFRIUM/AI-2#27 BE 요청](https://github.com/INFRIUM/AI-2/issues/27#issuecomment-7571940747)
- 받은 내용
  - FE 문의(메신저): 전문 모델 관리 화면 연동용 모델 목록·교량별 적합성 평가 조회 요청
  - [BE → FE 조회 API 안내](https://github.com/INFRIUM/FE/issues/3#issuecomment-7571892666)
- 근거: 발표 자료 04. AI①(후보 모델 A~D)·05. BE(전문 모델 관리 설계안), BE 개발 DB(`bridge-ai-status`의 `models[]`)
- 관련: [FE 전문 모델 관리 조회 API 안내](2026-12-10-fe-expert-model-api.md)

## 게시 내용


### [BE] 전문 모델 관리 화면용 모델 정보·적합성 평가 전달 요청

FE 전문 모델 관리 화면에 쓸 조회 API(`/api/v1/expert-models/`, `/api/v1/model-evaluations/`)를 BE에 반영했습니다. 현재 값은 발표 자료와 #27 합의 내용을 기준으로 BE가 등록한 것이어서, AI① 기준으로 확인과 보완을 부탁드립니다.

#### 1. 현재 BE 등록 내용
| `model_id` | 이름 | 버전 | 역할 | 상태 | 적용 교량 |
| --- | --- | --- | --- | --- | --- |
| `B2` | 자유 진동 고유진동수 이상탐지 | `1.0` | 주 모델 | 운영 적용 | `BRIDGE_DEV` |
| `SHOCK` | 충격 감지 | `1.0` | 보조 모델 | 운영 적용 | `BRIDGE_DEV` |
| `A_TRUSS` | AR + 마할라노비스 거리 (HBTA 철도 트러스교) | 미정 | 주 모델 | 개발 중 | 없음 |
| `B_TRUSS` | TCN-GAT 오토인코더 (Old ADA 강트러스교) | 미정 | 주 모델 | 개발 중 | 없음 |
| `C_TRUSS` | 온도 보정 + Z 관리도 (Vänersborg 철도 트러스교) | 미정 | 주 모델 | 개발 중 | 없음 |
| `D_BOX` | 조건부 PCA + MEWMA (함부르크 PC Box교) | 미정 | 주 모델 | 개발 중 | 없음 |

B2·SHOCK 상세 값:
| 필드 | B2 | SHOCK |
| --- | --- | --- |
| `data_source` | HW 축소 트러스 모형 충격 후 원시 파형 | HW 1초 기록 요약값 |
| `algorithm` | 충격 후 자유 진동 고유진동수 변화 (`score_ratio`) | 1초 요약값 5분 기준 학습 후 임계 배수(`score_ratio`) 초과 감지 |
| `required_sensors` | 3축 가속도 1개 (S1, 150mm) | 3축 가속도 1개 (S1) |
| `applicable_conditions` | TRUSS 축소 모형, 충격 시험 | B2 보조, 충격 발생 시각 감지 |
| `validation_summary` | (비어 있음) | (비어 있음) |

`BRIDGE_DEV`의 적합성 평가는 "AI①이 B2를 선택"한 결과를 BE가 대신 1건 기록해 두었습니다(`source: BE_REGISTERED`, 판단 시각 없음).

#### 2. 요청 사항
1. **B2·SHOCK 내용 확인:** 위 상세 값이 맞는지, 고칠 부분이 있는지 알려 주십시오. SHOCK를 B2의 보조 모델로 둔 분류도 맞는지 확인 부탁드립니다.
2. **검증 요약(`validation_summary`):** B2·SHOCK 각각 화면에 표시할 1~2줄을 부탁드립니다. 예: 사용 데이터, 탐지율·오경보율, 검증 범위.
3. **B2 선택 근거:** `BRIDGE_DEV`에 B2를 고른 사유와 판단 시각을 알려 주시면 평가 기록의 `reason`·`evaluated_at`에 반영하겠습니다.
4. **후보 A~D:** 각 모델의 현재 상태(개발 중 / 검증 완료 / 적용 제외), 버전, 이름·데이터·필요 센서의 수정 사항을 알려 주십시오. 발표 자료의 비교 기준(Isolation Forest)도 목록에 넣어야 하는지 알려 주십시오.
5. **`models[]`에 B2 포함:** 현재 AI②가 보내는 `bridges[].models`에는 SHOCK만 있습니다(마지막 수신 03:18 KST, `hw_state_code: NOT_VALIDATED`). B2 항목과 `hw_state_code`도 함께 보내 주시면 평가 화면의 HW 검증 상태에 자동으로 표시됩니다. (AI② 참고)

#### 3. 이후 적합성 평가 전달 방식 (의견 요청)
지금은 BE가 대신 기록하고 있지만, 앞으로는 AI 판단 결과를 BE에 직접 저장하려고 합니다. AI①은 BE API를 호출하지 않으므로 기존처럼 AI② → BE 경로로 받는 안을 제안합니다.

```json
{
  "type": "MODEL_EVALUATION",
  "bridge_id": "BRIDGE_DEV",
  "evaluated_at": "2026-12-10T05:00:00.000Z",
  "decision": "APPLY",
  "recommended_model_id": "B2",
  "model_version": "1.0",
  "reason": "구조 형식 TRUSS, 충격 후 자유 진동 파형 확보 가능",
  "validation_status": "HW_SUITABLE"
}
```

- `decision`: `APPLY`(적합 모델 있음) / `HOLD`(판정 보류, `recommended_model_id`는 `null`)
- BE는 받을 때마다 기록을 추가하고, FE에는 최신 건을 먼저 보여 줍니다.
- 이 형식과 경로(AI② 경유 또는 다른 방식)가 괜찮은지, 평가는 교량 등록 시 1회인지 주기적인지 알려 주십시오. 합의되면 BE 수신 API를 만들겠습니다.
