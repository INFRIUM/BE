# FE 공지: HW 계측 조회 API 변경과 장치 연결 상태 API

- 작성일: 2026-12-09
- 대상: FE 담당 (대시보드, 디지털 트윈)
- 기준: BE PR #7, 「INFREUM HW–BE 통신 연동 명세서」 v0.1
- 게시: [INFRIUM/FE#3](https://github.com/INFRIUM/FE/issues/3)
- 관련 문서: [백엔드 개발 명세 3절](../BACKEND.md)

`GET /api/v1/measurements/`의 응답이 HW 실측 1초 집계값으로 바뀌었고, 장치 연결 상태를 주는 `GET /api/v1/devices/`가 새로 생겼다. AI 판정 결과 형식은 AI② JSON 계약 v2로 바뀔 예정이라 아직 확정되지 않았다(4절).

## 1. 바뀐 것

| 경로 | 변경 |
| --- | --- |
| `GET /api/v1/measurements/` | HW 1초 집계값 목록. 응답 필드가 바뀜 |
| `GET /api/v1/measurements/{id}/` | 단건 + 원본 JSON(`raw_payload`) |
| `GET /api/v1/devices/` | 신규. 장치 위치와 연결 상태 |
| `/api/v1/sensor-measurements/` | 기존 `/measurements/`(센서별 원시 계측)가 이 경로로 이동. 형식은 그대로 |

HW가 보내는 실측은 새 `/measurements/`에만 쌓인다. 기존 필드(`sensor_id`, `measured_at`, `ax_g`, `value`, `unit`)를 쓰던 코드는 새 필드로 바꿔야 한다.

## 2. `GET /api/v1/measurements/`

ESP32 한 대가 약 1초마다 1행을 만든다. Pi4가 10초마다 10행씩 모아 보내므로 화면에는 최대 10초 늦게 나타날 수 있다.

```http
GET /api/v1/measurements/?bridge_id=BRIDGE_DEV&from=2026-12-09T09:00:00Z&to=2026-12-09T10:00:00Z&limit=500
```

| 파라미터 | 의미 |
| --- | --- |
| `bridge_id` | 교량 ID (예: `BRIDGE_DEV`) |
| `device_id` | ESP32 MAC (예: `20:E7:C8:65:D8:FC`), 대소문자 무관 |
| `from`, `to` | `received_at` 기준 시간 범위 (ISO 8601, 경계 포함). 시간대가 없으면 UTC |
| `limit` | 기본 500, 최대 5000 |
| `after_id` | 이 id보다 큰 행만 id 오름차순으로. 새 데이터만 이어서 받을 때 사용 |

`after_id`가 없으면 최신순이다. 응답은 배열이다.

```json
[
  {
    "id": 1201,
    "event_id": "8f14e45f-ceea-4e7a-9c3b-0d6b1f2a1c11",
    "device_id": "20:E7:C8:65:D8:FC",
    "bridge_id": "BRIDGE_DEV",
    "received_at": "2026-12-09T09:44:01.746882Z",
    "ingested_at": "2026-12-09T09:44:10.104311Z",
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
]
```

숫자는 형식을 보여 주는 예시 값이다.

| 필드 | 단위 | 뜻 |
| --- | --- | --- |
| `received_at` | UTC | Pi4가 ESP32 데이터를 받은 시각. 그래프 시간 축으로 쓴다 |
| `ingested_at` | UTC | BE가 저장한 시각 |
| `x_g`, `y_g`, `z_g` | g | 1초 구간 평균 가속도 (중력 성분 포함) |
| `vibration_rms_g` | g | 1초 구간 진동 세기 (평균 제거 후 3축 합성 RMS) |
| `delta_peak_g` | g | 1초 구간 연속 샘플 간 최대 변화량 |
| `temperature_c` | °C | 최근 온도. 측정 실패 시 `null` |
| `temperature_valid` | – | 온도 유효 여부 |
| `sampling_hz`, `samples`, `clips`, `missed` | Hz, 개, 회, 회 | 데이터 품질 지표 |

## 3. `GET /api/v1/devices/`

디지털 트윈에서 장치 위치와 통신 상태를 표시할 때 쓴다.

```http
GET /api/v1/devices/?bridge_id=BRIDGE_DEV
```

```json
[
  {
    "id": 1,
    "device_id": "20:E7:C8:65:D8:FC",
    "bridge": 2,
    "bridge_id": "BRIDGE_DEV",
    "name": "",
    "location": "",
    "model_x": null,
    "model_y": null,
    "model_z": null,
    "firmware_version": "",
    "is_active": true,
    "last_received_at": "2026-12-09T09:44:01.746882Z",
    "last_ingested_at": "2026-12-09T09:44:10.104311Z",
    "seconds_since_last_ingest": 3.2,
    "is_stale": false,
    "latest_measurement": { "id": 1201, "x_g": -0.527299, "…": "2절 항목과 같은 형식" },
    "created_at": "2026-12-09T13:13:20.586959Z",
    "updated_at": "2026-12-09T13:13:20.586959Z"
  }
]
```

- `is_stale`: 마지막 저장 후 기준 시간(기본 10초)이 지났거나 수신 이력이 없으면 `true`. `?stale_after=<초>`로 기준을 바꿀 수 있다. Pi4가 10초마다 보내므로 FE에서는 `stale_after=30` 정도를 권한다.
- `model_x/y/z`, `location`: 장치의 3D 좌표와 설치 위치. 아직 등록하지 않아 `null`, 빈 값이다. 좌표 원점·단위·축 방향은 FE·HW와 정한 뒤 BE가 등록한다.
- 장치 등록·수정은 BE 관리 명령으로만 하며, 이 API는 읽기 전용이다.

## 4. AI 판정 결과 표시 (확정 전)

AI②가 결과 형식을 JSON 계약 v2 초안([INFRIUM/AI-2#27](https://github.com/INFRIUM/AI-2/issues/27))으로 바꾸는 중이다. 현재 `GET /api/v1/ai2-analysis-results/`는 폐기 예정인 v1 형식이라, 결과 화면은 v2 확정과 BE의 v2 조회 API가 나온 뒤 만드는 것을 권한다.

v2 초안에서 화면에 영향을 주는 규칙:

- 교량별 `display.mode`: `GRADE`(위험등급·점수 표시), `HOLD`("AI 판정 보류" + 기본 계측만), `DEMO`(등급 + "합성 시연 (검증 아님)").
- 위험등급: `NORMAL`(0–26), `CAUTION`(26 초과–49), `WARNING`(49 초과–79), `DANGER`(79 초과–100), 판정 보류 `HELD`(점수 `null`).
- `risk_score: null`을 0으로, `HELD`를 `NORMAL`로 표시하지 않는다.
- B2 판정은 충격이 있을 때만 생긴다. 충격 사이에는 마지막 등급·점수와 판정 시각을 표시한다.
- 상시 계측(가속도, 온도, 통신 상태)은 AI 판정과 따로 표시한다.

#27 3-4절 질문 가운데 BE가 정할 항목(1, 2, 6번)은 #27에 회신했다.

| 번호 | 질문 | BE 회신 |
| --- | --- | --- |
| 1 | AI② → BE 전달 방식 | HTTP POST. AI②가 판정 결과를 BE 수신 API로 보낸다. 엔드포인트는 v2 확정 후 BE가 구현해 공지한다. |
| 2 | 충격 시각 표기 | AI②에 `impact_at`(ISO 8601 UTC) 필드 추가를 요청했다. 화면의 판정 시각은 이 값을 기준으로 한다. |
| 6 | 합성 시연 결과 저장 | 실측 결과와 분리해 저장하고 기본 조회에서 제외한다. 시연 화면에서만 별도 조건으로 조회한다. |

FE가 정할 항목(3, 4, 5번)은 의견을 요청한다. #27에 직접 남기거나 BE 담당에게 알려 주면 BE 회신에 함께 반영한다.

- 3번: "판정 오래됨" 표시 기준 시간. 마지막 판정 후 얼마가 지나면 오래된 판정으로 표시할지.
- 4번: 등급별 색·문구와 디지털 트윈에서 등급을 표시할 위치.
- 5번: 합성 시연(`DEMO`) 결과의 화면 표시 방식(배지 문구, 실측 화면과 구분 방법).

## 5. 화면 표시에서 지킬 것

- 시간 축은 `received_at`이다. "측정 시각"이 아니라 "수신 시각"으로 표기한다.
- `temperature_c`가 `null`이면 "온도 측정 실패"로 표시하고 0으로 그리지 않는다.
- `is_stale`이 `true`인 장치는 "통신 끊김"으로 표시한다. 정상이나 구조 이상으로 보이지 않게 한다.
- 1초에 약 1행이 쌓이므로 그래프는 `from`, `to`, `limit`으로 범위를 정해 요청한다.
- 계측값을 수정·삭제하는 API는 없다(`405`).
- 개발 서버 주소는 공개 저장소에 적지 않고 메신저로 따로 전달한다.
