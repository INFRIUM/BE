# AI 회신: PR #7 AI① 코멘트 확인과 BE 연동 현황

- 작성일: 2026-12-09
- 대상: AI① 담당, AI② 담당
- 기준: BE PR #7 AI① 코멘트(2026-12-09), [INFRIUM/AI-2#27](https://github.com/INFRIUM/AI-2/issues/27) JSON 계약 v2 초안
- 관련 문서: [프로젝트 전체 개발 문서](../INFRIUM.md), [백엔드 개발 명세 6절](../BACKEND.md)

## 1. AI①: 코멘트 내용대로 정리

PR #7의 AI① 코멘트를 BE 문서에 반영했다.

| 데이터 | 경로 | BE 역할 |
| --- | --- | --- |
| B2 판정용 원시 파형 (3축 가속도, 실제 샘플링 주파수, 타임스탬프) | HW → AI①, CSV 직접 전달 | 없음. 원시 파형 API는 만들지 않는다 |
| 1초 집계값 (PR #7) | HW(Pi4) → BE, 10초마다 일괄 | 저장, 모니터링·디지털 트윈 표시 |
| AI 판정 결과 | AI① → AI② → BE | 수신·저장, FE 제공 (2절) |

- AI①은 BE API를 호출하지 않는다. BE의 `GET /api/v1/measurements/?after_id=`와 `analysis-windows`의 `device_measurements`는 구현되어 있지만 AI① 연동에는 쓰지 않는다. 앞서 전달한 "AI①이 BE에서 가져가는 방식(pull), Window 생성" 안내는 철회한다.
- 센서는 가속도 MPU-6050, 온도 DS18B20이며 B2는 MPU-6050 가속도만 쓴다는 점을 확인했다.
- AI①에 따로 요청할 BE 작업은 없다.

## 2. AI②: JSON 계약 v2와 BE 현재 상태

- BE에는 이전 v1(`ai2-risk-evidence-v1`) 수신 API `POST /api/v1/ai2-analysis-results/ingest/`만 구현되어 있다.
- v1은 `risk_score`·`risk_level`이 항상 `null`이어야 통과한다. v2는 이 값이 채워지고 `HELD`, `display.mode`, `demo`가 있어서 v1 API로는 v2를 받을 수 없다.
- BE는 v2 수신·저장·조회를 새로 구현한다. v2 초안의 4절 규칙(`null`·`HELD` 보존, `HOLD` 표시, `demo` 결과를 실측과 분리)은 저장 단계부터 지킨다.
- #27 3-4절 질문 6개(전달 방식, 판정 시각, 판정 오래됨 기준, 색·문구, DEMO 표시, 저장 필드·보존 기간)에는 BE가 FE와 의견을 맞춘 뒤 #27에 댓글로 회신한다. 전달 방식이 정해지면 그에 맞춰 v2 구현을 시작한다.

## 3. 요청

- v2 초안이 바뀌면 #27에 알려 주면 BE 문서와 구현에 반영한다.
- 실측 결과의 `schema_version`이 `ai2-hw-grade-v2`로 확정되면 알려 준다. BE는 `-draft`와 확정본을 구분해 받을 수 있게 만든다.
