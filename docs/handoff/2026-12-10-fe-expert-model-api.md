# FE 전문 모델 관리 조회 API 안내

- 작성일: 2026-12-10
- 대상: FE 담당
- 게시: [INFRIUM/FE#3 BE 안내](https://github.com/INFRIUM/FE/issues/3#issuecomment-7571892666)
- 받은 내용
  - FE 문의(메신저): 전문 모델 관리 화면 연동용 조회 API 요청. 모델 목록(`model_id`, `name`, `version` 외 선택 필드), 교량별 모델 적합성 평가(`bridge_id`, `decision`, `recommended_model_id`, `reason`, `validation_status`, 최신 구분 시각, 없으면 `[]`), 교량 조회의 `applied_model_id`, `BRIDGE_DEV` 응답 예시
- 근거: 발표 자료 05. BE(전문 모델 관리 설계안), 04. AI①(후보 모델 A~D), AI-2#27(B2·SHOCK)
- 관련: [백엔드 명세 2.11.2·6.4.1](../BACKEND.md)

## 게시 내용


### [BE] 전문 모델 관리 조회 API 안내 (모델 목록·교량별 적합성 평가·적용 모델)

요청하신 조회 API 3건을 BE 개발 서버에 반영했습니다. 모두 조회 전용이며 로그인 없이 읽을 수 있습니다.

#### 1. 경로
| 용도 | 경로 |
| --- | --- |
| 전문 모델 목록 | `GET /api/v1/expert-models/` (필터 `status`, `bridge_type`) |
| 전문 모델 단건 | `GET /api/v1/expert-models/{model_id}/` |
| 교량별 적합성 평가 | `GET /api/v1/model-evaluations/?bridge_id=BRIDGE_DEV` |
| 현재 적용 모델 | `GET /api/v1/bridges/` 각 교량의 `applied_model_id` |

#### 2. 응답 예시 (BRIDGE_DEV, 개발 서버 실제 응답)
`GET /api/v1/expert-models/B2/`
```json
{
  "model_id": "B2",
  "name": "자유 진동 고유진동수 이상탐지",
  "version": "1.0",
  "ai2_version": "ai2-hw-grade-v2",
  "role": "PRIMARY",
  "status": "OPERATING",
  "target_bridge_type": "STEEL_TRUSS",
  "data_source": "HW 축소 트러스 모형 충격 후 원시 파형",
  "algorithm": "충격 후 자유 진동 고유진동수 변화 (score_ratio)",
  "required_sensors": ["3축 가속도 1개 (S1, 150mm)"],
  "applicable_conditions": "TRUSS 축소 모형, 충격 시험",
  "validation_summary": "",
  "applied_bridges": ["BRIDGE_DEV"],
  "updated_at": "2026-12-10T01:35:42.948090Z"
}
```

`GET /api/v1/model-evaluations/?bridge_id=BRIDGE_DEV`
```json
[
  {
    "id": 1,
    "bridge_id": "BRIDGE_DEV",
    "decision": "APPLY",
    "recommended_model_id": "B2",
    "reason": "AI①이 B2를 선택한 결과를 BE가 대신 기록 (AI 평가 전송 전)",
    "validation_status": null,
    "evaluated_at": null,
    "source": "BE_REGISTERED",
    "created_at": "2026-12-10T01:35:42.966796Z"
  }
]
```

`GET /api/v1/bridges/` → `BRIDGE_DEV`는 `"applied_model_id": "B2"`, `BOX_01`은 `null`입니다.

#### 3. 필드 기준
1. **모델 단위:** 목록은 AI① 모델 1개가 1행입니다. 함께 쓰는 AI② 위험등급 계약은 `ai2_version`에 있습니다.
2. **`role`:** `PRIMARY`(주 모델), `AUXILIARY`(보조 모델). SHOCK는 B2의 보조 모델(충격 감지)로 등록했습니다. `applied_model_id`는 주 모델만 가리킵니다.
3. **`status`(모델 상태):** `DEVELOPING` 개발 중 → `VALIDATED` 검증 완료 → `OPERATING` 운영 적용, `EXCLUDED` 적용 제외.
4. **`decision`:** `APPLY`(적합 모델 있음), `HOLD`(판정 보류, 이때 `recommended_model_id`는 `null`).
5. **`validation_status`(이 교량에서의 HW 검증 상태):** AI②가 보내는 `hw_state_code`(예: `NOT_VALIDATED`, `HW_SUITABLE`)입니다. 평가에 값이 없으면 `bridge-ai-status`의 `models[]`에서 같은 모델 값을 찾아 넣고, 없으면 `null`입니다. 모델 자체의 상태는 3번 `status`입니다.
6. **최신 결과:** 응답이 최신순으로 정렬되어 있어 첫 건이 최신 결과입니다. 정렬 기준은 `evaluated_at`(AI 판단 시각)이고, 비어 있으면 `created_at`(BE 등록 시각)입니다.
7. **평가가 없으면** `[]`입니다(페이지네이션 없음). 말씀하신 대로 'AI 평가 결과 대기'로 표시하시면 됩니다.
8. **`bridge_id`:** 문자열 식별자(`BRIDGE_DEV`)입니다. 교량 응답의 숫자 `id`와 다릅니다.

#### 4. 현재 등록 데이터
| `model_id` | 이름 | 대상 | `status` | 적용 교량 |
| --- | --- | --- | --- | --- |
| `B2` | 자유 진동 고유진동수 이상탐지 `1.0` | TRUSS | `OPERATING` | `BRIDGE_DEV` (주) |
| `SHOCK` | 충격 감지 `1.0` | TRUSS | `OPERATING` | `BRIDGE_DEV` (보조) |
| `A_TRUSS` | AR + 마할라노비스 거리 | TRUSS | `DEVELOPING` | 없음 |
| `B_TRUSS` | TCN-GAT 오토인코더 | TRUSS | `DEVELOPING` | 없음 |
| `C_TRUSS` | 온도 보정 + Z 관리도 | TRUSS | `DEVELOPING` | 없음 |
| `D_BOX` | 조건부 PCA + MEWMA | BOX | `DEVELOPING` | 없음 |

- A~D는 발표 자료 04. AI①의 후보 모델이며 `version`은 아직 정해지지 않아 빈 문자열입니다.
- `validation_summary`는 AI①에게 받은 뒤 채우며, 그 전에는 빈 문자열입니다.
- `BRIDGE_DEV` 평가 1건은 AI①이 B2를 선택한 결과를 BE가 대신 기록한 것이라 `source: "BE_REGISTERED"`, `evaluated_at: null`입니다. AI가 평가를 BE로 보내는 경로가 생기면 `source: "AI"` 기록이 최신 건으로 추가됩니다.

#### 5. 요청 사항
1. `source`가 `BE_REGISTERED`인 평가는 화면에서 'AI 선택 (BE 등록)'처럼 AI가 직접 보낸 결과와 구분해 주십시오.
2. 빈 문자열인 `version`·`validation_summary`는 '미정' 등으로 표시해 주십시오.
3. 연동 후 화면에서 필드 누락이나 형식 문제가 있으면 알려 주십시오.
