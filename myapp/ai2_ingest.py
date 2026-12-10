# myapp/ai2_ingest.py
#
# AI② → BE HW 위험등급 수신 계약 (JSON 계약 v2)
# 기준: INFRIUM/AI-2#27 AI② 수정안 3-3·3-4절, BE 회신 7555775253
#
# POST /api/v1/ai2-hw-grades/ingest/
#
# GRADE_EVENT (판정 1건마다)
# {
#   "schema_version": "ai2-hw-grade-v2-draft",
#   "message_type": "GRADE_EVENT",
#   "demo": false,
#   "provenance": {...},
#   "bridges": [{"bridge": "TRUSS", "bridge_id": "BRIDGE_DEV"(선택),
#                "models": [...], "display": {"mode": "HOLD", "text": "..."}}],
#   "events": [{"impact_event_id": "<UUID>", "bridge": "TRUSS", ...}]
# }
#
# AI_STATUS (10초마다)
# {
#   "schema_version": "...", "message_type": "AI_STATUS", "demo": false,
#   "bridges": [{"bridge": "TRUSS", "ai_status_at": "...Z", "ai1_state": "OK"}],
#   "events": []
# }
#
# HW 수신과 같이 JSON 자료형을 직접 검사한다(문자열 숫자, boolean 숫자 불허).
# 계약 밖 추가 키는 거절하지 않고 raw_payload에 보존한다.

import uuid

from .device_ingest import (
    _is_finite_number,
    _parse_aware_datetime,
)


SCHEMA_PREFIX = "ai2-hw-grade-v2"

GRADE_EVENT = "GRADE_EVENT"
AI_STATUS = "AI_STATUS"
MESSAGE_TYPES = (GRADE_EVENT, AI_STATUS)

RISK_LEVELS = ("NORMAL", "CAUTION", "WARNING", "DANGER", "HELD")
DISPLAY_MODES = ("GRADE", "HOLD", "DEMO")


def _string(value, max_length, required=True):
    """(값, 오류). 선택 필드는 None이면 빈 문자열."""

    if value is None:
        if required:
            return None, "필수 필드입니다."
        return "", None

    if not isinstance(value, str):
        return None, "문자열이어야 합니다."

    if required and not value.strip():
        return None, "비어 있지 않은 문자열이어야 합니다."

    if len(value) > max_length:
        return None, f"최대 {max_length}자입니다."

    return value, None


def _optional_number(value):
    if value is None:
        return None, None

    if not _is_finite_number(value):
        return None, "유한한 숫자 또는 null이어야 합니다."

    return value, None


def _optional_time(value):
    if value is None:
        return None, None

    return _parse_aware_datetime(value)


def _validate_bridge(item, message_type, prefix, errors):
    if not isinstance(item, dict):
        errors[prefix] = "JSON 객체여야 합니다."
        return None

    cleaned = {}

    for key, max_length, required in (
        ("bridge", 30, True),
        ("bridge_id", 50, False),
        ("ai1_state", 30, message_type == AI_STATUS),
    ):
        value, error = _string(item.get(key), max_length, required)

        if error:
            errors[f"{prefix}.{key}"] = error
        else:
            cleaned[key] = value

    ai_status_at = item.get("ai_status_at")

    if message_type == AI_STATUS and ai_status_at is None:
        errors[f"{prefix}.ai_status_at"] = "필수 필드입니다."

    else:
        parsed, error = _optional_time(ai_status_at)

        if error:
            errors[f"{prefix}.ai_status_at"] = error
        else:
            cleaned["ai_status_at"] = parsed

    display = item.get("display")
    cleaned["display_mode"] = ""
    cleaned["display_text"] = ""

    if display is not None:
        if not isinstance(display, dict):
            errors[f"{prefix}.display"] = "JSON 객체여야 합니다."

        else:
            mode = display.get("mode")

            if mode not in DISPLAY_MODES:
                errors[f"{prefix}.display.mode"] = (
                    f"{'/'.join(DISPLAY_MODES)} 중 하나여야 합니다."
                )
            else:
                cleaned["display_mode"] = mode

            text, error = _string(display.get("text"), 200, required=False)

            if error:
                errors[f"{prefix}.display.text"] = error
            else:
                cleaned["display_text"] = text

    models_state = item.get("models")

    if models_state is not None and not isinstance(models_state, list):
        errors[f"{prefix}.models"] = "배열이어야 합니다."
    else:
        cleaned["models"] = models_state

    return cleaned


def _validate_event(item, prefix, errors):
    if not isinstance(item, dict):
        errors[prefix] = "JSON 객체여야 합니다."
        return None

    cleaned = {}

    # impact_event_id (필수 UUID)
    value = item.get("impact_event_id")

    if not isinstance(value, str):
        errors[f"{prefix}.impact_event_id"] = "UUID 문자열이어야 합니다."

    else:
        try:
            cleaned["impact_event_id"] = uuid.UUID(value)
        except ValueError:
            errors[f"{prefix}.impact_event_id"] = "UUID 문자열이어야 합니다."

    for key, max_length, required in (
        ("bridge", 30, True),
        ("bridge_id", 50, False),
        ("ai1_model", 100, True),
        ("ai1_model_version", 50, True),
        ("risk_level_ko", 20, False),
        ("hold_code", 200, False),
        ("hold_reason", 2000, False),
        ("hold_text", 500, False),
        ("reason", 2000, False),
    ):
        value, error = _string(item.get(key), max_length, required)

        if error:
            errors[f"{prefix}.{key}"] = error
        else:
            cleaned[key] = value

    # 시각: impact_at 필수, judged_at·graded_at 선택
    if item.get("impact_at") is None:
        errors[f"{prefix}.impact_at"] = "필수 필드입니다."

    else:
        parsed, error = _parse_aware_datetime(item["impact_at"])

        if error:
            errors[f"{prefix}.impact_at"] = error
        else:
            cleaned["impact_at"] = parsed

    for key in ("judged_at", "graded_at"):
        parsed, error = _optional_time(item.get(key))

        if error:
            errors[f"{prefix}.{key}"] = error
        else:
            cleaned[key] = parsed

    score_ratio, error = _optional_number(item.get("score_ratio"))

    if error:
        errors[f"{prefix}.score_ratio"] = error
    else:
        cleaned["score_ratio"] = score_ratio

    # 등급과 점수: HELD이면 점수 null, 그 외에는 0–100 숫자
    risk_level = item.get("risk_level")

    if risk_level not in RISK_LEVELS:
        errors[f"{prefix}.risk_level"] = (
            f"{'/'.join(RISK_LEVELS)} 중 하나여야 합니다."
        )

    else:
        cleaned["risk_level"] = risk_level

    risk_score = item.get("risk_score")

    if risk_level == "HELD":
        if risk_score is not None:
            errors[f"{prefix}.risk_score"] = (
                "risk_level이 HELD이면 null이어야 합니다."
            )
        else:
            cleaned["risk_score"] = None

    elif risk_level in RISK_LEVELS:
        if not _is_finite_number(risk_score):
            errors[f"{prefix}.risk_score"] = "0–100 숫자여야 합니다."

        elif not 0 <= risk_score <= 100:
            errors[f"{prefix}.risk_score"] = "0–100 범위여야 합니다."

        else:
            cleaned["risk_score"] = risk_score

    # AI① 지표 (ind_*): 숫자 또는 null
    indicators = {}

    for key, value in item.items():
        if not key.startswith("ind_"):
            continue

        number, error = _optional_number(value)

        if error:
            errors[f"{prefix}.{key}"] = error
        else:
            indicators[key] = number

    cleaned["indicators"] = indicators

    return cleaned


def validate_ai2_message(data, max_events):
    """반환: (정제된 메시지, 오류 dict). 오류가 있으면 아무것도 저장하지 않는다."""

    if not isinstance(data, dict):
        return None, {
            "non_field_errors": "요청 본문은 JSON 객체여야 합니다."
        }

    errors = {}
    cleaned = {}

    schema_version = data.get("schema_version")

    if (
        not isinstance(schema_version, str)
        or not schema_version.startswith(SCHEMA_PREFIX)
        or len(schema_version) > 50
    ):
        errors["schema_version"] = f"{SCHEMA_PREFIX}로 시작하는 문자열이어야 합니다."
    else:
        cleaned["schema_version"] = schema_version

    message_type = data.get("message_type")

    if message_type not in MESSAGE_TYPES:
        errors["message_type"] = f"{'/'.join(MESSAGE_TYPES)} 중 하나여야 합니다."
    else:
        cleaned["message_type"] = message_type

    demo = data.get("demo")

    if not isinstance(demo, bool):
        errors["demo"] = "boolean이어야 합니다."
    else:
        cleaned["demo"] = demo

    bridges = data.get("bridges", [])
    events = data.get("events", [])

    if not isinstance(bridges, list):
        errors["bridges"] = "배열이어야 합니다."
        bridges = []

    if not isinstance(events, list):
        errors["events"] = "배열이어야 합니다."
        events = []

    if message_type == AI_STATUS:
        if not bridges:
            errors["bridges"] = "AI_STATUS에는 교량이 1개 이상 필요합니다."
        if events:
            errors["events"] = "AI_STATUS의 events는 비어 있어야 합니다."

    if message_type == GRADE_EVENT:
        if not events:
            errors["events"] = "GRADE_EVENT에는 판정이 1건 이상 필요합니다."
        elif len(events) > max_events:
            errors["events"] = f"한 요청은 최대 {max_events}건입니다."

    if errors.get("message_type") is None and message_type in MESSAGE_TYPES:
        cleaned["bridges"] = [
            _validate_bridge(item, message_type, f"bridges[{i}]", errors)
            for i, item in enumerate(bridges)
        ]

        cleaned["events"] = []
        seen = set()

        for i, item in enumerate(events if "events" not in errors else []):
            event = _validate_event(item, f"events[{i}]", errors)

            if event is None:
                continue

            key = event.get("impact_event_id")

            if key is not None and key in seen:
                errors[f"events[{i}].impact_event_id"] = "요청 안에서 중복됩니다."

            seen.add(key)
            cleaned["events"].append((event, item))

    if errors:
        return None, errors

    return cleaned, {}
