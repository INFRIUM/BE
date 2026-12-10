# HW 회신: 최초 실측 데이터 수신 확인 결과

- 작성일: 2026-12-09
- 대상: HW 담당
- 게시: [INFRIUM/HW#3 코멘트](https://github.com/INFRIUM/HW/issues/3#issuecomment-7554152604)
- 관련: [HW 일괄 전송 연동 정보](2026-12-09-hw-batch-ingest.md), BE PR #7
- 후속: [10건 일괄 전송·재전송 테스트 확인](2026-12-09-hw-batch-test-check.md)

HW가 Pi4에서 BE로 실측 데이터 1건을 처음 전송했다(2026-12-09 23:13:48 KST, HTTP 201, `received_count` 1, `created_count` 1, `duplicate_count` 0). 이 문서는 BE DB에서 확인한 결과와 다음 테스트 요청을 기록한다.

## 1. 확인 결과: 정상 저장

| 항목 | 값 |
| --- | --- |
| 저장 건수 | 1건 (`device_measurements` 첫 행) |
| `event_id` | `04852ee5-3ac9-47f7-a2a9-0e08adf7f3fa` |
| 장치 / 교량 | `20:E7:C8:65:D8:FC` / `BRIDGE_DEV` |
| `received_at` (Pi4 수신) | 2026-12-09 23:05:18 KST (14:05:18 UTC) |
| `ingested_at` (BE 저장) | 2026-12-09 23:13:48 KST (14:13:48 UTC) |
| 가속도 `x_g` / `y_g` / `z_g` | 0.231554 / 0.96009 / 0.152539 g |
| 온도 | 23.938 °C, `temperature_valid` true |
| `vibration_rms_g` / `delta_peak_g` | 0.00791 / 0.038991 g |
| 품질 | `sampling_hz` 195.15, `samples` 201, `clips` 0, `missed` 5, `uptime_ms` 5215636 |
| 원본 JSON | 최상위 `event_id`, `received_at`, `measurement`와 `measurement` 14개 필드 모두 보존 |

측정값 14개 필드와 원본 JSON이 변경 없이 저장되었다.

## 2. 참고: 수신 시각과 저장 시각 차이

- `received_at`과 BE 저장 시각이 약 8분 30초(510초) 차이 난다.
- Pi4에 보관된 데이터를 수동으로 전송한 경우라면 정상이다.
- 10초 단위 자동 전송을 켠 뒤에는 이 차이가 약 10초 안팎이어야 한다. 크게 벌어지면 Pi4 전송 지연이나 밀린 데이터가 있다는 뜻이다.

## 3. 다음 테스트 요청: 10건 일괄 전송

1. 미전송 10건을 `POST /api/v1/measurements/batch/`로 전송한다. 기대 결과는 `201`, `created_count` 10이다.
2. 같은 10건을 그대로 한 번 더 전송한다. 기대 결과는 `200`, `created_count` 0, `duplicate_count` 10이다(재전송 중복 방지 확인).
3. 두 응답을 BE 담당에게 공유하면 BE DB의 행 수를 확인한다.
4. 이상이 없으면 10초 단위 자동 전송을 활성화한다.
