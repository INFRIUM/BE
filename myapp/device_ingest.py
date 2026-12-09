# myapp/device_ingest.py
#
# HW(Pi4) → BE 구간 집계 계측 수신 계약
# 기준: INFREUM HW-BE 통신 연동 명세 v0.1 (2026-12-09)
#
# 요청 본문
# {
#   "event_id": "<UUID, 선택>",
#   "received_at": "<Pi4 수신 시각, ISO 8601 + 시간대>",
#   "measured_at": "<ESP32 1초 구간 종료 시각(Pi4 UTC 환산), 선택>",
#   "measurement": { 4절 데이터 사전 14개 필드 }
# }
#
# DRF 기본 필드는 "1.5" 같은 문자열이나 true를 숫자로 변환해
# 받아 주므로, HW 계약(유한한 숫자, boolean을 숫자로 불허)을
# 지키기 위해 JSON 자료형을 직접 검사한다.

import hashlib
import json
import math
import secrets
import uuid

from django.utils.dateparse import parse_datetime


TOKEN_BYTES = 32

TEMPERATURE_MIN_C = -55
TEMPERATURE_MAX_C = 125

UINT32_MAX = 2**32 - 1
INT32_MAX = 2**31 - 1


# =========================================================
# 장치 토큰
# =========================================================
def generate_device_token():
    return secrets.token_urlsafe(TOKEN_BYTES)


def hash_device_token(token):
    return hashlib.sha256(
        token.encode("utf-8")
    ).hexdigest()


def hash_payload(payload):
    canonical = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )

    return hashlib.sha256(
        canonical.encode("utf-8")
    ).hexdigest()


def extract_bearer_token(request):
    header = request.META.get("HTTP_AUTHORIZATION", "")

    scheme, _, token = header.partition(" ")

    if scheme.lower() != "bearer":
        return None

    token = token.strip()

    return token or None


# =========================================================
# JSON 자료형 검사
# =========================================================
def _is_int(value):
    return (
        isinstance(value, int)
        and not isinstance(value, bool)
    )


def _is_finite_number(value):
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def _non_empty_string(max_length):
    def check(value):
        if not isinstance(value, str) or not value.strip():
            return "비어 있지 않은 문자열이어야 합니다."

        if len(value) > max_length:
            return f"최대 {max_length}자입니다."

        return None

    return check


def _finite_number(minimum=None, exclusive_minimum=None):
    def check(value):
        if not _is_finite_number(value):
            return "유한한 숫자여야 합니다."

        if minimum is not None and value < minimum:
            return f"{minimum} 이상이어야 합니다."

        if (
            exclusive_minimum is not None
            and value <= exclusive_minimum
        ):
            return f"{exclusive_minimum}보다 커야 합니다."

        return None

    return check


def _integer(minimum, maximum):
    def check(value):
        if not _is_int(value):
            return "정수여야 합니다."

        if value < minimum or value > maximum:
            return f"{minimum} 이상 {maximum} 이하여야 합니다."

        return None

    return check


def _temperature(value):
    if value is None:
        return None

    if not _is_finite_number(value):
        return "유한한 숫자 또는 null이어야 합니다."

    if not TEMPERATURE_MIN_C <= value <= TEMPERATURE_MAX_C:
        return (
            f"{TEMPERATURE_MIN_C}~{TEMPERATURE_MAX_C} "
            f"범위여야 합니다."
        )

    return None


def _boolean(value):
    if not isinstance(value, bool):
        return "boolean이어야 합니다."

    return None


# 4절 데이터 사전 (received_at 제외 14개)
MEASUREMENT_FIELDS = {
    "device_id": _non_empty_string(64),
    "bridge_id": _non_empty_string(50),
    "uptime_ms": _integer(0, UINT32_MAX),
    "x_g": _finite_number(),
    "y_g": _finite_number(),
    "z_g": _finite_number(),
    "temperature_c": _temperature,
    "temperature_valid": _boolean,
    "vibration_rms_g": _finite_number(minimum=0),
    "delta_peak_g": _finite_number(minimum=0),
    "sampling_hz": _finite_number(exclusive_minimum=0),
    "samples": _integer(1, INT32_MAX),
    "clips": _integer(0, INT32_MAX),
    "missed": _integer(0, INT32_MAX),
}


# =========================================================
# 요청 본문 검증
#
# 반환: (정제된 값, 오류 dict)
# 오류가 하나라도 있으면 저장하지 않는다.
# 계약에 없는 추가 키는 거절하지 않고 raw_payload에 보존한다.
# =========================================================
def _parse_aware_datetime(value):
    """ISO 8601 + 시간대 문자열 → (datetime, None) 또는 (None, 오류 문구)."""

    if not isinstance(value, str):
        return None, "ISO 8601 문자열이어야 합니다."

    try:
        parsed = parse_datetime(value)

    except ValueError:
        parsed = None

    if parsed is None:
        return None, "ISO 8601 문자열이어야 합니다."

    if parsed.tzinfo is None:
        return None, "시간대(예: +00:00)를 포함해야 합니다."

    return parsed, None


def validate_ingest_payload(data):
    errors = {}

    if not isinstance(data, dict):
        return None, {
            "non_field_errors":
                "요청 본문은 JSON 객체여야 합니다."
        }

    cleaned = {}

    # -----------------------------------------------------
    # event_id (선택)
    # -----------------------------------------------------
    event_id = data.get("event_id")

    if event_id is None:
        cleaned["event_id"] = None

    elif not isinstance(event_id, str):
        errors["event_id"] = "UUID 문자열이어야 합니다."

    else:
        try:
            cleaned["event_id"] = uuid.UUID(event_id)

        except ValueError:
            errors["event_id"] = "UUID 문자열이어야 합니다."

    # -----------------------------------------------------
    # received_at (필수, 시간대 포함)
    # -----------------------------------------------------
    if "received_at" not in data:
        errors["received_at"] = "필수 필드입니다."

    else:
        parsed, error = _parse_aware_datetime(data.get("received_at"))

        if error:
            errors["received_at"] = error
        else:
            cleaned["received_at"] = parsed

    # -----------------------------------------------------
    # measured_at (선택, 시간대 포함)
    #
    # ESP32 1초 계측 구간이 끝난 시각을 Pi4 UTC로 환산한 값.
    # 없거나 null이면 NULL로 저장하고 received_at을 시간 기준으로 쓴다.
    # -----------------------------------------------------
    if data.get("measured_at") is None:
        cleaned["measured_at"] = None

    else:
        parsed, error = _parse_aware_datetime(data["measured_at"])

        if error:
            errors["measured_at"] = error
        else:
            cleaned["measured_at"] = parsed

    # -----------------------------------------------------
    # measurement (필수 객체)
    # -----------------------------------------------------
    measurement = data.get("measurement")

    if not isinstance(measurement, dict):
        errors["measurement"] = "JSON 객체여야 합니다."
        return None, errors

    for field, check in MEASUREMENT_FIELDS.items():

        key = f"measurement.{field}"

        if field not in measurement:
            errors[key] = "필수 필드입니다."
            continue

        message = check(measurement[field])

        if message:
            errors[key] = message
            continue

        cleaned[field] = measurement[field]

    # -----------------------------------------------------
    # 필드 간 관계
    # -----------------------------------------------------
    if not errors:

        if (
            cleaned["temperature_valid"]
            and cleaned["temperature_c"] is None
        ):
            errors["measurement.temperature_c"] = (
                "temperature_valid가 true이면 숫자여야 합니다."
            )

        if (
            not cleaned["temperature_valid"]
            and cleaned["temperature_c"] is not None
        ):
            errors["measurement.temperature_c"] = (
                "temperature_valid가 false이면 null이어야 합니다."
            )

        if cleaned["clips"] > cleaned["samples"]:
            errors["measurement.clips"] = (
                "samples 이하여야 합니다."
            )

    if errors:
        return None, errors

    return cleaned, {}


# =========================================================
# 일괄 수신 본문 검증
#
# { "items": [ <단건 본문>, ... ] }
#
# 각 항목은 단건 POST 본문과 같은 계약이다.
# 반환: ([(정제된 값, 원본 항목), ...], 오류 dict)
# 오류 키는 "items[3].measurement.x_g" 형식이다.
# =========================================================
def validate_batch_payload(data, max_items):

    if not isinstance(data, dict):
        return None, {
            "non_field_errors":
                "요청 본문은 JSON 객체여야 합니다."
        }

    items = data.get("items")

    if not isinstance(items, list) or not items:
        return None, {
            "items": "비어 있지 않은 배열이어야 합니다."
        }

    if len(items) > max_items:
        return None, {
            "items": f"한 요청에 최대 {max_items}건입니다. 나눠서 보내세요."
        }

    errors = {}
    results = []
    seen_event_ids = {}

    for index, item in enumerate(items):

        cleaned, item_errors = validate_ingest_payload(item)

        for key, message in item_errors.items():
            errors[f"items[{index}].{key}"] = message

        if item_errors:
            continue

        event_id = cleaned["event_id"]

        if event_id is not None:
            if event_id in seen_event_ids:
                errors[f"items[{index}].event_id"] = (
                    f"items[{seen_event_ids[event_id]}]과 "
                    f"event_id가 중복됩니다."
                )
                continue

            seen_event_ids[event_id] = index

        results.append((cleaned, item))

    if errors:
        return None, errors

    return results, {}
