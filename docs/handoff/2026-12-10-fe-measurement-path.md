# FE 조회 경로 재안내: HW 1초 기록은 `/measurements/`

- 작성일: 2026-12-10
- 대상: FE 담당
- 게시: [INFRIUM/FE#3 BE 요청](https://github.com/INFRIUM/FE/issues/3#issuecomment-7557411901)
- 근거: BE 개발 서버 요청 기록(2026-12-10 00:58~01:03 KST). FE가 `/sensor-measurements/`(v1, 빈 배열)를 10초마다 조회하고 `/measurements/`, `/bridge-ai-status/`는 조회하지 않음. GitHub의 FE 코드(`FE-JUNGSU` 352b6d5)는 `/api/v1/measurements/`를 씀
- 메신저로도 같은 내용 전달
- 관련: [FE 알림 연동 결과 확인](2026-12-10-fe-alert-integration-check.md), [AI② 연동 순서 3](2026-12-10-ai2-integration-step3.md)

## 게시 내용


BE 개발 서버 요청 기록(2026-12-10 00:58~01:03 KST)을 확인했습니다. HW 1초 기록은 정상 수신 중이지만, FE에서 조회하는 경로가 달라 화면에 HW 값이 나오지 않는 상태로 보입니다.

### 1. 현재 FE 요청 (10초 주기)
| FE 요청 | 응답 | 비고 |
| --- | --- | --- |
| `GET /api/v1/sensor-measurements/?bridge_id=BRIDGE_DEV`, `BOX_01` | `200`, 빈 배열 | v1 센서별 원시 계측 경로. HW 1초 기록은 여기에 없음 |
| `GET /api/v1/alerts/`, `impact-events/{id}/`, `impact-events/{id}/measurements/` | `200` | 정상 |
| `GET /api/v1/devices/` | `200` (5분간 3회) | |
| `GET /api/v1/bridge-ai-status/` | 요청 없음 | |

### 2. 변경 요청
1. **HW 1초 기록:** `GET /api/v1/measurements/?bridge_id=BRIDGE_DEV`로 조회해 주세요.
   - 새 기록 이어받기: `?bridge_id=BRIDGE_DEV&after_id=<마지막 id>&limit=1000` (id 오름차순)
   - 기간 조회: `?bridge_id=BRIDGE_DEV&from=...&to=...&limit=500` (`received_at` 기준, 최신순)
   - 필드: `x_g`, `y_g`, `z_g`, `temperature_c`, `temperature_valid`, `vibration_rms_g`, `delta_peak_g`, `sampling_hz`, `samples`, `clips`, `missed`, `uptime_ms`, `received_at`, `measured_at`
   - 현재 4,000행 이상 저장되어 있습니다.
2. **장치 통신 상태:** `GET /api/v1/devices/?bridge_id=BRIDGE_DEV`의 `is_stale`(10초), `latest_measurement`
3. **AI 상태 배지·"AI 연결 끊김":** `GET /api/v1/bridge-ai-status/?bridge_id=BRIDGE_DEV`의 `display_mode`, `latest_event`, `is_ai_stale`(60초)
4. `BOX_01`은 이번 시연 범위가 아니므로 조회하지 않아도 됩니다.

### 3. 참고
- HW는 보관분을 함께 보내고 있어 지금 들어오는 기록의 `received_at`이 현재보다 늦습니다(약 47분 전 기록 수신 중). 보관분 전송이 끝나면 실시간으로 맞춰집니다.
- 경로 변경 후 알려 주시면 BE 요청 기록으로 다시 확인하겠습니다.
