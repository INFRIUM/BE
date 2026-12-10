# INFRIUM 백엔드 개발 명세

이 문서는 [프로젝트 전체 개발 문서](INFRIUM.md)의 BE 구현을 상세히 설명한다. 확인 기준은 BE 작업 트리의 `a91bdc5` 구현에 HW 수신 계약(마이그레이션 `0007`)을 더한 상태다. HW 수신은 HW 담당이 작성한 「INFREUM HW–BE 통신 연동 명세서」 v0.1(2026-12-09)을 따른다. [이전 연동 준비 기록](../myapp/README.md)은 ACC 3축 저장과 AI② 읽기 API를 준비한 시점의 자료다. 현재 코드에는 AI② Ingest와 조회 라우터가 모두 등록되어 있으며, AI①·AI②로 요청을 보내는 자동 분석 클라이언트는 후속 범위다.

## 1. 처리 구조와 개발 환경

HTTP 요청은 `Infrium/urls.py`에서 `/api/v1/` 아래 `myapp/urls.py`로 전달된다. View는 인증·조회·처리 순서를 결정하고, Serializer는 입력과 출력 형식을 다룬다. Django ORM은 FK·인덱스·제약과 트랜잭션을 사용해 MySQL에 저장한다. FE는 등록·조회·알림용 API를, HW와 AI②는 각각 별도 수신 API를 사용하도록 설계됐다.

| 영역 | 구현 또는 사용 방식 |
| --- | --- |
| Django / DRF | `requirements.txt`에 Django `5.2.18`, DRF `3.18.3`이 기재되어 있다. 설정 헤더의 생성 버전과 구분한다. 설치 및 런타임 버전은 별도 확인이 필요하다. |
| MySQL / Django ORM | `django.db.backends.mysql` 및 `mysqlclient` 설정. 기본 연결 대상은 `127.0.0.1:3306/infrium_db`다. |
| 인증 | DRF TokenAuthentication 및 Django User |
| CORS / 환경 설정 | `django-cors-headers`, `python-dotenv` |
| 수동 검증 | Postman으로 요청과 응답을 검증할 수 있다. ngrok은 개발 중 원격 연결용으로 설정에 반영되어 있다. |
| 협업 | Git / GitHub. 확인된 브랜치와 제안 규칙은 마지막 절 참고. |

```text
BE/
├── manage.py
├── requirements.txt
├── .env.example
├── Infrium/
│   ├── settings.py        # 앱, MySQL, CORS, 인증
│   ├── urls.py            # admin 및 API 진입점
│   └── asgi.py / wsgi.py  # 서버 진입점
└── myapp/
    ├── models.py          # 교량부터 분석·알림·로그까지의 DB 모델
    ├── serializers.py     # CRUD, 인증, AI② 계약 검증
    ├── views.py           # HW 수신·배치·필터·상태 변경·AI② 저장
    ├── device_ingest.py   # HW 수신 본문 검증, 장치 토큰 해시
    ├── ai2_ingest.py      # AI② 계약 v2 메시지 검증
    ├── impact_views.py    # AI② v2 수신, 충격 이벤트·교량 AI 상태 조회
    ├── urls.py            # DefaultRouter, 인증 라우트
    ├── management/commands/register_device.py     # 장치 등록·토큰 발급
    ├── management/commands/check_measurements.py  # 1초 기록 누락·중복·지연 점검
    ├── management/commands/issue_service_token.py # AI② 등 서비스 토큰 발급
    ├── management/commands/create_test_impact_event.py # FE 연동용 시험 판정 이벤트
    ├── management/commands/prune_measurements.py  # 1초 기록 보관 정리 (충격 구간 보존)
    ├── migrations/        # 0001–0010 스키마 이력
    └── tests.py           # HW 수신·조회·장치 상태·권한·알림·명령 테스트
```

개발 DB와 접속 사용자를 준비하고 `.env.example`을 `.env`로 복사해 실제 값을 채운 뒤 BE 디렉터리에서 실행한다.

```powershell
python -m pip install -r requirements.txt
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py migrate
python manage.py showmigrations myapp authtoken
python manage.py runserver
```

`0001`은 초기 모델, `0002`는 PK 필드 설정, `0003`은 ACC 3축 추가와 단일 계측값 필드 변경, `0004`는 분석 입력 JSON과 AI② 결과 모델, `0005`는 알림 읽음 필드, `0006`은 AI② 수신 계약에 대응하는 확장, `0007`은 HW 장치(`Device`)와 구간 집계 계측(`DeviceMeasurement`) 및 Window 연결이다. 마이그레이션 파일의 존재와 특정 DB에 적용된 상태는 각각 확인한다.

## 2. DB 설계와 ERD

ORM 내부 FK와 API의 업무 식별자를 구분한다. 예를 들어 일반 CRUD의 `bridge`는 숫자 PK이고, 배치 요청의 `bridge_id`는 등록된 문자열이다. 센서와 부재 ID는 교량 안에서 유일하다. 계측 이벤트·실험·Window ID는 각각 자기 테이블 전체에서 유일하다.

```mermaid
erDiagram
    BRIDGE ||--o{ COMPONENT : contains
    BRIDGE ||--o{ SENSOR : registers
    COMPONENT o|--o{ SENSOR : locates
    BRIDGE ||--o{ EXPERIMENT : hosts
    BRIDGE ||--o{ MEASUREMENT : collects
    SENSOR ||--o{ MEASUREMENT : measures
    EXPERIMENT o|--o{ MEASUREMENT : contextualizes
    BRIDGE ||--o{ DEVICE : installs
    DEVICE ||--o{ DEVICE_MEASUREMENT : sends
    BRIDGE ||--o{ DEVICE_MEASUREMENT : collects
    BRIDGE ||--o{ ANALYSIS_WINDOW : scopes
    EXPERIMENT o|--o{ ANALYSIS_WINDOW : contextualizes
    ANALYSIS_WINDOW }o--o{ MEASUREMENT : groups
    ANALYSIS_WINDOW }o--o{ DEVICE_MEASUREMENT : groups
    ANALYSIS_WINDOW ||--o{ ANOMALY_RESULT : yields
    SENSOR ||--o{ ANOMALY_RESULT : identifies
    ANALYSIS_WINDOW o|--o{ AI2_ANALYSIS_RESULT : matches
    ANALYSIS_WINDOW ||--o{ RISK_RESULT : evaluates
    BRIDGE ||--o{ RISK_RESULT : scopes
    RISK_RESULT }o--o{ SENSOR : cites
    RISK_RESULT }o--o{ COMPONENT : suspects
    BRIDGE ||--o{ ALERT : owns
    RISK_RESULT ||--o| ALERT : relates
    ALERT ||--o{ ALERT_STATUS_HISTORY : records
    AUTH_USER o|--o{ ALERT_STATUS_HISTORY : changes
```

`OperationLog`는 업무 테이블에 FK가 없는 독립 모델이다. Bridge와 대부분의 하위 모델 관계에는 `CASCADE`가 적용된다. Sensor의 Component, Measurement 및 AnalysisWindow의 Experiment, AI② 결과의 Window, History의 User는 삭제 시 `SET_NULL`로 레코드를 보존한다. Window와 Measurement, 위험 결과와 센서·부재의 다대다 관계는 ORM 중간 테이블로 관리된다.

### 2.1 Bridge · `bridges`

교량별 등록과 필터의 기준이다. `bridge_id`는 전역 고유 문자열(50자), `bridge_type`은 `STEEL_BOX / STEEL_TRUSS`다. `name`, `description`으로 교량의 표시 정보를 보관하고 `created_at`, `updated_at`은 ORM이 기록한다. AI② 계약의 `BOX / TRUSS`는 별도 표현이다.

### 2.2 Component · `components`

교량을 부재 단위로 나눠 센서 배치와 위험 결과의 의심 위치를 표현한다. `bridge`, `component_id`(50자), `name`, `description`을 가진다. `(bridge, component_id)`에 고유 제약과 인덱스가 있다.

### 2.3 Sensor · `sensors`

계측을 발생시키는 장치의 메타데이터를 등록한다. `bridge`와 선택적인 `component` FK, `sensor_id`, `sensor_type`, `location`, `zone_id`를 저장한다. 선택적인 실수 좌표 `model_x`, `model_y`, `model_z`를 3D 모델 위치 표시에 사용한다. `default_unit`은 배치 기본 단위, `is_active`는 수신 대상 여부이며 기본값은 참이다. `created_at/updated_at`도 보관한다. `(bridge, sensor_id)`는 고유하며, 교량·센서, 교량·부재, 센서 종류로 인덱싱한다.

### 2.4 Experiment · `experiments`

동일 교량에서 조건을 달리한 계측을 구분한다. `experiment_id`는 전역 고유 문자열(100자)이며 `bridge`와 연결된다. `stage`는 `NORMAL / ABNORMAL`, `condition_code`는 `NORMAL / D1 / D2 / D3`이고 기본값은 `NORMAL`이다. 자유 입력 `damage_state`, 하중 `load_n`, 위치 `load_position`(`LEFT / CENTER / RIGHT`), 출처 `load_source`(`LOAD_CELL / KNOWN_MASS`), 반복 번호 `repeat_no`, 충격 조건 `impact_condition`, 실험 기간 `started_at / ended_at`, `description`, `created_at`을 보관한다.

### 2.5 Measurement · `measurements`

센서별 원시 샘플 모델이다. API 경로는 `/api/v1/sensor-measurements/`로 이동했다(3.4절). 현재 HW는 원시 파형을 보내지 않으므로 HW 실측은 2.6절 `DeviceMeasurement`에 저장된다.

| 필드 | 형식과 목적 |
| --- | --- |
| `event_id` | 문자열 최대 100자. 전역 고유 계측 식별자. |
| `bridge`, `sensor`, `experiment` | 교량·센서 필수 FK와 선택적 실험 FK. |
| `measured_at`, `sequence` | 측정 시각과 선택적 0 이상 순번. |
| `value` | 선택적 실수 단일 계측값. |
| `ax_g`, `ay_g`, `az_g` | 선택적 실수형 3축 가속도값. |
| `unit` | 단위 문자열 최대 30자. Batch에서 생략하거나 빈 값이면 센서 기본 단위를 사용한다. |
| `quality_status` | `VALID / INVALID / DELAYED / UNKNOWN`. 기본값 `VALID`. |
| `received_at` | BE에서 생성 시 기록하는 수신 시각. |

교량·센서·실험 각각을 `measured_at`과 조합한 복합 인덱스가 있다. 모델 기본 정렬은 시각·순번 오름차순이고 조회 View는 최신값을 우선한다. Batch는 세 축을 각각 전달하며 센서 유형별로 모든 축의 존재를 강제하는 검증은 후속이다.

### 2.6 Device · `devices`, DeviceMeasurement · `device_measurements`

`Device`는 HW 장치(ESP32) 등록 정보다. `device_id`(ESP32 Wi-Fi MAC, 대문자로 저장, 전역 고유), `bridge`(PROTECT), `name`, `location`, 3D 좌표 `model_x/y/z`, `firmware_version`, `is_active`를 가진다. `token_hash`는 Pi4 수신용 장치 토큰의 SHA-256이며 토큰 원문은 저장하지 않는다. 등록과 토큰 발급은 관리 명령으로만 한다(3.1절).

`DeviceMeasurement`는 ESP32가 약 1초 구간을 집계한 값 1건이다. 필드명과 단위는 HW 계약을 그대로 유지한다.

| 필드 | 형식과 목적 |
| --- | --- |
| `id` | BigAutoField. 증분 조회 커서(`after_id`)로 사용. |
| `event_id` | 선택 UUID, 전역 고유(NULL 다수 허용). Pi4 → BE 재전송 중복 방지. |
| `device`, `bridge` | 토큰으로 확인된 장치와 그 장치의 등록 교량(PROTECT). |
| `received_at` | Pi4 수신 시각(UTC). 계측 시각이 아니다. |
| `measured_at` | ESP32 1초 계측 구간이 끝난 시각을 Pi4 UTC로 환산한 값. 선택이며 HW가 보내기 전 기록은 `NULL`. 충격 전후 기록 연결에서 `received_at`보다 우선한다. |
| `ingested_at` | Django 저장 시각. |
| `uptime_ms` | BigInteger. ESP32 부팅 후 경과 ms, 32비트 순환 가능. |
| `x_g`, `y_g`, `z_g` | 구간 평균 가속도(g), 중력 성분 포함. |
| `temperature_c`, `temperature_valid` | DS18B20 최근 온도(°C). 실패 시 `null`/`false`이며 0으로 치환하지 않는다. |
| `vibration_rms_g`, `delta_peak_g` | 구간 3축 합성 RMS와 연속 샘플 간 최대 변화량(g). |
| `sampling_hz`, `samples`, `clips`, `missed` | 실제 샘플링 속도와 품질 지표. |
| `raw_payload` | 수신 JSON 원본. 계약 밖 추가 키도 보존. |
| `payload_hash` | 정렬된 키 JSON의 SHA-256. 재전송 본문 비교용. |

`(device, received_at)`, `(bridge, received_at)`, `(bridge, measured_at)` 인덱스가 있다. 측정값은 API로 수정·삭제하지 않는다. 원시 200Hz 파형은 HW가 전송하지 않으므로 이 데이터로 복원할 수 없다.

### 2.7 AnalysisWindow · `analysis_windows`

`window_id`(최대 100자, 전역 고유), `bridge`, 선택적 `experiment`, `start_at / end_at`, 다대다 `measurements`와 `device_measurements`, `created_at`을 저장한다. `device_measurements`는 HW 1초 집계값을 Window에 묶을 수 있게 둔 연결이다. AI①은 원시 파형을 HW에서 직접 받으므로 현재 이 연결을 쓰지 않는다(PR #7 AI① 코멘트). 계측 샘플과 시간 범위를 함께 남겨 모델 결과의 출처를 추적한다. `schema_version`, 선택적 JSON `ai1_payload`와 `ai2_request_payload`는 분석 간 계약과 전송 데이터를 기록할 수 있는 필드다. `(bridge, end_at)` 복합 인덱스가 있으며 자동 Window 생성·갱신 작업은 후속이다.

### 2.8 AnomalyResult · `anomaly_results`

`window`, `sensor`, `anomaly_score`, `anomaly_label`(`NORMAL / ANOMALY / PENDING`), `model_version`, `analyzed_at`을 저장한다. `(window, sensor, model_version)` 고유 제약으로 동일 Window와 센서에 대해 모델 버전별 결과를 구분한다. 센서·분석 시각과 Window를 인덱싱한다. 모델 추론은 AI①의 책임이다.

### 2.9 AI2AnalysisResult · `ai2_analysis_results`

모델 분류와 수신 이력을 관리한다. `window`는 nullable FK이고, `source_window_id`, `source_timestamp`, `event_time`, `experiment_id`(문자열), `bridge_type`, `schema_version`, `message_id`로 원본 식별을 유지한다. `damage_class`, `damage_probabilities`, `risk_score`, `risk_level`, `risk_status`가 결과를 표현한다. `data_quality`, `evidence`, `processing_status`, `duplicate`, `out_of_order`, `ai1_status`는 해석에 필요한 품질과 처리 맥락이다. `ai2_received_at`과 `backend_received_at`으로 양측 수신 시각을 구분하고 `analyzed_at`은 ORM 생성 시각을 기록한다. `raw_payload`는 수신 JSON 전체다. 기존 `model_version`과 `raw_response`는 모델에 남아 있으며 Ingest가 채우는 계약 필드는 아니다.

### 2.10 RiskResult · `risk_results`

검증된 위험 정책을 적용할 때 사용할 모델이다. `bridge`, `window`, 필수 `risk_score`(0–100, 검증기와 DB 체크 제약), 필수 `risk_level`(`NORMAL / CAUTION / WARNING / DANGER`), `model_version`, `analyzed_at`을 가진다. `contributing_sensors`와 `suspected_components`는 다대다 관계다. `(window, model_version)`이 고유하며 교량·분석 시각과 위험 등급을 인덱싱한다. 현재 CRUD를 통해 관리 가능하며 AI② Ingest에서 이 모델을 생성하는 경로는 후속이다.

### 2.11 Alert · `alerts`

`alert_id`는 공개 UUID이며 별도 정수 PK가 있다. `bridge`, `risk_result`(v1 위험 결과, 선택 OneToOne), `impact_event`(v2 충격 이벤트, 선택 OneToOne, PROTECT), `risk_level`, `recommendation`, `status`, `occurred_at`, `resolved_at`, `is_read`, `read_at`을 저장한다. 위험 결과 또는 충격 이벤트 하나에 최대 하나의 알림을 연결할 수 있다. 읽음은 현재 Alert 자체에 기록되는 공용 상태다. `(bridge, occurred_at)`, `(risk_level, status)`로 인덱싱한다.

### 2.11.1 ImpactEvent · `impact_events`, BridgeAIState · `bridge_ai_states`, ServiceToken · `service_tokens`

`ImpactEvent`는 AI② 계약 v2의 충격 1회 판정이다. `impact_event_id`(Pi4 생성 UUID, 고유)가 HW → AI① → AI② → BE 전 구간의 키다. `bridge`(PROTECT), `source_bridge`(AI가 보낸 `BOX`/`TRUSS`), `demo`, `ai1_model`, `ai1_model_version`, `impact_at`(Pi4 UTC 충격 시각), `judged_at`, `graded_at`, `score_ratio`, `risk_score`(0–100, `HELD`이면 `NULL`), `risk_level`(`NORMAL`~`DANGER`, `HELD`), `risk_level_ko`, `hold_code`, `hold_text`(보류 화면 문구), `hold_reason`, `reason`, `display_mode`(받을 때 교량 표시 모드), `indicators`(AI① `ind_*`), `schema_version`, `raw_payload`(요청 전체), `payload_hash`(이벤트 항목의 정렬 JSON SHA-256), `backend_received_at`을 저장한다. DB 제약으로 점수 범위와 "`HELD`이면 점수 `NULL`"을 강제한다. `(bridge, impact_at)`, `(demo, impact_at)` 인덱스가 있다.

`BridgeAIState`는 교량별 1행이다. `ai_status_at`·`ai1_state`(AI_STATUS로 갱신, 기록을 쌓지 않음), `display_mode`·`display_text`·`models_state`(GRADE_EVENT의 `bridges[]`로 갱신), `latest_event`(`impact_at`이 가장 늦은 이벤트)를 가진다.

`ServiceToken`은 외부 서비스 수신 토큰이다. `name`(예: `AI2`), `token_hash`(SHA-256), `is_active`, `issued_at`을 저장하며 원문은 `python manage.py issue_service_token --name AI2` 실행 때 한 번만 출력된다. 다시 발급하면 기존 토큰은 무효가 되고 `--deactivate`로 수신을 막는다.

### 2.11.2 ExpertModel · `expert_models`, BridgeModelAssignment · `bridge_model_assignments`, ModelEvaluation · `model_evaluations`

발표 자료(05. BE) 전문 모델 관리 설계안의 구현이다. 모델 선택 판단은 AI가 하고 BE는 모델 정보 제공·선택 결과 기록·이력 관리를 맡는다.

- `ExpertModel`: AI① 전문 모델 단위 등록 정보. `model_id`(고유, 예: `B2`), `name`, `version`, `ai2_version`(함께 쓰는 AI② 위험등급 계약), `role`(`PRIMARY` 주 모델 / `AUXILIARY` 보조 모델), `status`(`DEVELOPING` 개발 중 → `VALIDATING` 검증 중(판정 보류) → `VALIDATED` 검증 완료 → `OPERATING` 운영 적용, `EXCLUDED` 적용 제외), `target_bridge_type`, `data_source`, `algorithm`, `required_sensors`(문자열 배열), `applicable_conditions`, `validation_summary`.
- `BridgeModelAssignment`: 교량에 실제 적용된 모델. `ended_at`이 `NULL`이면 적용 중이고, 모델을 바꿀 때는 기존 행의 `ended_at`을 채우고 새 행을 추가해 이력을 남긴다. 같은 교량·모델의 적용 중 행은 하나만 둔다(MySQL은 조건부 고유 제약을 지원하지 않아 등록 코드에서 지킨다).
- `ModelEvaluation`: 교량별 모델 적합성 평가. `decision`(`APPLY` 적합 모델 있음 / `HOLD` 판정 보류), `recommended_model`(`HOLD`이면 `NULL`), `reason`, `validation_status`, `evaluated_at`(AI 판단 시각, 모르면 `NULL`), `source`(`AI` / `BE_REGISTERED`), `created_at`. AI가 BE로 평가를 보내는 경로는 아직 없으므로, 그 전까지 AI 결정은 BE가 `BE_REGISTERED`로 대신 기록한다.

등록·수정은 Django 관리자 화면과 `python manage.py seed_expert_models`로 한다. 명령은 AI① 답변(AI-2#27, 2026-12-10)을 기준으로 B2(`VALIDATING`)·SHOCK(`OPERATING`, 보조)와 후보 `A1`·`B1`·`D1`(`EXCLUDED`), `C1`(`DEVELOPING`)을 등록하고, `BRIDGE_DEV`에 B2(주)·SHOCK(보조) 적용과 B2 평가 1건(`BE_REGISTERED`, `validation_status` `NOT_VALIDATED`)을 만든다. 이미 있는 행은 덮어쓰지 않는다.

### 2.12 AlertStatusHistory · `alert_status_history`

`alert`, `from_status`, `to_status`, nullable `changed_by`, `changed_at`, `note`로 실제 상태 변경을 기록한다. 알림 상태 수정과 이력 추가는 한 트랜잭션에서 처리하며 목록을 변경 시각 최신순으로 조회한다.

### 2.13 OperationLog · `operation_logs`

`level`(`INFO / WARNING / ERROR`), `source`, `target_id`, `error_code`, `message`, `retry_result`, `occurred_at`을 저장한다. 운영 이벤트 기록용 모델과 CRUD가 있다. 각 계측 및 AI 오류를 자동으로 이 테이블에 저장하는 코드 경로는 확인되지 않았다.

## 3. Measurement API

```mermaid
flowchart LR
    ESP["ESP32 · MPU-6050 / DS18B20"] -->|"1초마다 집계값"| PI["Pi4 엣지 · 개별 로컬 저장"]
    PI -->|"10초마다 POST /measurements/batch/ · 이벤트는 POST /measurements/"| BE["BE · DeviceMeasurement"]
    ESP -->|"충격 후 원시 파형 CSV · 직접 전달"| A1["AI① · B2"]
    A1 --> A2["AI②"]
    A2 -->|"POST /ai2-hw-grades/ingest/ · 계약 v2"| BE
    BE -->|"GET /measurements/ · /devices/ · AI② 결과"| FE["FE · 대시보드 / DT"]
```

BE의 1초 집계값은 상시 모니터링과 디지털 트윈 표시용이다. AI①의 B2 판정에는 원시 파형이 필요하므로 HW가 AI①에 CSV로 직접 전달하고, AI①은 BE 계측 API를 호출하지 않는다(PR #7 AI① 코멘트, 2026-12-09). AI② 결과는 JSON 계약 v2(INFRIUM/AI-2#27)로 `POST /api/v1/ai2-hw-grades/ingest/`에 받는다(6.0절). 6절의 v1 수신은 기록용으로 남아 있다.

### 3.1 HW 수신 · `POST /api/v1/measurements/`

장치 등록과 토큰 발급은 BE 담당이 BE 디렉터리에서 실행한다. 등록할 교량은 먼저 `POST /api/v1/bridges/`로 만든다. 토큰은 발급 시 한 번만 출력되며 DB에는 해시만 남는다. HW 담당에게는 비공개 채널로 전달한다.

```powershell
python manage.py register_device --device-id 20:E7:C8:65:D8:FC --bridge-id BRIDGE_DEV
python manage.py register_device --device-id 20:E7:C8:65:D8:FC --issue-token   # 재발급(기존 토큰 무효)
python manage.py register_device --device-id 20:E7:C8:65:D8:FC --deactivate    # 수신 중지
```

```http
POST /api/v1/measurements/
Authorization: Bearer <장치 토큰>
Content-Type: application/json
```

```json
{
  "event_id": "8f14e45f-ceea-4e7a-9c3b-0d6b1f2a1c11",
  "received_at": "2026-12-09T09:44:01.746882+00:00",
  "measurement": {
    "device_id": "20:E7:C8:65:D8:FC",
    "bridge_id": "BRIDGE_DEV",
    "uptime_ms": 57396,
    "x_g": -0.527299,
    "y_g": 0.321051,
    "z_g": 0.767257,
    "temperature_c": 19.188,
    "temperature_valid": true,
    "vibration_rms_g": 0.003589,
    "delta_peak_g": 0.011768,
    "sampling_hz": 195.15,
    "samples": 201,
    "clips": 0,
    "missed": 5
  }
}
```

`event_id`는 선택이다(HW v0.1에 없음). `received_at`은 시간대를 포함해야 한다. 최상위 `measured_at`은 선택이며, 보내면 시간대를 포함한 ISO 8601 문자열이어야 한다(`null`은 생략과 같다). 이미 보낸 `event_id`의 기록에 나중에 `measured_at`을 붙여 다시 보내면 본문이 달라 `409`가 되므로, `measured_at`은 새 기록부터 넣는다. `measurement`의 14개 키는 모두 필수이며 `temperature_c`만 `null`을 허용한다. 숫자는 JSON 숫자형이고 유한해야 하며 문자열과 boolean은 숫자로 받지 않는다. 정수 필드는 정수만 받는다. `uptime_ms`는 0–2³²−1, `vibration_rms_g`·`delta_peak_g`는 0 이상, `sampling_hz`는 양수, `samples`는 1 이상, `clips`는 0 이상 `samples` 이하, `missed`는 0 이상이다. `temperature_c`는 −55–125이고, `temperature_valid=false`이면 `null`, `true`이면 숫자여야 한다. 계약 밖 추가 키는 거절하지 않고 `raw_payload`에 보존한다.

| HTTP | `code` | 조건 |
| --- | --- | --- |
| `201` | – | 신규 저장. `{"status":"received","measurement_id":123}` |
| `200` | – | 같은 `event_id`와 같은 본문 재전송. 행을 추가하지 않고 기존 id와 `"duplicate": true` 반환 |
| `400` | `INVALID_JSON` | JSON 해석 실패 (`NaN`, `Infinity` 포함) |
| `400` | `INVALID_PAYLOAD` | 필드 검증 실패. `errors`에 `measurement.x_g` 형식의 키별 사유 |
| `401` | `UNAUTHORIZED` / `INVALID_TOKEN` | Bearer 헤더 없음 / 등록되지 않은 토큰. `WWW-Authenticate: Bearer` |
| `403` | `DEVICE_INACTIVE` | 비활성 장치 |
| `403` | `DEVICE_MISMATCH` / `BRIDGE_MISMATCH` | 토큰의 장치와 `device_id`(대소문자 무시) 불일치 / 장치 등록 교량과 `bridge_id` 불일치 |
| `409` | `EVENT_CONFLICT` | 같은 `event_id`에 다른 본문 |

오류 본문은 `{"status":"error","code":"...","detail":"...","errors":{...}}`이며 `errors`는 검증 실패에만 있다. 저장은 트랜잭션 완료 후 응답한다. 같은 `event_id`가 동시에 들어와 고유 제약에 걸리면 먼저 저장된 행 기준으로 `200` 또는 `409`를 반환한다. `event_id`가 없는 요청은 재전송을 구분할 수 없어 매번 저장된다. 본문 비교는 정렬된 키 JSON의 해시로 하므로 키 순서와 공백 차이는 같은 본문으로 본다. 이 엔드포인트는 전역 `TokenAuthentication`을 사용하지 않는다.

### 3.1.1 HW 일괄 수신 · `POST /api/v1/measurements/batch/`

Pi4는 ESP32의 1초 집계값을 로컬에 개별 저장했다가 10초마다 모아서 보낸다(초기 기준, 서버 부하와 AI 분석 지연을 측정한 뒤 확정). 값을 평균 내지 않고 1초 단위 행을 그대로 저장하므로 AI가 쓰는 해상도는 단건 수신과 같다. 이상 이벤트처럼 바로 보내야 하는 값은 3.1절 단건 API로 보낸다.

```json
{
  "items": [
    {"event_id": "…", "received_at": "2026-12-09T09:44:01+00:00", "measurement": {"device_id": "…", "…": "…"}},
    {"event_id": "…", "received_at": "2026-12-09T09:44:02+00:00", "measurement": {"device_id": "…", "…": "…"}}
  ]
}
```

각 항목은 3.1절 단건 본문과 같은 계약이며 같은 장치 토큰으로 인증한다. 한 요청은 최대 `DEVICE_BATCH_MAX_ITEMS`건(기본 600)이다.

| HTTP | 조건 |
| --- | --- |
| `201` | 한 건 이상 새로 저장. `{"status":"received","received_count":10,"created_count":10,"duplicate_count":0}` |
| `200` | 모든 항목이 이미 저장된 재전송. `created_count=0` |
| `400` `INVALID_PAYLOAD` | `items`가 비었거나 최대 건수 초과, 항목 검증 실패(오류 키 `items[3].measurement.x_g`), 요청 안 `event_id` 중복 |
| `403` `DEVICE_MISMATCH` / `BRIDGE_MISMATCH` | 한 항목이라도 토큰의 장치·교량과 다름. `detail`에 `items[n]` |
| `409` `EVENT_CONFLICT` | 이미 저장된 `event_id`에 다른 본문. `errors.event_ids`에 목록 |

검증·소유권·충돌 오류가 하나라도 있으면 아무것도 저장하지 않는다. 이미 같은 본문으로 저장된 `event_id`는 건너뛰고 나머지만 한 트랜잭션에서 `bulk_create`로 저장한다. 그래서 통신 장애 뒤 이미 일부가 저장된 묶음을 다시 보내도 중복 없이 새 행만 들어간다. 단건으로 보낸 항목을 나중에 묶음에 다시 넣어도 같은 본문이면 중복으로 처리한다. 동시 재전송이 고유 제약에 걸리면 전체를 롤백하고 한 번 더 판단한다. `event_id`가 없는 항목은 재전송을 구분할 수 없어 매번 저장되므로, Pi4 재전송을 켜기 전에 `event_id`를 붙여야 한다.

### 3.2 HW 계측 조회 · `GET /api/v1/measurements/`

```http
GET /api/v1/measurements/?bridge_id=BRIDGE_DEV&device_id=20:E7:C8:65:D8:FC&from=2026-12-09T09:00:00Z&to=2026-12-09T10:00:00Z&limit=500
GET /api/v1/measurements/?after_id=1200&limit=1000
```

필터는 모두 선택이고 AND로 결합된다. `from/to`는 `received_at`의 포함 경계이며, 오프셋이 없으면 UTC로 해석한다. `after_id`를 주면 그 id보다 큰 행을 id 오름차순으로, 없으면 `-received_at, -id` 순서로 반환한다. `limit`은 기본 500, 최대 5000이다. 목록 응답은 배열이며 각 항목은 `id`, `event_id`, `device_id`, `bridge_id`, `received_at`, `measured_at`, `ingested_at`, 그리고 HW 필드 12개다. `GET /api/v1/measurements/{id}/`는 `raw_payload`를 추가로 반환한다. PUT·PATCH·DELETE는 `405`다. 조회는 인증을 요구하지 않는다.

### 3.3 장치 연결 상태 · `GET /api/v1/devices/`

`?bridge_id=`, `?stale_after=<초>`(기본 `DEVICE_STALE_AFTER_SECONDS`=10)를 받는다. 장치 등록 정보와 함께 `last_received_at`, `last_ingested_at`, `seconds_since_last_ingest`, `is_stale`, `latest_measurement`를 반환한다. 수신 이력이 없거나 마지막 저장 후 기준 시간이 지나면 `is_stale=true`다. 이는 통신 상태이며 구조 이상과 구분한다. 토큰 해시는 노출하지 않으며 쓰기 메서드는 `405`다.

### 3.4 센서별 원시 계측 · `/api/v1/sensor-measurements/`

기존 `/api/v1/measurements/`와 `/api/v1/measurements/batch/`가 이 경로로 이동했다. 요청과 응답 형식은 아래와 같고 변경되지 않았다. 원시 파형 계약이 정해지면 사용한다.

#### Batch · `POST /api/v1/sensor-measurements/batch/`

```json
{
  "bridge_id": "BRIDGE-01",
  "experiment_id": "EXP-001",
  "measurements": [
    {
      "event_id": "BRIDGE-01-ACC-01-000001",
      "sensor_id": "ACC-01",
      "measured_at": "2026-11-12T09:00:00+09:00",
      "sequence": 1,
      "ax_g": 0.013,
      "ay_g": -0.004,
      "az_g": 0.997,
      "unit": "g",
      "quality_status": "VALID"
    }
  ]
}
```

1. 최상위 `bridge_id`와 비어 있지 않은 `measurements` 배열을 검사한다. 등록되지 않은 교량은 `404`다. 선택적 `experiment_id`를 보내면 해당 교량에 등록되어 있어야 한다.
2. 항목별 `event_id`를 수집한다. 배치 내부 중복 또는 DB에 이미 존재하는 이벤트가 있으면 `400`과 식별자 목록을 반환한다.
3. 항목별 `sensor_id`를 추출하고 동일 교량의 활성 센서로 매칭한다. 다른 교량에만 존재하거나 비활성 센서면 `400`이다.
4. 업무 식별자를 FK PK로 변환하고 센서 기본 단위와 `VALID` 기본 품질을 반영한다. `MeasurementSerializer(many=True)`로 날짜, 숫자, 필수값과 선택값을 검증한다.
5. 검증이 끝난 배열을 `transaction.atomic()`에서 저장한다. 검증 오류는 저장 전에 반환되며 저장 도중 예외가 나면 해당 트랜잭션이 롤백된다.
6. 성공 응답은 `201 Created`와 `message`, `bridge_id`, `created_count`, `measurements`다.

이 API의 중복 정책은 전체 배치 거절이다. 사전 중복 검사와 저장 사이에 동시 요청이 들어오면 DB 고유 제약이 중복 저장을 막는다. 그때의 무결성 오류를 명시적으로 API 오류로 변환하는 로직은 후속이다. 현재 `many=True` 저장과 전체 행 반환 방식이므로, 큰 배치의 처리량과 응답 크기는 부하 테스트에서 확인한다.

#### 조회 · `GET /api/v1/sensor-measurements/`

```http
GET /api/v1/sensor-measurements/?bridge_id=BRIDGE-01&sensor_id=ACC-01&from=2026-11-12T00:00:00Z&to=2026-11-12T01:00:00Z
```

필터는 모두 선택이며 함께 보내면 AND로 결합된다. `from`과 `to`는 측정 시각의 포함 경계다. 형식이 올바르지 않으면 `400`이며 오프셋이 없는 값은 서버 기본 시간대(UTC)로 해석한다. `-measured_at, -sequence` 순서의 목록을 반환한다. 응답의 FK `bridge/sensor/experiment`와 조회 편의를 위해 추가한 문자열 `bridge_id/sensor_id/sensor_type`을 구분한다. 단건 조회는 `GET /api/v1/sensor-measurements/{pk}/`다. 일반 CRUD 쓰기도 노출되므로 배치의 교량·활성 센서 검증이 전체 쓰기 경로의 공통 제약으로 적용되는 것은 아니다.

## 4. 인증 API와 권한

| 요청 | 입력과 결과 |
| --- | --- |
| `POST /api/v1/auth/register/` | `name, email, password, password_confirm`. 이메일 소문자 정규화·중복 확인, 최소 8자 및 확인 일치 검사 후 `201`과 `user` 반환. 이메일을 Django `username`으로, 이름을 `first_name`으로 저장한다. |
| `POST /api/v1/auth/login/` | `email, password`. 성공하면 `200`, `token`, `user`. 인증 실패는 `401`. 기존 사용자 토큰을 재사용한다. |
| `GET /api/v1/auth/me/` | 유효 토큰으로 `id, name, email` 반환. |
| `POST /api/v1/auth/logout/` | 유효 토큰으로 요청하면 해당 사용자의 토큰 레코드를 삭제하고 `200`을 반환한다. 이후 삭제된 토큰은 인증에 실패한다. |

```http
Authorization: Token <token>
```

`me/logout`은 `IsAuthenticated`, 회원가입·로그인은 `AllowAny`다. 전역 기본 권한은 `IsAuthenticatedOrReadOnly`다.

| 요청 | 권한 |
| --- | --- |
| 조회(`GET`·`HEAD`·`OPTIONS`) | 인증 없이 허용 |
| 생성·수정·삭제, 알림 읽음·상태 변경, AI② v1 Ingest | 사용자 토큰 필요 (`Authorization: Token <토큰>`). 없으면 `401` |
| HW 수신 `POST /api/v1/measurements/`, `/batch/` | 사용자 토큰이 아니라 장치 토큰(`Authorization: Bearer <토큰>`)으로 뷰에서 인증(3.1절) |
| AI② v2 수신 `POST /api/v1/ai2-hw-grades/ingest/` | 서비스 토큰(`Authorization: Bearer <토큰>`, `ServiceToken`)으로 뷰에서 인증(6.0절) |

익명 사용자가 읽기 전용 경로에 쓰기 요청을 보내면 권한 검사가 먼저 실패해 `405` 대신 `401`을 받는다.

## 5. Alert API와 처리 이력

| 요청 | 동작 |
| --- | --- |
| `GET /api/v1/alerts/` | 최신 발생순. `bridge_id, status, risk_level, is_read`로 필터링. `after_id`를 주면 그 id보다 큰 알림만 id 오름차순(새 알림만 이어 받기). 응답에 `bridge`(정수 PK)와 `bridge_id`(문자열). |
| `GET /api/v1/alerts/{pk}/` | 정수 PK로 한 건 조회. |
| `GET /api/v1/alerts/summary/` | 같은 필터를 적용한 `total_count, unread_count, unconfirmed_count, inspecting_count`. |
| `POST /api/v1/alerts/{pk}/read/` | 첫 호출에 `is_read=true`와 `read_at` 기록. 재호출 시 기존 읽음 시각 유지. |
| `POST /api/v1/alerts/read-all/` | 현재 필터 범위의 미열람 행을 일괄 갱신. 응답에 `updated_count`. |
| `POST /api/v1/alerts/{pk}/status/` | `status`와 선택적 `note`로 처리 상태 변경. |
| `GET /api/v1/alert-histories/` | `bridge_id`, `alert_id`(Alert UUID)로 필터링. 변경 시각 최신순. `/{pk}/`로 단건 조회. |

```json
{"status":"INSPECTING","note":"모형 연결부와 센서 고정 상태 확인"}
```

알림은 BE가 분석 결과로 만든다. API로 생성·수정·삭제할 수 없다(`POST /alerts/`, `PUT`, `PATCH`, `DELETE`는 `405`). 읽음·상태 변경 액션은 사용자 토큰이 필요하다(4절).

상태 허용값은 `UNCONFIRMED / CONFIRMED / INSPECTING / RESOLVED`다. 허용값 간 전이 순서는 강제되지 않는다. 같은 상태를 요청하면 이력을 추가하지 않고 현재 행을 반환한다. `RESOLVED`로 변경될 때 `resolved_at`을 저장하며, 이후 다른 상태로 이동할 때 이 시각은 유지된다. 상태 변경 요청을 보낸 사용자를 이력의 `changed_by`에 기록한다. 읽음 처리 자체는 상태 변경 이력을 추가하지 않는다.

## 6. AI② → BE 계약

### 6.0 계약 v2 수신 (현행) · `POST /api/v1/ai2-hw-grades/ingest/`

기준은 AI② [계약 v2 확정본](https://github.com/INFRIUM/AI-2/blob/5a1a5b5/docs/AI2_BACKEND_JSON_CONTRACT_v2.md) 4절(2026-12-10, [INFRIUM/AI-2#27](https://github.com/INFRIUM/AI-2/issues/27))이다. 헤더는 `Authorization: Bearer <서비스 토큰>`이다. 최상위는 `schema_version`(`ai2-hw-grade-v2`로 시작), `message_type`(`GRADE_EVENT`/`AI_STATUS`), `demo`(boolean), `bridges[]`, `events[]`이며 그 밖의 키(`provenance` 등)는 `raw_payload`에 보존한다.

| 메시지 | 처리 |
| --- | --- |
| `GRADE_EVENT` | `events[]` 1건 이상(최대 `AI2_INGEST_MAX_EVENTS`, 기본 500). 이벤트를 저장하고, `bridges[]`의 `display`·`models`로 교량 상태를 갱신하며, `impact_at`이 더 늦을 때만 `latest_event`를 바꾼다. |
| `AI_STATUS` | `events`는 비어 있어야 한다. 교량별 `ai_status_at`·`ai1_state`만 갱신하고 기록을 쌓지 않는다. 더 이른 `ai_status_at`은 무시한다. 응답 `200`과 `updated_count`. |

이벤트 필드: 필수 `impact_event_id`(UUID), `bridge`, `ai1_model`, `ai1_model_version`, `impact_at`(시간대 포함), `risk_level`, 그리고 `risk_level`이 `HELD`가 아니면 `risk_score`(0–100 숫자). `HELD`이면 `risk_score`는 `null`이어야 한다. 그 밖의 `bridge_id`, `judged_at`, `graded_at`, `score_ratio`, `risk_level_ko`, `hold_code`, `hold_text`, `hold_reason`, `reason`, `ind_*`(숫자 또는 `null`, `indicators`에 저장)는 BE가 선택으로 받는다. 계약에서는 `bridge_id`, `judged_at`, `graded_at`, `risk_level_ko`, `hold_code`, `hold_text`, `reason`이 필수지만, 빠져도 저장하고 비워 둔다. 문자열 숫자와 boolean은 숫자로 받지 않는다.

교량 식별: 실측은 `bridge_id` → 없으면 `AI2_BRIDGE_ID_MAP`(예: `TRUSS=BRIDGE_DEV`. 실측 시연은 트러스교만 하며 개발 교량 `BRIDGE_DEV`는 `STEEL_TRUSS`) → 둘 다 없거나 등록되지 않은 교량이면 `400 UNKNOWN_BRIDGE`. `demo: true`는 `bridge_id`와 관계없이 시연 전용 교량(`DEMO_BOX`, `DEMO_TRUSS`)에 저장하며 처음 받을 때 만든다.

| 경우 | 응답 |
| --- | --- |
| 새 이벤트가 1건 이상 | `201`, `received_count`, `created_count`, `duplicate_count`, `alert_count` |
| 모두 같은 키 + 같은 내용 | `200`, `created_count: 0`, `duplicate: true` |
| 같은 키 + 다른 내용 | `409 EVENT_CONFLICT`, `errors.impact_event_ids`. 요청 전체를 저장하지 않음 |
| 형식 오류 | `400 VALIDATION_ERROR`, 필드별 `errors`(예: `events[0].risk_score`) |
| 토큰 없음·불일치·비활성 | `401` |

이벤트의 `display_mode`는 같은 요청의 `bridges[].display.mode` → 교량의 현재 표시 모드 → 기본값(실측 `HOLD`, 시연 `DEMO`) 순으로 정한다. 알림은 `demo: false`, `display_mode: GRADE`, `risk_level`이 `WARNING`·`DANGER`인 새 이벤트에만 만든다(검증 전 `HOLD` 판정은 알림 없음, #27 안 A).

조회 API:

| 요청 | 동작 |
| --- | --- |
| `GET /api/v1/impact-events/` | `-impact_at` 순. `demo`(기본 `false`, `true`, `all`), `bridge_id`, `risk_level`, `from/to`(`impact_at`), `after_id`(id 오름차순), `limit`(기본 200, 최대 1000). 각 항목에 `alert` 요약(`id`, `alert_id`, `status`, `is_read`) |
| `GET /api/v1/impact-events/{impact_event_id}/` | 단건 + `raw_payload` + `context` |
| `GET /api/v1/impact-events/{impact_event_id}/measurements/` | `impact_at` ± `IMPACT_CONTEXT_MINUTES`(기본 5분)의 1초 기록. 시간 기준은 `measured_at`, 없으면 `received_at`. 조회 때마다 시간 범위로 찾으므로 늦게 도착한 기록도 포함한다. 시연은 빈 배열 |
| `GET /api/v1/bridge-ai-status/` | 교량별 `ai_status_at`, `ai1_state`, `seconds_since_ai_status`, `is_ai_stale`(`stale_after`, 기본 60초. 상태를 받은 적 없으면 `true`), `display_mode`, `display_text`, `models`, `latest_event`. `demo`, `bridge_id` 필터 |

`context`는 `window_from`, `window_to`, `time_basis`, `received_rows`, `collection_status`다. `collection_status`는 구간 끝 이후 기록이 도착했으면 `COMPLETE`, 아직이면 `COLLECTING`, 구간 끝 + `IMPACT_COLLECTION_GRACE_MINUTES`(기본 10분)가 지나도 완료되지 않으면 `INCOMPLETE`, 시연이면 `NOT_APPLICABLE`이다. 행 개수가 아니라 구간 끝 이후 기록 도착 여부로 판단하므로 중간 누락이 있어도 `COLLECTING`에 머물지 않는다.

v2 알림은 이벤트 1건에 1건이다. 같은 `impact_event_id`의 내용은 바뀌지 않으므로(다른 내용은 `409`) 같은 알림의 등급이 올라가거나 읽음이 초기화되는 일은 없고, 더 높은 등급은 새 이벤트의 새 알림으로 온다.

FE 연동 확인용 시험 이벤트는 `python manage.py create_test_impact_event`로 넣는다. 기본은 `BRIDGE_DEV`, `WARNING`, `display.mode: GRADE`로 알림 1건이 생기고, `--bridge-id`, `--level`(`NORMAL`~`DANGER`, `HELD`), `--display HOLD`(알림 없음), `--minutes-ago`를 지원한다. 토큰 확인만 건너뛰고 실제 수신과 같은 코드로 저장하며, `ai1_model=BE_TEST`로 구분한다. `--cleanup`은 시험 이벤트와 연결 알림·처리 이력을 지우고 교량의 마지막 판정을 남은 이벤트 기준으로 다시 맞춘다. 시험이 남긴 교량 표시 상태(`[BE 시험]`)도 비우며, AI②의 다음 판정 때 다시 채워진다.

알림 목록(`GET /api/v1/alerts/`)은 v2 알림에 `impact_event_id`, `impact_at`, `risk_score`, `display_mode`를 함께 준다(v1 알림은 `null`).

> **v1은 기록용.** AI②는 이 절의 v1(`ai2-risk-evidence-v1`)을 더 이상 쓰지 않으며, HW 축소 교량 B2 위험등급용 JSON 계약 v2 초안(`ai2-hw-grade-v2-draft`)을 [INFRIUM/AI-2#27](https://github.com/INFRIUM/AI-2/issues/27)에 공유했다. v2는 `risk_score`(0–100 또는 보류 시 `null`)와 `risk_level`(`NORMAL`~`DANGER`, `HELD`)에 값이 들어오고, 교량별 `display.mode`(`GRADE`/`HOLD`/`DEMO`)와 `demo` 구분이 있다. v1의 "`risk_score`·`risk_level`은 항상 `null`" 검증과 충돌하므로 v1 수신 API로는 v2를 받을 수 없어 v2는 6.0절의 별도 경로로 받는다. 아래 6.1–6.4는 코드에 남아 있는 v1 기준이며, v1 Ingest는 사용자 토큰이 필요하다(4절). FE 코드(`FE-JUNGSU`, `develop`)가 v1 조회 API(`risk-results`, `analysis-windows`, `anomaly-results`)를 사용 중이다.

### 6.1 수신 · `POST /api/v1/ai2-analysis-results/ingest/`

`ai2-risk-evidence-v1`은 결과 JSON의 버전 값이며 아래 표는 현재 DRF Serializer가 검증하는 계약이다. `ai1_status`를 제외한 모든 키는 필수다. 허용되는 필드는 명시적 `null`을 보낼 수 있다.

| 필드 | 현재 검증과 저장 |
| --- | --- |
| `schema_version` | 정확히 `ai2-risk-evidence-v1`. |
| `bridge_type` | `BOX / TRUSS` 또는 `null`. |
| `experiment_id` | 최대 100자, 빈 문자열과 `null` 허용. 결과 테이블의 문자열 필드. |
| `window_id` | 최대 100자, `null` 허용, 빈 문자열 거절. `source_window_id`로 저장. |
| `timestamp` | 최대 100자, `null` 허용, 빈 문자열 거절. 날짜 파싱 없이 `source_timestamp`에 저장. |
| `event_time` | JSON 객체 또는 `null`. 내부 키와 시각 의미는 파트 간 계약에서 결정. |
| `message_id` | 최대 150자, 빈 문자열과 `null` 허용. 값이 있으면 재전송 검사에 사용. |
| `damage_class` | `NORMAL / D1 / D2 / D3` 또는 `null`. |
| `damage_probabilities` | 객체 또는 `null`. 키는 위 네 클래스만, 값은 0–1 숫자. 모든 키 포함, 총합 1, argmax 일치 조건은 강제하지 않는다. |
| `risk_score`, `risk_level` | 두 키 모두 값은 반드시 `null`. |
| `risk_status` | `PENDING_VALIDATION / EVALUATION_ERROR`. |
| `data_quality`, `evidence` | 각각 JSON 객체. 내부 키를 강제하지 않으며 객체 전체를 보존. |
| `processing_status`, `duplicate`, `out_of_order` | 상태와 두 Boolean의 조합을 아래 표로 검증. |
| `received_at` | DRF 날짜·시간으로 검증한 뒤 `ai2_received_at`으로 저장. |
| `ai1_status` | `AVAILABLE / PENDING_WARMUP`. `EVALUATION_ERROR`에서는 생략 또는 `null` 가능. `PENDING_VALIDATION`에서는 두 값 중 하나가 필수. |

```json
{
  "schema_version": "ai2-risk-evidence-v1",
  "bridge_type": "BOX",
  "experiment_id": "EXP-001",
  "window_id": "WIN-001",
  "timestamp": "2026-11-12T00:00:05Z",
  "event_time": {},
  "message_id": "ai2-WIN-001-1",
  "damage_class": "D1",
  "damage_probabilities": {"NORMAL": 0.05, "D1": 0.86, "D2": 0.06, "D3": 0.03},
  "risk_score": null,
  "risk_level": null,
  "risk_status": "PENDING_VALIDATION",
  "data_quality": {},
  "evidence": {},
  "processing_status": "PROCESSED",
  "duplicate": false,
  "out_of_order": false,
  "received_at": "2026-11-12T00:00:06Z",
  "ai1_status": "AVAILABLE"
}
```

이 예제의 빈 객체는 BE가 허용하는 최소 형식을 보여준다. `data_quality`는 결측·유효 샘플·품질 등 분석에 사용할 수 있었던 데이터 상태를, `evidence`는 모델과 분류의 근거를 기록할 자리다. 실제 내부 키와 단위는 AI② 송신 측과 맞춰 확정한다. 검증된 열 외의 입력도 `raw_payload`에 수신 JSON 객체로 보존된다.

### 6.2 처리 상태와 위험도

| `processing_status` | `duplicate` | `out_of_order` | 의미 |
| --- | --- | --- | --- |
| `PROCESSED` | false | false | AI② 정상 처리 |
| `DUPLICATE` | true | false | AI②가 의미상 중복으로 보고 |
| `WINDOW_CONFLICT` | true | false | AI②가 Window 충돌로 보고 |
| `STALE_DATA` | false | true 또는 false | AI②가 오래된 입력으로 보고 |
| `FUTURE_TIMESTAMP` | false | true 또는 false | AI②가 미래 시각으로 보고 |
| `OUT_OF_ORDER` | false | true | AI②가 역순 도착으로 보고 |

BE는 전달된 상태와 플래그의 조합을 검사한다. 데이터의 신선도·충돌·순서를 직접 재평가하는 작업은 계약 밖이다. `PROCESSED`는 AI② 처리 상태, `PENDING_VALIDATION`은 위험 정책 상태다. 예제의 `D1`은 구조 상태이며 위험 점수 0 또는 위험 등급 `NORMAL`로 변환되지 않는다. FE에서는 `null`을 위험도 미산정으로 표시할 수 있다.

### 6.3 Window 매칭과 HTTP 재전송

```mermaid
flowchart TD
    A["AI② JSON 수신"] --> B{"Serializer 통과?"}
    B -->|실패| X["400 · 저장 없음"]
    B -->|성공| C{"비어 있지 않은 message_id와 같은 raw_payload?"}
    C -->|예| D["200 · ingest_duplicate=true · 기존 결과"]
    C -->|아니오| E["window_id로 AnalysisWindow 조회"]
    E --> F["매칭 FK 또는 null로 결과 저장"]
    F --> G["201 · matched_window 및 result"]
```

Window 매칭에는 전역 고유 `AnalysisWindow.window_id`만 사용한다. `experiment_id`나 `bridge_type`의 교차 대조는 적용되지 않는다. `window_id=null` 또는 일치하는 Window가 없으면 FK는 `null`이며 전달된 원본 식별값은 보존한다. 나중에 Window가 생성되어도 자동 재연결은 수행하지 않는다.

Idempotency는 이미 저장된 결과의 `message_id`가 같고, 파싱된 `raw_payload`와 요청 JSON 객체가 같을 때 적용된다. 최초 저장은 `201`과 `matched_window`, `result`를 반환하고, 동일 요청의 순차 재전송은 `200`, `ingest_duplicate=true`와 기존 결과를 반환한다. 동일 ID라도 JSON 내용이 다르거나 ID가 비어 있으면 새 행 저장 경로를 탄다. 수신 JSON의 `duplicate`는 AI②의 의미상 판정이고, 응답의 `ingest_duplicate`는 BE의 재전송 처리 결과다. 중복 검사와 삽입이 동일한 고유 제약으로 묶여 있지 않아 동시 재전송까지의 중복 방지는 후속이다.

### 6.4 조회와 FE 연동

`GET /api/v1/ai2-analysis-results/` 및 `GET /api/v1/ai2-analysis-results/{pk}/`로 조회한다. 필터는 `bridge_id`, `window_id`, `experiment_id`, `damage_class`, `processing_status`다. `window_id`는 `source_window_id`에 적용되고, `bridge_id`는 연결된 Window의 교량을 사용해 미매칭 결과를 제외한다. 정렬은 `-backend_received_at, -id`다. FE는 Window에 연결된 결과의 센서·부재·좌표를 추가 조회해 시각화할 수 있다. `GET /api/v1/sensors/?bridge_id=BRIDGE-01`은 교량의 센서 목록과 위치 필드를 제공한다.

### 6.4.1 전문 모델 관리 조회 (FE)

모두 조회 전용이며 인증 없이 읽는다. 페이지네이션이 없어 데이터가 없으면 `[]`를 반환한다.

| 경로 | 내용 |
| --- | --- |
| `GET /api/v1/expert-models/` | 전문 모델 목록. 필터 `status`, `bridge_type`. `model_id` 순 |
| `GET /api/v1/expert-models/{model_id}/` | 단건 |
| `GET /api/v1/model-evaluations/?bridge_id=BRIDGE_DEV` | 교량별 적합성 평가. 최신순(`evaluated_at`, 없으면 `created_at`) 정렬이므로 첫 건이 최신 결과 |
| `GET /api/v1/bridges/` | 교량 응답에 `applied_model_id`(적용 중인 주 모델, 없으면 `null`) 추가 |

- `expert-models` 응답: `model_id`, `name`, `version`, `ai2_version`, `role`, `status`, `target_bridge_type`, `data_source`, `algorithm`, `required_sensors`, `applicable_conditions`, `validation_summary`, `applied_bridges`(적용 중인 교량 `bridge_id` 배열), `updated_at`.
- `model-evaluations` 응답: `id`, `bridge_id`, `decision`, `recommended_model_id`, `reason`, `validation_status`, `evaluated_at`, `source`, `created_at`. `validation_status`가 비어 있으면 AI②가 보낸 교량 상태(`bridge-ai-status`의 `models[]`)에서 같은 모델의 `hw_state_code`를 찾아 넣고, 없으면 `null`이다.
- `bridge_id`는 교량의 문자열 식별자(`BRIDGE_DEV`)이며 교량 응답의 숫자 `id`와 다르다.

### 6.5 일반 리소스 라우팅

아래 경로는 모두 `/api/v1/` 기준이다. CRUD 리소스는 컬렉션의 GET/POST, 단건의 GET/PUT/PATCH/DELETE가 등록된다.

| 리소스 | 제공 기능 |
| --- | --- |
| `bridges/`, `components/`, `sensors/`, `experiments/` | 교량·부재·센서·실험 관리 |
| `measurements/`, `measurements/batch/` | HW 단건·일괄 수신(POST, Bearer)과 목록/단건 읽기. 수정·삭제 없음 |
| `devices/` | 장치 목록/단건 읽기와 연결 상태 |
| `sensor-measurements/`, `analysis-windows/`, `anomaly-results/` | 센서별 원시 계측·분석 구간·AI① 결과 관리 |
| `risk-results/`, `alerts/`, `operation-logs/` | 위험 결과·알림·운영 로그 관리 |
| `ai2-analysis-results/` | 목록/단건 읽기와 별도 Ingest |
| `alert-histories/` | 상태 변경 이력 목록/단건 읽기 |
| `expert-models/`, `model-evaluations/` | 전문 모델 목록·교량별 적합성 평가 읽기(6.4.1). 등록은 관리자 화면·`seed_expert_models` |

## 7. API 검증 현황

`myapp/tests.py`는 HW 수신 계약을 자동 검증한다. 대상은 단건·일괄 정상 저장과 필드 보존, 일괄 부분 재전송·전체 재전송·충돌·항목 오류 시 전체 거절·최대 건수, 온도 실패 `null/false`, 타입·범위·필수값 오류, `NaN` 거절, 토큰 없음·불일치·비활성 장치·장치/교량 불일치, `event_id` 재전송 `200`과 본문 충돌 `409`, 조회 정렬·`after_id`·`limit`·필터, 수정 불가, 장치 `is_stale`, Window의 `device_measurements` 연결, 이동한 `sensor-measurements/batch/`, 등록 명령의 토큰 발급·재발급, 조회 공개·쓰기 인증 권한, 알림 `after_id`·`bridge_id`·생성/수정/삭제 차단·읽음과 상태 변경 분리, 누락 점검 명령, `measured_at` 선택 수신·형식 검증, AI② v2 수신(서비스 토큰, 저장·중복·충돌, `HELD` 점수 규칙, 알림 정책, 교량 식별·시연 분리, `AI_STATUS`, `latest_event` 순서)과 충격 이벤트·전후 1초 기록·수집 상태·교량 AI 상태 조회, 서비스 토큰 발급 명령, 시험 이벤트 명령(알림 생성·`HOLD` 미생성·삭제·표시 상태 복구), 1초 기록 보관 정리 명령(보관 기간·충격 구간·`measured_at` 기준), 전문 모델 관리(빈 목록 `[]`, 등록 명령의 중복 방지·수정값 유지, 교량 `applied_model_id`의 주 모델·교체 이력, 평가 최신순·`validation_status` 대체값, 조회 전용)이다. `python manage.py test myapp`으로 실행하며 MySQL 테스트 DB(`test_infrium_db`)를 생성한다. 2026-12-10 로컬 MySQL에서 113건 통과를 확인했다. 전문 모델 관리 추가 후 120건 통과를 확인했다(같은 날, 로컬 MySQL).

HW 연속 전송 시험은 `python manage.py check_measurements --bridge-id BRIDGE_DEV --minutes 30`으로 점검한다. 장치별로 `received_at` 순서에서 `uptime_ms` 간격이 기준 주기(중앙값)의 1.5배를 넘으면 누락, `uptime_ms`와 `received_at`이 같은 행이 2건 이상이면 중복, `uptime_ms`가 줄면 재부팅으로 센다. 저장 지연(`ingested_at - received_at`)의 최소·중앙·95%·최대를 함께 출력한다. `--device-id`, `--from/--to`, `--gap-ms`, `--show`를 지원한다. 실제 Pi4 송신과 ngrok 경유 종단 시험은 HW 송신 모듈 구현 후 진행한다.

실시간 상태는 `python manage.py be_monitor`로 본다. `http://127.0.0.1:8765`에 HW 1초 기록 수신(마지막 저장, 수신률, 공백, 포화·누락), 파트별 외부 요청 상태(ngrok 로컬 API 4040: HW·AI②·FE 마지막 요청·오류 수·요청 기록), AI② 상태와 실측 판정(충격 → BE 시간), 알림·FE 처리 기록을 3초마다 갱신해 보여 준다. 127.0.0.1에만 열리므로 ngrok(8000 전달)으로는 외부에서 열 수 없고, DB는 읽기만 한다. `--port`, `--api-port`, `--ngrok-port`, `--bridge-id`를 지원한다.

1초 기록 보관은 `python manage.py prune_measurements`로 정리한다. 시각 기준(`measured_at`, 없으면 `received_at`)이 `MEASUREMENT_RETENTION_HOURS`(기본 24시간)보다 오래된 행을 지우되, 실측 충격 이벤트의 `impact_at` ± `IMPACT_CONTEXT_MINUTES` 구간과 AnalysisWindow(v1)에 연결된 행은 남긴다. `--dry-run`으로 대상 수를 먼저 확인하고 `--hours`로 기간을 바꾼다. 지워진 기록을 HW가 다시 보내면 새 행으로 저장된다.

아래 표는 그 외 기존 API의 수동 재현 시나리오이며 자동 테스트는 없다.

| 시나리오 | 확인 항목 |
| --- | --- |
| 정상 Batch와 GET | 등록된 교량과 활성 센서로 `201`, `created_count`, 3축과 측정 시각 보존. GET 시간 필터의 포함 경계. |
| Batch 실패 | 동일 요청 내 중복 및 기존 이벤트, 타 교량 센서, 비활성 센서, 타 교량 실험, 형식 오류로 `400`. 미등록 교량은 `404`. 요청의 신규 이벤트가 저장되지 않았는지 조회. |
| 트랜잭션 | 테스트 DB에서 두 번째 행 저장 중 실패를 유도한 뒤 첫 행도 롤백됐는지 확인. |
| 사용자 흐름 | 등록 → 로그인 → 토큰으로 `me` → 로그아웃 → 같은 토큰으로 `me` 인증 실패. |
| 알림 | 목록·요약 필터, 단건/전체 읽음, 상태 변경 및 이력. 동일 상태 재전송 시 이력 수 유지. |
| AI② 정상·미매칭 | 위 JSON의 Window를 먼저 만든 경우 `matched_window=true`. 별도 미등록 ID를 보낼 때 `false`와 `raw_payload` 보존. |
| AI② 계약 위반 | 잘못된 schema, 위험값 지정, 확률 범위 위반, 상태·플래그 불일치, 객체 대신 배열을 보낼 때 `400`. |
| AI② 재전송 | 같은 ID와 같은 JSON으로 `201 → 200`, 같은 결과 ID 및 `ingest_duplicate=true`. 같은 ID에 다른 JSON을 보낼 때 별도 결과. |

## 8. GitHub 협업과 환경 관리

현재 로컬에는 `main`, `develop`, `feature/4-backend-implementation`이 있다. 이력에는 이슈 번호를 포함한 `[✨ feat #4]: …`, `[🔧 chore #2]: …` 커밋과 초기 설정 PR #3이 확인된다. 아래 규칙은 이 형태를 바탕으로 한 후속 협업 제안이다.

| 항목 | 제안 |
| --- | --- |
| Branch | `develop`에서 `feature/<이슈번호>-<작업명>`으로 분기하고 검증된 통합본은 `main`에 반영한다. |
| Issue | 파트 담당, 영향 API·데이터 모델, 완료 조건, 실패·재시도 시나리오를 기록한다. |
| Commit | 변경 목적별로 나누고 기존 타입 및 이슈 번호 형식을 따른다. 스키마 변경에는 필요한 migration을 함께 커밋한다. |
| PR | 기본 대상은 `develop`. API 예시, 테스트 결과, DB 변경과 적용 절차, HW·AI·FE 영향 범위를 적는다. |

`.env` 키는 `DJANGO_SECRET_KEY`, `DJANGO_DEBUG`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT`, 선택 키 `DEVICE_STALE_AFTER_SECONDS`(기본 10), `DEVICE_BATCH_MAX_ITEMS`(기본 600)다. 장치 토큰은 `.env`가 아니라 DB에 해시로 저장되며 원문은 발급 시 한 번만 출력된다. `.gitignore`가 `.env`와 `.env.*`를 제외하고 예시 파일을 허용한다. 현 설정은 `DEBUG` 기본값이 참이고 CORS 전체 허용이며, `ALLOWED_HOSTS`에 localhost 및 `.ngrok-free.dev`를 포함한다. 외부 연결 전 실제 비밀값은 환경 변수로 주입하고, DEBUG·호스트·CORS·API 권한을 배포 환경에 맞춰 제한하며 토큰·DB 비밀번호를 PR과 요청 기록에 포함하지 않는다.

## 9. 개발 현황과 후속 작업

| 영역 | 코드로 확인한 범위 | 남은 작업 |
| --- | --- | --- |
| 저장 기반 | 12개 업무 모델, MySQL 연결 설정, 마이그레이션, CRUD | 개발 MySQL 적용 및 런타임 확인 |
| HW 수신 | 장치 등록·Bearer 토큰, 14개 필드 검증, 단건·10초 일괄 수신(bulk_create), `event_id` 재전송 200/409, 원본 보존, 조회·`after_id`, 장치 연결 상태, 자동 테스트 | Pi4 송신 모듈과 종단 시험, 서버 부하·AI 지연 측정 후 전송 주기 확정, `event_id` 필수화 시점, 요청 제한(429), 장치 설치 이력, HTTPS 운영 주소 |
| 센서별 원시 데이터 | `sensor-measurements/` Batch 저장, event 중복 검증, 롤백, 기간 조회 | 원시 파형 계약 확정 시 사용 여부 결정 |
| AI① | Window·이상 결과 모델과 API, 입력 JSON 보관 필드, Window–HW 계측 연결 | AI①은 HW 원시 파형을 CSV로 직접 받아 BE와 직접 연동하지 않음(PR #7 코멘트). 남은 BE 작업 없음 |
| AI② | 계약 v2 수신(`GRADE_EVENT`·`AI_STATUS`, 서비스 토큰, `impact_event_id` 중복·충돌, `HELD`·`null` 보존, 시연 분리), 충격 이벤트·전후 1초 기록·교량 AI 상태 조회, 자동 테스트. v1 수신은 기록용 | AI② 실측 연동(HW → AI① → AI② → BE, #27 7556465513 순서 3–5). 합성 시연은 쓰지 않는다(AI② 공지). 1초 기록 보관 정리는 `prune_measurements`로 구현, 정기 실행 설정은 운영 환경에서 |
| 인증·알림 | 토큰 흐름, 조회 공개·쓰기 인증, 알림 목록·`after_id`·요약·읽음·상태 변경·이력, 알림 생성·수정·삭제 API 차단, v2 이벤트 알림 자동 생성(실측·`GRADE`·`WARNING`/`DANGER`) | FE 알림 정책 최종 답변(#27 안 A/B) 반영 |
| 전문 모델 관리 | 모델 목록·교량 적용 이력·적합성 평가 모델, 조회 API(`expert-models`, `model-evaluations`, 교량 `applied_model_id`), 관리자 등록, `seed_expert_models`, 자동 테스트 | AI가 평가 결과를 BE로 보내는 수신 API(형식 합의 후), 충격 이벤트 ↔ 모델 연결, AI①의 검증 요약·후보 모델 정보 반영 |
| 데이터 규모와 FE | 인덱스 및 조회 API | 실제 FE/디지털 트윈 연결 검증, 페이지네이션, 다운샘플링, 장기 보관 |

개발 우선순위는 **MySQL에서 API 검증 → 외부 연동 권한과 식별자 확정 → ESP32·Window·AI①·AI②·FE 통합 → RiskScore/RiskLevel 검증과 자동 알림 → 부하 측정 기반 최적화** 순으로 제안한다. 고주파 계측은 초당 입력 건수, 배치 지연, 재전송률, 시계열 응답 크기를 측정한 뒤 삽입 방식·페이지 크기·시각화 샘플링·원본 보존 기간을 정한다. 전체 구현률은 파트별 실행 검증 기준이 확정된 뒤 계산한다.

**백엔드 한 줄 요약** — INFRIUM BE는 원시 계측·분석 근거·알림 이력을 MySQL에 연결해 보존하고, 각 파트에 수신·조회·사용자 관리 API를 제공하는 Django 서비스다.
