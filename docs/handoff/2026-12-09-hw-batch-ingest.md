# HW 회신: Pi4 → BE 10초 일괄 전송 연동 정보

- 작성일: 2026-12-09
- 대상: HW 담당 (Pi4 → BE 송신 모듈 구현)
- 기준: 「INFREUM HW–BE 통신 연동 명세서」 v0.1, BE PR #7
- 관련 문서: [백엔드 개발 명세 3.1·3.1.1절](../BACKEND.md)

HW가 요청한 7개 항목에 대한 BE 회신이다. ESP32 → Pi4는 약 1초 단위로 전송하고, Pi4는 SQLite에 개별 저장한 뒤 10초마다 평균 없이 개별 측정값을 일괄 전송하는 구조를 기준으로 한다.

## 1. 일괄 수신 API 주소

```
POST <BE 개발 서버 주소>/api/v1/measurements/batch/
```

- 개발 서버 주소는 공개 저장소에 적지 않고 메신저로 따로 전달한다. 개발용 ngrok 주소라서 바뀔 수 있으므로 코드에 고정하지 말고 설정값(환경 변수 등)으로 둔다.
- 경로 끝의 `/`까지 포함한다. 빠지면 404다.
- 이상 이벤트처럼 즉시 보내야 하는 값은 `POST /api/v1/measurements/`(끝에 `batch/` 없음)로 보낸다. 본문은 아래 `items` 항목 하나와 같은 형식이다.

## 2. 요청 형식과 예시

```
Authorization: Bearer <장치 토큰>
Content-Type: application/json
```

장치 토큰은 비공개 채널로 따로 전달했다. 저장소, 이슈, PR에는 올리지 않는다.

```json
{
  "items": [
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
    },
    {
      "event_id": "3c9a1d2e-7b4f-4e8a-b1c6-5d2e9f0a7b33",
      "received_at": "2026-12-09T09:44:02.751230+00:00",
      "measurement": {
        "device_id": "20:E7:C8:65:D8:FC",
        "bridge_id": "BRIDGE_DEV",
        "uptime_ms": 58398,
        "x_g": -0.526981,
        "y_g": 0.320877,
        "z_g": 0.767802,
        "temperature_c": null,
        "temperature_valid": false,
        "vibration_rms_g": 0.003412,
        "delta_peak_g": 0.010954,
        "sampling_hz": 196.02,
        "samples": 202,
        "clips": 0,
        "missed": 4
      }
    }
  ]
}
```

- 숫자는 형식을 보여 주는 예시 값이며 실제 측정값이 아니다.
- 각 항목은 명세서 3절 `GET /api/v1/latest` 결과의 구조(`received_at` + `measurement`)에 `event_id`를 더한 것이다.
- 두 번째 항목은 온도 측정 실패를 보내는 방법이다. `temperature_c`는 `null`, `temperature_valid`는 `false`다.

## 3. 필수 필드와 데이터 타입

| 필드 | 타입 | 필수 | 조건 |
| --- | --- | --- | --- |
| `items` | 배열 | ✅ | 1~600건 |
| `event_id` | 문자열(UUID) | 권장 | 행마다 고유. 재전송 중복 방지에 필요(5절) |
| `received_at` | 문자열 | ✅ | ISO 8601, 시간대 포함 (예: `2026-12-09T09:44:01+00:00`) |
| `measurement.device_id` | 문자열 | ✅ | `20:E7:C8:65:D8:FC` (대소문자 무관) |
| `measurement.bridge_id` | 문자열 | ✅ | `BRIDGE_DEV` |
| `uptime_ms` | 정수 | ✅ | 0 ~ 4294967295 |
| `x_g`, `y_g`, `z_g` | 숫자 | ✅ | 유한한 값 |
| `temperature_c` | 숫자 또는 `null` | ✅ | −55 ~ 125. 측정 실패 시 `null` |
| `temperature_valid` | boolean | ✅ | `false`면 `temperature_c`는 `null`, `true`면 숫자 |
| `vibration_rms_g`, `delta_peak_g` | 숫자 | ✅ | 0 이상 |
| `sampling_hz` | 숫자 | ✅ | 0보다 큼 |
| `samples` | 정수 | ✅ | 1 이상 |
| `clips` | 정수 | ✅ | 0 이상, `samples` 이하 |
| `missed` | 정수 | ✅ | 0 이상 |

자주 거절되는 경우:

- 숫자를 문자열로 보냄: `0.32`는 되고 `"0.32"`는 안 된다.
- 숫자 자리에 `true`/`false`를 넣거나, `temperature_valid`에 `1`/`0`을 넣음.
- 정수 필드에 `201.0`처럼 소수점을 붙임.
- `NaN`, `Infinity`.
- `received_at`에 시간대가 없음 (`2026-12-09T09:44:01`).

표에 없는 필드(`boot_id`, `firmware_version` 등)는 거절하지 않고 원본 JSON에 그대로 보관한다.

## 4. 정상·실패 응답 형식

정상:

```json
{"status": "received", "received_count": 10, "created_count": 10, "duplicate_count": 0}
```

- `201`: 한 건 이상 새로 저장
- `200`: 보낸 항목이 모두 이미 저장된 재전송
- 둘 다 성공이므로 Pi4 SQLite에서 전송 완료로 처리한다.

실패:

```json
{
  "status": "error",
  "code": "INVALID_PAYLOAD",
  "detail": "필드 검증 실패",
  "errors": {"items[3].measurement.samples": "정수여야 합니다."}
}
```

`errors`에 몇 번째 항목의 어느 필드가 왜 틀렸는지 담긴다.

| HTTP | `code` | 의미 | Pi4 처리 |
| --- | --- | --- | --- |
| 400 | `INVALID_JSON` | JSON 해석 실패 | 재시도해도 같으므로 격리 후 원인 확인 |
| 400 | `INVALID_PAYLOAD` | 필드 오류, 항목 수 초과 등 | 격리 후 `errors` 확인 |
| 401 | `UNAUTHORIZED`, `INVALID_TOKEN` | 토큰 없음 또는 틀림 | 토큰 확인, 무한 재시도 금지 |
| 403 | `DEVICE_INACTIVE`, `DEVICE_MISMATCH`, `BRIDGE_MISMATCH` | 장치 비활성, 토큰과 `device_id`·`bridge_id` 불일치 | 설정 확인 |
| 409 | `EVENT_CONFLICT` | 이미 저장된 `event_id`에 다른 값. `errors.event_ids`에 목록 | 격리 후 확인 |
| 5xx, 연결 실패, 타임아웃 | – | 서버 쪽 장애 | SQLite에 유지하고 백오프 재시도 |

묶음 안에 400·403·409에 해당하는 항목이 하나라도 있으면 묶음 전체가 저장되지 않는다. 일부만 저장되는 경우는 없으므로, 실패 시 묶음 전체를 미전송 상태로 둔다.

## 5. 재전송 시 중복 처리 기준

- 각 행을 SQLite에 저장할 때 UUID `event_id`를 한 번만 생성해 함께 저장한다. 재전송 때는 새로 만들지 않고 저장된 값을 그대로 쓴다.
- BE는 `event_id`로 판단한다.
  - 이미 저장된 `event_id` + 같은 값: 건너뛰고 `duplicate_count`로 센다(중복 저장 없음).
  - 이미 저장된 `event_id` + 다른 값: `409`, 묶음 전체 저장 안 됨.
  - 처음 보는 `event_id`: 저장.
- 응답을 받지 못해 같은 묶음을 다시 보내거나, 일부가 이미 저장된 밀린 데이터를 섞어 보내도 새 행만 저장된다.
- "같은 값"은 JSON 내용 기준이다. 키 순서와 공백은 달라도 되지만 숫자 값은 처음 보낸 것과 같아야 한다. 재전송 시 다시 계산하거나 반올림하지 않고 저장된 값을 그대로 보낸다.
- 한 묶음 안에 같은 `event_id`가 두 번 있으면 `400`이다.
- `event_id`가 없으면 중복을 구분할 수 없어 보낼 때마다 새로 저장된다. 재전송 기능을 켜기 전에 반드시 넣는다.

## 6. 장치 토큰 외 필요한 ID

- 추가로 필요한 ID는 없다.
- 각 항목의 `measurement.device_id`는 `20:E7:C8:65:D8:FC`, `measurement.bridge_id`는 `BRIDGE_DEV`다. 토큰에 등록된 정보와 다르면 `403`이다.
- 센서 ID는 필요 없다. 장치(ESP32) 단위로 관리한다.
- 한 묶음에는 토큰 주인인 ESP32의 데이터만 넣는다. ESP32가 여러 대가 되면 장치별로 토큰을 발급하고 장치별로 나눠 보낸다.

## 7. 일괄 전송 최대 개수

- 한 요청에 최대 600건이다. 평소에는 10초에 10건이다.
- 통신 장애 뒤 밀린 데이터는 600건씩 나눠 보낸다. 600건을 넘으면 `400`이다.

## 테스트 참고

- 응답으로 JSON 대신 ngrok 경고 HTML이 오면 요청 헤더에 `ngrok-skip-browser-warning: true`를 추가한다.
- 첫 전송 후 응답 코드와 본문을 BE 담당에게 알려 주면 BE에서 저장 여부를 확인한다.
- 10초는 초기 전송 주기이며, 서버 부하와 AI 분석 지연을 측정한 뒤 최종 주기를 정한다.
