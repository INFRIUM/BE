# FE 공지: 알림 API 변경 (쓰기 요청 로그인 필요, `after_id`·`bridge_id` 추가)

- 작성일: 2026-12-10
- 대상: FE 담당
- 게시: [INFRIUM/FE#3 코멘트](https://github.com/INFRIUM/FE/issues/3#issuecomment-7555571633)
- 기준: BE PR #7 커밋 `be722cb`
- 관련: [FE 알림·이벤트 상세 연동 회신](2026-12-10-fe-alert-event-api.md), [백엔드 개발 명세 4·5절](../BACKEND.md)

[FE 알림·이벤트 상세 연동 회신](2026-12-10-fe-alert-event-api.md)에서 "현재 구현"으로 안내한 알림 API에 권한 정책이 바뀌었다. 이 문서는 바뀐 내용을 FE에 알린 기록이다.

## 1. 변경 내용

| 구분 | 변경 |
| --- | --- |
| 조회 (`GET`) | 변경 없음. 로그인 없이 조회한다. |
| 쓰기 요청 | 로그인 토큰이 필요하다. 없으면 `401`을 반환한다. |
| 알림 생성·수정·삭제 | API로 할 수 없다(`405`). 알림은 BE가 분석 결과로 만든다. |
| 알림 목록 | `after_id` 조건과 `bridge_id`(문자열) 필드를 추가했다. |

로그인 토큰이 필요한 요청:

- `POST /api/v1/alerts/{id}/read/`
- `POST /api/v1/alerts/read-all/`
- `POST /api/v1/alerts/{id}/status/`
- 교량·센서 등 리소스의 등록·수정·삭제

HW 수신(`/measurements/`)은 이번 변경과 관계없이 장치 토큰으로 인증한다.

## 2. 로그인 토큰 사용

1. `POST /api/v1/auth/login/`에 `{"email": "...", "password": "..."}`를 보내면 응답에 `token`이 온다.
2. 쓰기 요청 헤더에 `Authorization: Token <token>`을 붙인다.

- FE `API.js`의 `setAccessToken`은 로그인 응답의 `token`을 `Token` 방식으로 붙인다(`FE-JUNGSU` 브랜치, 2026-11-26 기준 확인). 최신 로컬 코드는 확인하지 못했으므로 FE에 확인을 요청했다.
- 처리 상태를 바꾸면 처리 이력(`changed_by`)에 로그인한 사용자가 기록된다.

## 3. 새 알림만 이어 받기

```http
GET /api/v1/alerts/?after_id=<마지막으로 받은 id>
```

- 지정한 id보다 큰 알림만 id 오름차순으로 반환한다. 처음에는 `after_id=0`으로 시작한다.
- `bridge_id`, `risk_level`, `status`, `is_read` 조건과 함께 쓸 수 있다.
- `after_id`를 주지 않으면 이전처럼 최신 발생순이다.

## 4. FE 요청

- 읽음을 서버에 저장하도록 바꿀 때 로그인 토큰을 붙인다.
- 현재 화면에 있는 쓰기 요청이 로그인 상태에서 동작하는지 확인한다.
- `impact_event_id` 등 이벤트 연결 필드는 AI② v2 형식이 확정된 뒤 추가한다.
