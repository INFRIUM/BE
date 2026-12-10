# FE 조회 경로 변경 확인

- 작성일: 2026-12-10
- 대상: FE 담당
- 게시: [INFRIUM/FE#3 BE 확인](https://github.com/INFRIUM/FE/issues/3#issuecomment-7558216264)
- 받은 내용
  - [FE 경로 수정](https://github.com/INFRIUM/FE/issues/3#issuecomment-7557782987): `/measurements/`, `/devices/`, `/bridge-ai-status/` 사용, `HOLD` 이력 B안 적용
  - [AI① 첫 충격 시험 요청·자동 업로드 규격](https://github.com/INFRIUM/AI-2/issues/27#issuecomment-7557572629): HW → AI① 구간, BE 관련 없음
  - [HW 확인](https://github.com/INFRIUM/AI-2/issues/27#issuecomment-7557687369): HW → BE 자동 일괄 전송 시작, 충격 전후 5분 1초 기록 송신 유지
  - [AI② 연결 준비](https://github.com/INFRIUM/AI-2/issues/27#issuecomment-7557350201): AI①에 AI② 주소·토큰 전달
- 관련: [FE 조회 경로 재안내](2026-12-10-fe-measurement-path.md)

## 게시 내용


FE 수정(7557782987) 후 BE 개발 서버 요청 기록(2026-12-10 01:23~01:27 KST)을 확인했습니다.

| FE 요청 | 결과 |
| --- | --- |
| `GET /api/v1/measurements/?bridge_id=BRIDGE_DEV` (최근 20건, 최근 5분 기간 조회) | `200`, 4분간 48회 |
| `GET /api/v1/bridge-ai-status/?bridge_id=BRIDGE_DEV` | `200`, 40회 |
| `GET /api/v1/devices/?bridge_id=BRIDGE_DEV&stale_after=10` | `200`, 61회 |

1. **정상 반영 확인했습니다.** HW 보관분 전송이 끝나 현재 Pi4 수신 → BE 저장 차이는 약 10초이고, 최근 5분 기록은 265행입니다.
2. **장치 `stale_after` 조정 권장:** Pi4가 10초마다 10건씩 묶어 보내므로 `stale_after=10`이면 전송과 전송 사이에 `is_stale`이 잠깐 `true`가 될 수 있습니다. `stale_after=30`을 권장합니다(12-09 안내와 같음).
3. **`HOLD` 이력 B안 확인했습니다.** BE 응답은 그대로이며 변경할 것은 없습니다.
4. **처리 상태와 `changed_by`:** 처리 상태를 바꾼 뒤 알려 주시면 BE DB에서 `changed_by` 기록을 확인해 회신하겠습니다. 현재 이력은 0건입니다.
