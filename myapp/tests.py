# myapp/tests.py
#
# HW(Pi4) → BE 구간 집계 계측 수신 계약 테스트
# 기준: INFREUM HW-BE 통신 연동 명세 v0.1 6·7·13절
#
# 아래 측정값은 명세 3절 예시의 구조를 따른 테스트 입력이며
# 실제 계측 DB에 저장되지 않는다 (Django 테스트 DB 사용).

import copy
import io
import uuid
from datetime import timedelta

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from .device_ingest import generate_device_token, hash_device_token
from django.contrib.auth import get_user_model

from .management.commands.check_measurements import analyze_rows
from .models import (
    Alert,
    AlertStatusHistory,
    AnalysisWindow,
    Bridge,
    BridgeAIState,
    BridgeModelAssignment,
    ExpertModel,
    ImpactEvent,
    ModelEvaluation,
    ServiceToken,
    Device,
    DeviceMeasurement,
    Measurement,
    RiskResult,
    Sensor,
)


DEVICE_ID = "20:E7:C8:65:D8:FC"
MEASUREMENTS_URL = "/api/v1/measurements/"
DEVICES_URL = "/api/v1/devices/"
ALERTS_URL = "/api/v1/alerts/"


def login(client, username="operator"):
    """쓰기 API 테스트용 사용자 토큰 인증."""
    user, _ = get_user_model().objects.get_or_create(username=username)
    client.force_authenticate(user=user)
    return user


def make_payload(**measurement_overrides):
    measurement = {
        "device_id": DEVICE_ID,
        "bridge_id": "BRIDGE_DEV",
        "uptime_ms": 57396,
        "x_g": -0.527299,
        "y_g": 0.321051,
        "z_g": 0.767257,
        "temperature_c": 19.188,
        "temperature_valid": True,
        "vibration_rms_g": 0.003589,
        "delta_peak_g": 0.011768,
        "sampling_hz": 195.15,
        "samples": 201,
        "clips": 0,
        "missed": 5,
    }

    measurement.update(measurement_overrides)

    return {
        "received_at": "2026-12-09T09:44:01.746882+00:00",
        "measurement": measurement,
    }


class DeviceIngestTestBase(TestCase):

    def setUp(self):
        self.bridge = Bridge.objects.create(
            bridge_id="BRIDGE_DEV",
            bridge_type="STEEL_BOX",
        )

        self.other_bridge = Bridge.objects.create(
            bridge_id="BOX_01",
            bridge_type="STEEL_BOX",
        )

        self.token = generate_device_token()

        self.device = Device.objects.create(
            device_id=DEVICE_ID,
            bridge=self.bridge,
            token_hash=hash_device_token(self.token),
        )

        self.client = APIClient()

    def post(self, payload, token=None, **extra):
        if token is None:
            token = self.token

        headers = {}

        if token:
            headers["HTTP_AUTHORIZATION"] = f"Bearer {token}"

        headers.update(extra)

        return self.client.post(
            MEASUREMENTS_URL,
            payload,
            format="json",
            **headers,
        )


# =========================================================
# 정상 수신
# =========================================================
class IngestSuccessTests(DeviceIngestTestBase):

    def test_valid_payload_is_stored_without_changing_fields(self):
        payload = make_payload()

        response = self.post(payload)

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["status"], "received")

        row = DeviceMeasurement.objects.get(
            pk=response.data["measurement_id"]
        )

        self.assertEqual(row.device, self.device)
        self.assertEqual(row.bridge, self.bridge)
        self.assertEqual(row.uptime_ms, 57396)
        self.assertEqual(row.x_g, -0.527299)
        self.assertEqual(row.temperature_c, 19.188)
        self.assertTrue(row.temperature_valid)
        self.assertEqual(row.sampling_hz, 195.15)
        self.assertEqual(row.samples, 201)
        self.assertEqual(row.missed, 5)
        self.assertEqual(row.raw_payload, payload)
        self.assertIsNone(row.event_id)

        self.assertEqual(
            row.received_at.isoformat(),
            "2026-12-09T09:44:01.746882+00:00",
        )

        # Pi4 수신 시각과 Django 저장 시각은 분리된다.
        self.assertNotEqual(row.received_at, row.ingested_at)

    def test_temperature_failure_keeps_null_and_false(self):
        response = self.post(
            make_payload(
                temperature_c=None,
                temperature_valid=False,
            )
        )

        self.assertEqual(response.status_code, 201)

        row = DeviceMeasurement.objects.get()

        self.assertIsNone(row.temperature_c)
        self.assertFalse(row.temperature_valid)

    def test_extra_keys_are_preserved_in_raw_payload(self):
        payload = make_payload(boot_id="boot-1")
        payload["schema_version"] = "hw-v0.1"

        response = self.post(payload)

        self.assertEqual(response.status_code, 201)
        self.assertEqual(
            DeviceMeasurement.objects.get().raw_payload,
            payload,
        )

    def test_mac_address_case_is_ignored(self):
        response = self.post(
            make_payload(device_id=DEVICE_ID.lower())
        )

        self.assertEqual(response.status_code, 201)


# =========================================================
# 본문 오류: 400, 저장 없음
# =========================================================
class IngestValidationTests(DeviceIngestTestBase):

    def assertRejected(self, payload, field):
        response = self.post(payload)

        self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(response.data["status"], "error")
        self.assertEqual(response.data["code"], "INVALID_PAYLOAD")
        self.assertIn(field, response.data["errors"])
        self.assertEqual(DeviceMeasurement.objects.count(), 0)

    def test_missing_field(self):
        payload = make_payload()
        del payload["measurement"]["missed"]

        self.assertRejected(payload, "measurement.missed")

    def test_missing_received_at(self):
        payload = make_payload()
        del payload["received_at"]

        self.assertRejected(payload, "received_at")

    def test_received_at_without_timezone(self):
        payload = make_payload()
        payload["received_at"] = "2026-12-09T09:44:01"

        self.assertRejected(payload, "received_at")

    def test_boolean_is_not_a_number(self):
        self.assertRejected(
            make_payload(x_g=True),
            "measurement.x_g",
        )

    def test_numeric_string_is_not_a_number(self):
        self.assertRejected(
            make_payload(y_g="0.32"),
            "measurement.y_g",
        )

    def test_float_is_not_an_integer(self):
        self.assertRejected(
            make_payload(samples=201.0),
            "measurement.samples",
        )

    def test_number_is_not_a_boolean(self):
        self.assertRejected(
            make_payload(temperature_valid=1),
            "measurement.temperature_valid",
        )

    def test_negative_rms(self):
        self.assertRejected(
            make_payload(vibration_rms_g=-0.1),
            "measurement.vibration_rms_g",
        )

    def test_zero_sampling_hz(self):
        self.assertRejected(
            make_payload(sampling_hz=0),
            "measurement.sampling_hz",
        )

    def test_clips_greater_than_samples(self):
        self.assertRejected(
            make_payload(samples=10, clips=11),
            "measurement.clips",
        )

    def test_temperature_out_of_range(self):
        self.assertRejected(
            make_payload(temperature_c=130.0),
            "measurement.temperature_c",
        )

    def test_valid_temperature_requires_value(self):
        self.assertRejected(
            make_payload(temperature_c=None, temperature_valid=True),
            "measurement.temperature_c",
        )

    def test_invalid_temperature_requires_null(self):
        self.assertRejected(
            make_payload(temperature_c=19.0, temperature_valid=False),
            "measurement.temperature_c",
        )

    def test_invalid_event_id(self):
        payload = make_payload()
        payload["event_id"] = "not-a-uuid"

        self.assertRejected(payload, "event_id")

    def test_measurement_must_be_object(self):
        self.assertRejected(
            {"received_at": "2026-12-09T09:44:01+00:00", "measurement": []},
            "measurement",
        )

    def test_nan_is_rejected_as_invalid_json(self):
        response = self.client.post(
            MEASUREMENTS_URL,
            data='{"received_at": "2026-12-09T09:44:01+00:00", '
                 '"measurement": {"x_g": NaN}}',
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {self.token}",
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data["code"], "INVALID_JSON")
        self.assertEqual(DeviceMeasurement.objects.count(), 0)


# =========================================================
# 인증·권한: 401/403, 저장 없음
# =========================================================
class IngestAuthTests(DeviceIngestTestBase):

    def test_missing_token(self):
        response = self.post(make_payload(), token="")

        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.data["code"], "UNAUTHORIZED")
        self.assertEqual(response["WWW-Authenticate"], "Bearer")
        self.assertEqual(DeviceMeasurement.objects.count(), 0)

    def test_wrong_token(self):
        response = self.post(make_payload(), token="wrong-token")

        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.data["code"], "INVALID_TOKEN")
        self.assertEqual(DeviceMeasurement.objects.count(), 0)

    def test_drf_token_scheme_is_not_accepted(self):
        response = self.client.post(
            MEASUREMENTS_URL,
            make_payload(),
            format="json",
            HTTP_AUTHORIZATION=f"Token {self.token}",
        )

        self.assertEqual(response.status_code, 401)

    def test_inactive_device(self):
        self.device.is_active = False
        self.device.save()

        response = self.post(make_payload())

        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.data["code"], "DEVICE_INACTIVE")
        self.assertEqual(DeviceMeasurement.objects.count(), 0)

    def test_device_id_must_match_token(self):
        response = self.post(
            make_payload(device_id="AA:BB:CC:DD:EE:FF")
        )

        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.data["code"], "DEVICE_MISMATCH")
        self.assertEqual(DeviceMeasurement.objects.count(), 0)

    def test_bridge_id_must_match_registration(self):
        response = self.post(make_payload(bridge_id="BOX_01"))

        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.data["code"], "BRIDGE_MISMATCH")
        self.assertEqual(DeviceMeasurement.objects.count(), 0)


# =========================================================
# event_id 재전송: 200 / 409
# =========================================================
class IngestReplayTests(DeviceIngestTestBase):

    def test_same_event_and_body_returns_200_without_new_row(self):
        payload = make_payload()
        payload["event_id"] = str(uuid.uuid4())

        first = self.post(payload)
        second = self.post(copy.deepcopy(payload))

        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(second.data["status"], "received")
        self.assertTrue(second.data["duplicate"])

        self.assertEqual(
            second.data["measurement_id"],
            first.data["measurement_id"],
        )

        self.assertEqual(DeviceMeasurement.objects.count(), 1)

    def test_same_event_with_different_body_returns_409(self):
        payload = make_payload()
        payload["event_id"] = str(uuid.uuid4())

        self.post(payload)

        changed = copy.deepcopy(payload)
        changed["measurement"]["x_g"] = 0.1

        response = self.post(changed)

        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data["code"], "EVENT_CONFLICT")
        self.assertEqual(DeviceMeasurement.objects.count(), 1)

    def test_without_event_id_each_post_is_stored(self):
        self.post(make_payload())
        self.post(make_payload())

        self.assertEqual(DeviceMeasurement.objects.count(), 2)


# =========================================================
# 일괄 수신: Pi4가 1초 단위 데이터 10건을 한 요청으로 전송
# =========================================================
BATCH_URL = "/api/v1/measurements/batch/"


def make_batch(count=10, with_event_id=True):
    base = timezone.now() - timedelta(seconds=count)

    items = []

    for i in range(count):
        item = make_payload(uptime_ms=1000 * i, x_g=-0.5 + i / 1000)
        item["received_at"] = (base + timedelta(seconds=i)).isoformat()

        if with_event_id:
            item["event_id"] = str(uuid.uuid4())

        items.append(item)

    return {"items": items}


class BatchIngestTests(DeviceIngestTestBase):

    def post_batch(self, body, token=None):
        if token is None:
            token = self.token

        headers = {}

        if token:
            headers["HTTP_AUTHORIZATION"] = f"Bearer {token}"

        return self.client.post(
            BATCH_URL,
            body,
            format="json",
            **headers,
        )

    def test_ten_one_second_rows_are_stored_without_averaging(self):
        body = make_batch(10)

        response = self.post_batch(body)

        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["status"], "received")
        self.assertEqual(response.data["received_count"], 10)
        self.assertEqual(response.data["created_count"], 10)
        self.assertEqual(response.data["duplicate_count"], 0)

        rows = list(DeviceMeasurement.objects.order_by("uptime_ms"))

        self.assertEqual(len(rows), 10)
        self.assertEqual(
            [row.x_g for row in rows],
            [item["measurement"]["x_g"] for item in body["items"]],
        )
        self.assertEqual(rows[3].raw_payload, body["items"][3])

    def test_items_without_event_id_are_accepted(self):
        response = self.post_batch(make_batch(3, with_event_id=False))

        self.assertEqual(response.status_code, 201)
        self.assertEqual(DeviceMeasurement.objects.count(), 3)

    def test_full_resend_returns_200_without_new_rows(self):
        body = make_batch(10)

        self.post_batch(body)
        response = self.post_batch(copy.deepcopy(body))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["created_count"], 0)
        self.assertEqual(response.data["duplicate_count"], 10)
        self.assertEqual(DeviceMeasurement.objects.count(), 10)

    def test_partial_resend_saves_only_new_rows(self):
        first = make_batch(10)
        self.post_batch(first)

        # 통신 장애 뒤 밀린 데이터: 앞 5건은 이미 저장됨
        backlog = {
            "items": first["items"][5:] + make_batch(5)["items"],
        }

        response = self.post_batch(backlog)

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["created_count"], 5)
        self.assertEqual(response.data["duplicate_count"], 5)
        self.assertEqual(DeviceMeasurement.objects.count(), 15)

    def test_single_then_batch_resend_is_duplicate(self):
        body = make_batch(2)

        self.post(body["items"][0])

        response = self.post_batch(body)

        self.assertEqual(response.data["created_count"], 1)
        self.assertEqual(response.data["duplicate_count"], 1)

    def test_conflicting_resend_returns_409_and_saves_nothing(self):
        first = make_batch(2)
        self.post_batch(first)

        changed = copy.deepcopy(first["items"][0])
        changed["measurement"]["x_g"] = 0.9

        response = self.post_batch({
            "items": [changed] + make_batch(3)["items"],
        })

        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data["code"], "EVENT_CONFLICT")
        self.assertEqual(
            response.data["errors"]["event_ids"],
            [first["items"][0]["event_id"]],
        )
        self.assertEqual(DeviceMeasurement.objects.count(), 2)

    def test_one_invalid_item_rejects_whole_batch(self):
        body = make_batch(10)
        body["items"][7]["measurement"]["samples"] = "201"

        response = self.post_batch(body)

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data["code"], "INVALID_PAYLOAD")
        self.assertIn("items[7].measurement.samples", response.data["errors"])
        self.assertEqual(DeviceMeasurement.objects.count(), 0)

    def test_duplicate_event_id_inside_batch(self):
        body = make_batch(3)
        body["items"][2]["event_id"] = body["items"][0]["event_id"]

        response = self.post_batch(body)

        self.assertEqual(response.status_code, 400)
        self.assertIn("items[2].event_id", response.data["errors"])
        self.assertEqual(DeviceMeasurement.objects.count(), 0)

    def test_other_device_item_rejects_whole_batch(self):
        body = make_batch(3)
        body["items"][1]["measurement"]["device_id"] = "AA:BB:CC:DD:EE:FF"

        response = self.post_batch(body)

        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.data["code"], "DEVICE_MISMATCH")
        self.assertIn("items[1]", response.data["detail"])
        self.assertEqual(DeviceMeasurement.objects.count(), 0)

    def test_empty_and_missing_items(self):
        for body in ({"items": []}, {}, {"items": {}}):
            response = self.post_batch(body)

            self.assertEqual(response.status_code, 400)
            self.assertIn("items", response.data["errors"])

    @override_settings(DEVICE_BATCH_MAX_ITEMS=5)
    def test_too_many_items(self):
        response = self.post_batch(make_batch(6))

        self.assertEqual(response.status_code, 400)
        self.assertIn("items", response.data["errors"])
        self.assertEqual(DeviceMeasurement.objects.count(), 0)

    def test_requires_device_token(self):
        response = self.post_batch(make_batch(2), token="")

        self.assertEqual(response.status_code, 401)
        self.assertEqual(DeviceMeasurement.objects.count(), 0)

    def test_batch_rows_are_listed_by_after_id(self):
        self.post_batch(make_batch(10))

        response = self.client.get(
            MEASUREMENTS_URL,
            {"after_id": 0},
        )

        self.assertEqual(len(response.data), 10)
        self.assertEqual(
            [item["uptime_ms"] for item in response.data],
            [1000 * i for i in range(10)],
        )


# =========================================================
# 조회: FE·AI①
# =========================================================
class MeasurementQueryTests(DeviceIngestTestBase):

    def setUp(self):
        super().setUp()

        base = timezone.now() - timedelta(minutes=10)

        self.rows = []

        for i in range(3):
            payload = make_payload(uptime_ms=1000 * i)
            payload["received_at"] = (
                base + timedelta(seconds=i)
            ).isoformat()

            response = self.post(payload)

            self.rows.append(response.data["measurement_id"])

    def test_list_is_newest_first(self):
        response = self.client.get(MEASUREMENTS_URL)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [item["id"] for item in response.data],
            list(reversed(self.rows)),
        )

        item = response.data[0]

        self.assertEqual(item["device_id"], DEVICE_ID)
        self.assertEqual(item["bridge_id"], "BRIDGE_DEV")
        self.assertNotIn("raw_payload", item)

    def test_after_id_is_ascending_for_incremental_pull(self):
        response = self.client.get(
            MEASUREMENTS_URL,
            {"after_id": self.rows[0]},
        )

        self.assertEqual(
            [item["id"] for item in response.data],
            self.rows[1:],
        )

    def test_limit(self):
        response = self.client.get(MEASUREMENTS_URL, {"limit": 1})

        self.assertEqual(len(response.data), 1)

    def test_invalid_limit(self):
        response = self.client.get(MEASUREMENTS_URL, {"limit": 0})

        self.assertEqual(response.status_code, 400)

    def test_filters(self):
        self.assertEqual(
            len(self.client.get(
                MEASUREMENTS_URL,
                {"bridge_id": "BOX_01"},
            ).data),
            0,
        )

        self.assertEqual(
            len(self.client.get(
                MEASUREMENTS_URL,
                {"device_id": DEVICE_ID.lower()},
            ).data),
            3,
        )

    def test_retrieve_includes_raw_payload(self):
        response = self.client.get(
            f"{MEASUREMENTS_URL}{self.rows[0]}/"
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("raw_payload", response.data)

    def test_measurements_are_not_editable(self):
        url = f"{MEASUREMENTS_URL}{self.rows[0]}/"

        self.assertEqual(self.client.put(url, {}).status_code, 405)
        self.assertEqual(self.client.patch(url, {}).status_code, 405)
        self.assertEqual(self.client.delete(url).status_code, 405)


# =========================================================
# 장치 연결 상태: 디지털 트윈
# =========================================================
class DeviceStatusTests(DeviceIngestTestBase):

    def test_device_without_data_is_stale(self):
        response = self.client.get(DEVICES_URL)

        self.assertEqual(response.status_code, 200)

        item = response.data[0]

        self.assertEqual(item["device_id"], DEVICE_ID)
        self.assertIsNone(item["last_ingested_at"])
        self.assertIsNone(item["latest_measurement"])
        self.assertTrue(item["is_stale"])
        self.assertNotIn("token_hash", item)

    def test_recent_measurement_is_not_stale(self):
        self.post(make_payload())

        item = self.client.get(DEVICES_URL).data[0]

        self.assertFalse(item["is_stale"])
        self.assertEqual(
            item["latest_measurement"]["x_g"],
            -0.527299,
        )

    @override_settings(DEVICE_STALE_AFTER_SECONDS=5)
    def test_old_measurement_is_stale(self):
        self.post(make_payload())

        DeviceMeasurement.objects.update(
            ingested_at=timezone.now() - timedelta(seconds=30)
        )

        item = self.client.get(DEVICES_URL).data[0]

        self.assertTrue(item["is_stale"])
        self.assertGreaterEqual(
            item["seconds_since_last_ingest"],
            30,
        )

    def test_devices_are_read_only(self):
        # 로그인하지 않으면 권한 검사에서 먼저 401
        response = self.client.post(
            DEVICES_URL,
            {"device_id": "X"},
            format="json",
        )

        self.assertEqual(response.status_code, 401)

        # 로그인해도 장치 등록은 관리 명령으로만 (405)
        login(self.client)

        response = self.client.post(
            DEVICES_URL,
            {"device_id": "X"},
            format="json",
        )

        self.assertEqual(response.status_code, 405)


# =========================================================
# AI① Window가 HW 계측을 묶을 수 있다
# =========================================================
class AnalysisWindowLinkTests(DeviceIngestTestBase):

    def test_window_links_device_measurements(self):
        login(self.client)

        ids = [
            self.post(make_payload()).data["measurement_id"]
            for _ in range(2)
        ]

        response = self.client.post(
            "/api/v1/analysis-windows/",
            {
                "window_id": "WIN-DEV-001",
                "bridge": self.bridge.pk,
                "start_at": "2026-12-09T09:44:00Z",
                "end_at": "2026-12-09T09:44:02Z",
                "device_measurements": ids,
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201, response.data)

        window = AnalysisWindow.objects.get(window_id="WIN-DEV-001")

        self.assertEqual(
            sorted(window.device_measurements.values_list("id", flat=True)),
            sorted(ids),
        )


# =========================================================
# 기존 센서별 원시 계측은 /sensor-measurements/로 이동
# =========================================================
class SensorMeasurementRouteTests(DeviceIngestTestBase):

    def test_batch_moved_to_sensor_measurements(self):
        login(self.client)

        Sensor.objects.create(
            bridge=self.other_bridge,
            sensor_id="ACC_BOX_01",
            sensor_type="ACC",
            location="center",
            default_unit="g",
        )

        response = self.client.post(
            "/api/v1/sensor-measurements/batch/",
            {
                "bridge_id": "BOX_01",
                "measurements": [
                    {
                        "event_id": "EVT-1",
                        "sensor_id": "ACC_BOX_01",
                        "measured_at": "2026-12-09T09:00:00Z",
                        "ax_g": 0.01,
                        "ay_g": 0.0,
                        "az_g": 1.0,
                    }
                ],
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(Measurement.objects.count(), 1)

        self.assertEqual(
            len(self.client.get("/api/v1/sensor-measurements/").data),
            1,
        )


# =========================================================
# 장치 등록 명령
# =========================================================
class RegisterDeviceCommandTests(TestCase):

    def setUp(self):
        Bridge.objects.create(
            bridge_id="BRIDGE_DEV",
            bridge_type="STEEL_BOX",
        )

    def register(self, *args):
        out = io.StringIO()

        call_command("register_device", *args, stdout=out)

        return out.getvalue()

    def issued_token(self, output):
        lines = output.splitlines()
        index = next(
            i for i, line in enumerate(lines)
            if line.startswith("장치 토큰")
        )

        return next(
            line for line in lines[index + 1:]
            if line.strip()
        ).strip()

    def test_register_issues_working_token(self):
        output = self.register(
            "--device-id", DEVICE_ID.lower(),
            "--bridge-id", "BRIDGE_DEV",
        )

        token = self.issued_token(output)

        device = Device.objects.get()

        self.assertEqual(device.device_id, DEVICE_ID)
        self.assertNotEqual(device.token_hash, token)
        self.assertEqual(device.token_hash, hash_device_token(token))

        response = APIClient().post(
            MEASUREMENTS_URL,
            make_payload(),
            format="json",
            HTTP_AUTHORIZATION=f"Bearer {token}",
        )

        self.assertEqual(response.status_code, 201)

    def test_reissue_invalidates_old_token(self):
        old = self.issued_token(
            self.register(
                "--device-id", DEVICE_ID,
                "--bridge-id", "BRIDGE_DEV",
            )
        )

        new = self.issued_token(
            self.register(
                "--device-id", DEVICE_ID,
                "--issue-token",
            )
        )

        self.assertNotEqual(old, new)

        response = APIClient().post(
            MEASUREMENTS_URL,
            make_payload(),
            format="json",
            HTTP_AUTHORIZATION=f"Bearer {old}",
        )

        self.assertEqual(response.status_code, 401)

    def test_update_without_reissue_prints_no_token(self):
        self.register(
            "--device-id", DEVICE_ID,
            "--bridge-id", "BRIDGE_DEV",
        )

        output = self.register(
            "--device-id", DEVICE_ID,
            "--deactivate",
        )

        self.assertNotIn("장치 토큰", output)
        self.assertFalse(Device.objects.get().is_active)


# =========================================================
# API 권한: 조회는 공개, 쓰기는 로그인 토큰 필요
# =========================================================
class ApiPermissionTests(DeviceIngestTestBase):

    def test_read_is_public(self):
        self.assertEqual(self.client.get("/api/v1/bridges/").status_code, 200)
        self.assertEqual(self.client.get(ALERTS_URL).status_code, 200)

    def test_write_requires_login(self):
        body = {"bridge_id": "BOX_02", "bridge_type": "STEEL_BOX"}

        response = self.client.post("/api/v1/bridges/", body, format="json")
        self.assertEqual(response.status_code, 401)
        self.assertFalse(Bridge.objects.filter(bridge_id="BOX_02").exists())

        login(self.client)

        response = self.client.post("/api/v1/bridges/", body, format="json")
        self.assertEqual(response.status_code, 201, response.data)

    def test_ai2_ingest_requires_login(self):
        response = self.client.post(
            "/api/v1/ai2-analysis-results/ingest/", {}, format="json"
        )
        self.assertEqual(response.status_code, 401)

    def test_device_ingest_keeps_device_token_auth(self):
        # 사용자 토큰 없이 장치 토큰만으로 저장된다.
        self.assertEqual(self.post(make_payload()).status_code, 201)
        # 장치 토큰이 없으면 기존과 같이 401 UNAUTHORIZED.
        response = self.post(make_payload(), token="")
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.data["code"], "UNAUTHORIZED")


# =========================================================
# 알림 API: 조회·after_id·읽음·처리 상태
# =========================================================
class AlertApiTests(DeviceIngestTestBase):

    def setUp(self):
        super().setUp()

        window = AnalysisWindow.objects.create(
            window_id="WIN-ALERT",
            bridge=self.bridge,
            start_at=timezone.now() - timedelta(seconds=10),
            end_at=timezone.now(),
        )

        self.alerts = []

        for index, level in enumerate(["WARNING", "DANGER", "WARNING"]):
            risk = RiskResult.objects.create(
                bridge=self.bridge,
                window=window,
                risk_score=60 + index,
                risk_level=level,
                model_version=f"test-{index}",
            )
            self.alerts.append(
                Alert.objects.create(
                    bridge=self.bridge,
                    risk_result=risk,
                    risk_level=level,
                )
            )

    def ids(self, response):
        return [item["id"] for item in response.data]

    def test_list_includes_bridge_id(self):
        response = self.client.get(ALERTS_URL)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data[0]["bridge_id"], "BRIDGE_DEV")
        self.assertIn("alert_id", response.data[0])

    def test_after_id_returns_newer_alerts_ascending(self):
        first = self.alerts[0].id

        response = self.client.get(ALERTS_URL, {"after_id": first})

        self.assertEqual(
            self.ids(response),
            [self.alerts[1].id, self.alerts[2].id],
        )

        response = self.client.get(
            ALERTS_URL, {"after_id": self.alerts[2].id}
        )
        self.assertEqual(response.data, [])

    def test_after_id_combines_with_filters(self):
        response = self.client.get(
            ALERTS_URL,
            {"after_id": 0, "risk_level": "WARNING"},
        )

        self.assertEqual(
            self.ids(response),
            [self.alerts[0].id, self.alerts[2].id],
        )

    def test_after_id_must_be_non_negative_integer(self):
        for value in ("abc", "-1"):
            response = self.client.get(ALERTS_URL, {"after_id": value})
            self.assertEqual(response.status_code, 400, value)

    def test_alert_create_update_delete_not_allowed(self):
        login(self.client)
        url = f"{ALERTS_URL}{self.alerts[0].id}/"

        self.assertEqual(self.client.post(ALERTS_URL, {}).status_code, 405)
        self.assertEqual(self.client.put(url, {}).status_code, 405)
        self.assertEqual(self.client.patch(url, {}).status_code, 405)
        self.assertEqual(self.client.delete(url).status_code, 405)
        self.assertEqual(Alert.objects.count(), 3)

    def test_read_and_status_are_separate_and_need_login(self):
        alert = self.alerts[0]
        read_url = f"{ALERTS_URL}{alert.id}/read/"
        status_url = f"{ALERTS_URL}{alert.id}/status/"

        self.assertEqual(self.client.post(read_url).status_code, 401)

        user = login(self.client)

        response = self.client.post(read_url)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data["is_read"])
        self.assertEqual(response.data["status"], "UNCONFIRMED")

        response = self.client.post(
            status_url,
            {"status": "INSPECTING", "note": "현장 확인"},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["status"], "INSPECTING")

        history = AlertStatusHistory.objects.get(alert=alert)
        self.assertEqual(history.to_status, "INSPECTING")
        self.assertEqual(history.changed_by, user)

    def test_summary_counts_unread(self):
        login(self.client)
        self.client.post(f"{ALERTS_URL}{self.alerts[0].id}/read/")

        response = self.client.get(f"{ALERTS_URL}summary/")

        self.assertEqual(response.data["total_count"], 3)
        self.assertEqual(response.data["unread_count"], 2)


# =========================================================
# 1초 기록 누락·중복 점검 명령
# =========================================================
class CheckMeasurementsTests(DeviceIngestTestBase):

    def save(self, uptime_ms, received_at, **overrides):
        payload = make_payload(uptime_ms=uptime_ms, **overrides)
        payload["received_at"] = received_at.isoformat()
        response = self.post(payload)
        self.assertEqual(response.status_code, 201, response.data)

    def run_command(self, *args):
        out = io.StringIO()
        call_command("check_measurements", *args, stdout=out)
        return out.getvalue()

    def test_analyze_rows_finds_gap_duplicate_and_reboot(self):
        base = timezone.now()
        uptimes = [1000, 2030, 3060, 6150, 7180, 500, 1530]
        rows = [
            (i, uptime, base + timedelta(seconds=i), base + timedelta(seconds=i + 2))
            for i, uptime in enumerate(uptimes)
        ]
        # 같은 기록(uptime_ms·received_at 동일)을 다른 event_id로 다시 받은 경우
        rows.insert(2, (99, rows[1][1], rows[1][2], rows[1][3]))

        result = analyze_rows(rows)

        self.assertEqual(result["period_ms"], 1030)
        self.assertEqual(len(result["gaps"]), 1)
        self.assertEqual(result["missing"], 2)  # 3060 → 6150
        self.assertEqual(result["duplicates"], 1)
        self.assertEqual(len(result["reboots"]), 1)  # 7180 → 500
        self.assertEqual(result["lags"][0], 2.0)

    def test_command_reports_clean_sequence(self):
        base = timezone.now() - timedelta(minutes=5)

        for i in range(5):
            self.save(1000 + 1030 * i, base + timedelta(seconds=i))

        output = self.run_command("--bridge-id", "BRIDGE_DEV", "--minutes", "30")

        self.assertIn(DEVICE_ID, output)
        self.assertIn("저장 건수: 5", output)
        self.assertIn("누락: 0구간", output)
        self.assertIn("결과: 누락·중복 없음", output)

    def test_command_reports_gap(self):
        base = timezone.now() - timedelta(minutes=5)

        for i, uptime in enumerate([1000, 2030, 3060, 4090, 7180]):
            self.save(uptime, base + timedelta(seconds=i))

        output = self.run_command("--device-id", DEVICE_ID.lower())

        self.assertIn("누락: 1구간, 약 2건", output)
        self.assertIn("결과: 누락 또는 중복 있음", output)

    def test_command_with_no_rows(self):
        output = self.run_command("--bridge-id", "NONE")
        self.assertIn("조건에 맞는 기록이 없습니다.", output)


# =========================================================
# measured_at: ESP32 1초 계측 구간 종료 시각 (선택)
# =========================================================
class MeasuredAtTests(DeviceIngestTestBase):

    def test_measured_at_is_optional(self):
        response = self.post(make_payload())

        self.assertEqual(response.status_code, 201)
        row = DeviceMeasurement.objects.get(pk=response.data["measurement_id"])
        self.assertIsNone(row.measured_at)

        payload = make_payload(uptime_ms=58426)
        payload["measured_at"] = None
        self.assertEqual(self.post(payload).status_code, 201)

    def test_measured_at_is_stored_and_returned(self):
        payload = make_payload()
        payload["measured_at"] = "2026-12-09T09:44:01.512Z"

        response = self.post(payload)

        self.assertEqual(response.status_code, 201, response.data)
        row = DeviceMeasurement.objects.get(pk=response.data["measurement_id"])
        self.assertEqual(
            row.measured_at.isoformat(),
            "2026-12-09T09:44:01.512000+00:00",
        )
        self.assertEqual(row.raw_payload["measured_at"], payload["measured_at"])

        listed = self.client.get(MEASUREMENTS_URL).data[0]
        self.assertEqual(listed["measured_at"], "2026-12-09T09:44:01.512000Z")

    def test_measured_at_needs_timezone_and_iso_string(self):
        for value in ("2026-12-09T09:44:01.512", "not-a-time", 1733737441):
            payload = make_payload()
            payload["measured_at"] = value

            response = self.post(payload)

            self.assertEqual(response.status_code, 400, value)
            self.assertIn("measured_at", response.data["errors"])

        self.assertEqual(DeviceMeasurement.objects.count(), 0)

    def test_batch_item_measured_at(self):
        body = make_batch(2)
        body["items"][0]["measured_at"] = "2026-12-09T09:44:01.000Z"
        body["items"][1]["measured_at"] = "bad"

        response = self.client.post(
            BATCH_URL,
            body,
            format="json",
            HTTP_AUTHORIZATION=f"Bearer {self.token}",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("items[1].measured_at", response.data["errors"])
        self.assertEqual(DeviceMeasurement.objects.count(), 0)


# =========================================================
# AI② 계약 v2: 충격 이벤트 수신 (POST /api/v1/ai2-hw-grades/ingest/)
# =========================================================
AI2_INGEST_URL = "/api/v1/ai2-hw-grades/ingest/"
IMPACT_EVENTS_URL = "/api/v1/impact-events/"
BRIDGE_AI_STATUS_URL = "/api/v1/bridge-ai-status/"


def make_grade_event(
    impact_event_id=None,
    impact_at="2026-12-15T05:12:30.123Z",
    risk_level="WARNING",
    risk_score=62.4,
    **overrides,
):
    event = {
        "impact_event_id": impact_event_id or str(uuid.uuid4()),
        "bridge": "TRUSS",
        "bridge_id": "BRIDGE_DEV",
        "ai1_model": "B2_HW_FREEDECAY_FREQ",
        "ai1_model_version": "1.0",
        "impact_at": impact_at,
        "judged_at": "2026-12-15T05:13:02.400Z",
        "graded_at": "2026-12-15T05:13:02.650Z",
        "score_ratio": 2.4,
        "risk_score": risk_score,
        "risk_level": risk_level,
        "risk_level_ko": "경고",
        "hold_code": "",
        "reason": "AI① r 2.4 → 경고 62.4점",
    }
    event.update(overrides)
    return event


def make_grade_message(*events, demo=False, display_mode="GRADE", bridge_id="BRIDGE_DEV"):
    bridge = {
        "bridge": "TRUSS",
        "models": [{"model_family": "B2", "hw_state_code": "HW_SUITABLE"}],
    }

    if bridge_id is not None:
        bridge["bridge_id"] = bridge_id

    if display_mode is not None:
        bridge["display"] = {"mode": display_mode, "text": "표시 문구"}

    return {
        "schema_version": "ai2-hw-grade-v2-draft",
        "message_type": "GRADE_EVENT",
        "demo": demo,
        "provenance": {"ai2_code_commit": "test"},
        "bridges": [bridge],
        "events": list(events) or [make_grade_event()],
    }


def make_status_message(ai_status_at="2026-12-15T05:12:40.000Z", ai1_state="OK"):
    return {
        "schema_version": "ai2-hw-grade-v2-draft",
        "message_type": "AI_STATUS",
        "demo": False,
        "bridges": [{
            "bridge": "TRUSS",
            "bridge_id": "BRIDGE_DEV",
            "ai_status_at": ai_status_at,
            "ai1_state": ai1_state,
        }],
        "events": [],
    }


class AI2IngestTestBase(DeviceIngestTestBase):

    def setUp(self):
        super().setUp()
        self.service_token = generate_device_token()
        ServiceToken.objects.create(
            name="AI2",
            token_hash=hash_device_token(self.service_token),
            issued_at=timezone.now(),
        )

    def send(self, body, token=None):
        token = self.service_token if token is None else token
        headers = {"HTTP_AUTHORIZATION": f"Bearer {token}"} if token else {}
        return self.client.post(AI2_INGEST_URL, body, format="json", **headers)


class AI2IngestAuthTests(AI2IngestTestBase):

    def test_requires_service_token(self):
        self.assertEqual(self.send(make_grade_message(), token="").status_code, 401)
        self.assertEqual(self.send(make_grade_message(), token="wrong").status_code, 401)
        # HW 장치 토큰으로는 받을 수 없다.
        self.assertEqual(self.send(make_grade_message(), token=self.token).status_code, 401)
        self.assertEqual(ImpactEvent.objects.count(), 0)

    def test_inactive_service_token(self):
        ServiceToken.objects.update(is_active=False)
        response = self.send(make_grade_message())
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.data["code"], "INVALID_TOKEN")

    def test_user_login_token_is_not_needed(self):
        # 전역 쓰기 권한(사용자 토큰)과 별개로 서비스 토큰만으로 받는다.
        self.assertEqual(self.send(make_grade_message()).status_code, 201)


class AI2GradeEventTests(AI2IngestTestBase):

    def test_grade_event_is_stored(self):
        event = make_grade_event(ind_f1_hz=47.3, ind_d_f1_pct=-1.42, hold_reason="")
        body = make_grade_message(event)

        response = self.send(body)

        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["created_count"], 1)
        self.assertEqual(response.data["duplicate_count"], 0)
        self.assertFalse(response.data["duplicate"])
        self.assertEqual(response.data["alert_count"], 1)

        row = ImpactEvent.objects.get()
        self.assertEqual(str(row.impact_event_id), event["impact_event_id"])
        self.assertEqual(row.bridge, self.bridge)
        self.assertEqual(row.source_bridge, "TRUSS")
        self.assertFalse(row.demo)
        self.assertEqual(row.risk_level, "WARNING")
        self.assertEqual(row.risk_score, 62.4)
        self.assertEqual(row.display_mode, "GRADE")
        self.assertEqual(row.indicators, {"ind_f1_hz": 47.3, "ind_d_f1_pct": -1.42})
        self.assertEqual(row.impact_at.isoformat(), "2026-12-15T05:12:30.123000+00:00")
        self.assertEqual(row.raw_payload, body)

        state = BridgeAIState.objects.get(bridge=self.bridge)
        self.assertEqual(state.latest_event, row)
        self.assertEqual(state.display_mode, "GRADE")
        self.assertEqual(state.models_state, body["bridges"][0]["models"])

    def test_final_contract_example_is_accepted(self):
        # 계약 v2 확정본 4-1 예시 형식 (schema_version 확정값, hold_text, ind_* 6개)
        body = make_grade_message(
            make_grade_event(
                risk_level="CAUTION", risk_score=36.9, risk_level_ko="주의",
                hold_text="", hold_reason="",
                ind_f1_hz=47.3, ind_f2_hz=118.6, ind_d_f1_pct=-1.42,
                ind_d_f2_pct=-0.95, ind_decay_s=12.4, ind_peak_ratio1=25.1,
            ),
            display_mode="HOLD",
        )
        body["schema_version"] = "ai2-hw-grade-v2"

        response = self.send(body)

        self.assertEqual(response.status_code, 201, response.data)
        row = ImpactEvent.objects.get()
        self.assertEqual(row.schema_version, "ai2-hw-grade-v2")
        self.assertEqual(len(row.indicators), 6)
        self.assertEqual(response.data["alert_count"], 0)

    def test_same_event_again_is_duplicate(self):
        body = make_grade_message()

        self.assertEqual(self.send(body).status_code, 201)
        response = self.send(body)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["created_count"], 0)
        self.assertEqual(response.data["duplicate_count"], 1)
        self.assertTrue(response.data["duplicate"])
        self.assertEqual(ImpactEvent.objects.count(), 1)
        self.assertEqual(Alert.objects.count(), 1)

    def test_same_key_different_content_is_conflict(self):
        event = make_grade_event()
        self.send(make_grade_message(event))

        changed = dict(event, risk_level="DANGER", risk_score=90.0)
        new_event = make_grade_event()
        response = self.send(make_grade_message(new_event, changed))

        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data["code"], "EVENT_CONFLICT")
        self.assertEqual(
            response.data["errors"]["impact_event_ids"],
            [event["impact_event_id"]],
        )
        # 충돌이 있으면 같은 요청의 새 이벤트도 저장하지 않는다.
        self.assertEqual(ImpactEvent.objects.count(), 1)
        self.assertEqual(ImpactEvent.objects.get().risk_level, "WARNING")

    def test_held_keeps_null_score(self):
        event = make_grade_event(
            risk_level="HELD", risk_score=None,
            risk_level_ko="판정 보류", hold_code="SHORT_DECAY",
            hold_text="자유 진동이 짧아 판정 보류",
        )

        response = self.send(make_grade_message(event, display_mode="HOLD"))

        self.assertEqual(response.status_code, 201, response.data)
        row = ImpactEvent.objects.get()
        self.assertEqual(row.risk_level, "HELD")
        self.assertIsNone(row.risk_score)
        self.assertEqual(row.hold_code, "SHORT_DECAY")
        self.assertEqual(row.hold_text, "자유 진동이 짧아 판정 보류")
        self.assertEqual(response.data["alert_count"], 0)

        detail = self.client.get(f"{IMPACT_EVENTS_URL}{event['impact_event_id']}/").data
        self.assertEqual(detail["hold_text"], "자유 진동이 짧아 판정 보류")
        self.assertIsNone(detail["risk_score"])

    def test_score_rules(self):
        cases = [
            dict(risk_level="HELD", risk_score=0),
            dict(risk_level="WARNING", risk_score=None),
            dict(risk_level="WARNING", risk_score=120),
            dict(risk_level="WARNING", risk_score=True),
            dict(risk_level="WARNING", risk_score="62.4"),
            dict(risk_level="UNKNOWN", risk_score=10),
        ]

        for case in cases:
            response = self.send(make_grade_message(make_grade_event(**case)))
            self.assertEqual(response.status_code, 400, case)

        self.assertEqual(ImpactEvent.objects.count(), 0)

    def test_alert_policy(self):
        cases = [
            # (demo, display_mode, risk_level, score, 알림 생성 여부)
            (False, "GRADE", "WARNING", 60, True),
            (False, "GRADE", "DANGER", 90, True),
            (False, "GRADE", "CAUTION", 40, False),
            (False, "GRADE", "NORMAL", 10, False),
            (False, "HOLD", "DANGER", 90, False),  # 검증 전 (안 A)
            (True, "DEMO", "DANGER", 90, False),   # 합성 시연
        ]

        for demo, mode, level, score, expected in cases:
            event = make_grade_event(risk_level=level, risk_score=score)
            response = self.send(make_grade_message(event, demo=demo, display_mode=mode))

            self.assertEqual(response.status_code, 201, response.data)
            row = ImpactEvent.objects.get(impact_event_id=event["impact_event_id"])
            self.assertEqual(hasattr(row, "alert"), expected, (demo, mode, level))

            if expected:
                self.assertEqual(row.alert.risk_level, level)
                self.assertEqual(row.alert.bridge, self.bridge)

    def test_display_mode_falls_back_to_bridge_state_then_hold(self):
        first = make_grade_event()
        self.send(make_grade_message(first, display_mode=None))
        self.assertEqual(ImpactEvent.objects.get().display_mode, "HOLD")

        self.send(make_grade_message(make_grade_event(), display_mode="GRADE"))
        third = make_grade_event()
        self.send(make_grade_message(third, display_mode=None))

        self.assertEqual(
            ImpactEvent.objects.get(impact_event_id=third["impact_event_id"]).display_mode,
            "GRADE",
        )

    def test_latest_event_follows_impact_at_not_arrival(self):
        later = make_grade_event(impact_at="2026-12-15T05:20:00.000Z")
        earlier = make_grade_event(impact_at="2026-12-15T05:10:00.000Z")

        self.send(make_grade_message(later))
        self.send(make_grade_message(earlier))

        state = BridgeAIState.objects.get(bridge=self.bridge)
        self.assertEqual(str(state.latest_event.impact_event_id), later["impact_event_id"])

        events = self.client.get(IMPACT_EVENTS_URL).data
        self.assertEqual(
            [item["impact_event_id"] for item in events],
            [later["impact_event_id"], earlier["impact_event_id"]],
        )

    def test_validation_errors_save_nothing(self):
        bad_uuid = make_grade_event(impact_event_id="not-uuid")
        naive = make_grade_event(impact_at="2026-12-15T05:12:30")
        repeated = make_grade_event()

        cases = [
            (make_grade_message(bad_uuid), "events[0].impact_event_id"),
            (make_grade_message(naive), "events[0].impact_at"),
            (make_grade_message(repeated, dict(repeated)), "events[1].impact_event_id"),
            (dict(make_grade_message(), schema_version="ai2-risk-evidence-v1"), "schema_version"),
            (dict(make_grade_message(), message_type="OTHER"), "message_type"),
            (dict(make_grade_message(), demo="false"), "demo"),
            (dict(make_grade_message(), events=[]), "events"),
            (make_grade_message(make_grade_event(ind_f1_hz="47")), "events[0].ind_f1_hz"),
        ]

        for body, key in cases:
            response = self.send(body)
            self.assertEqual(response.status_code, 400, key)
            self.assertIn(key, response.data["errors"], key)

        self.assertEqual(ImpactEvent.objects.count(), 0)


class AI2BridgeResolutionTests(AI2IngestTestBase):

    @override_settings(AI2_BRIDGE_ID_MAP={})
    def test_real_event_without_bridge_id_needs_map(self):
        event = make_grade_event()
        del event["bridge_id"]

        response = self.send(make_grade_message(event, bridge_id=None))

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data["code"], "UNKNOWN_BRIDGE")
        self.assertIn("events[0].bridge_id", response.data["errors"])

        with override_settings(AI2_BRIDGE_ID_MAP={"TRUSS": "BRIDGE_DEV"}):
            response = self.send(make_grade_message(event, bridge_id=None))

        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(ImpactEvent.objects.get().bridge, self.bridge)

    def test_unknown_bridge_id(self):
        event = make_grade_event(bridge_id="NO_SUCH")
        response = self.send(make_grade_message(event))

        self.assertEqual(response.status_code, 400)
        self.assertIn("events[0].bridge_id", response.data["errors"])

    def test_demo_goes_to_demo_bridge_and_is_hidden_by_default(self):
        event = make_grade_event(risk_level="DANGER", risk_score=98.0)
        # 시연은 bridge_id가 있어도 시연 전용 교량으로 간다.
        response = self.send(make_grade_message(event, demo=True, display_mode="DEMO"))

        self.assertEqual(response.status_code, 201, response.data)
        row = ImpactEvent.objects.get()
        self.assertTrue(row.demo)
        self.assertEqual(row.bridge.bridge_id, "DEMO_TRUSS")
        self.assertEqual(row.bridge.bridge_type, "STEEL_TRUSS")
        self.assertEqual(Alert.objects.count(), 0)

        self.assertEqual(self.client.get(IMPACT_EVENTS_URL).data, [])
        self.assertEqual(len(self.client.get(IMPACT_EVENTS_URL, {"demo": "true"}).data), 1)
        self.assertEqual(len(self.client.get(IMPACT_EVENTS_URL, {"demo": "all"}).data), 1)
        self.assertEqual(self.client.get(IMPACT_EVENTS_URL, {"demo": "x"}).status_code, 400)

        self.assertEqual(self.client.get(BRIDGE_AI_STATUS_URL).data, [])
        demo_states = self.client.get(BRIDGE_AI_STATUS_URL, {"demo": "true"}).data
        self.assertEqual(demo_states[0]["bridge_id"], "DEMO_TRUSS")

    def test_demo_unknown_bridge_name(self):
        event = make_grade_event(bridge="ARCH")
        response = self.send(make_grade_message(event, demo=True))
        self.assertEqual(response.status_code, 400)


class AI2StatusTests(AI2IngestTestBase):

    def test_status_updates_bridge_state_only(self):
        response = self.send(make_status_message())

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["updated_count"], 1)
        self.assertEqual(ImpactEvent.objects.count(), 0)

        state = BridgeAIState.objects.get(bridge=self.bridge)
        self.assertEqual(state.ai1_state, "OK")
        self.assertEqual(state.ai_status_at.isoformat(), "2026-12-15T05:12:40+00:00")

    def test_older_status_does_not_overwrite(self):
        self.send(make_status_message("2026-12-15T05:12:40.000Z", "OK"))
        response = self.send(make_status_message("2026-12-15T05:12:30.000Z", "ERROR"))

        self.assertEqual(response.data["updated_count"], 0)
        self.assertEqual(BridgeAIState.objects.get().ai1_state, "OK")

    def test_status_validation(self):
        body = make_status_message()
        body["events"] = [make_grade_event()]
        self.assertEqual(self.send(body).status_code, 400)

        body = make_status_message()
        del body["bridges"][0]["ai_status_at"]
        response = self.send(body)
        self.assertEqual(response.status_code, 400)
        self.assertIn("bridges[0].ai_status_at", response.data["errors"])

    def test_bridge_ai_status_stale(self):
        now = timezone.now()
        self.send(make_status_message((now - timedelta(seconds=30)).isoformat()))

        data = self.client.get(BRIDGE_AI_STATUS_URL).data[0]
        self.assertEqual(data["bridge_id"], "BRIDGE_DEV")
        self.assertFalse(data["is_ai_stale"])
        self.assertIsNone(data["latest_event"])

        data = self.client.get(BRIDGE_AI_STATUS_URL, {"stale_after": 10}).data[0]
        self.assertTrue(data["is_ai_stale"])

    def test_bridge_ai_status_latest_event(self):
        event = make_grade_event()
        self.send(make_grade_message(event))

        data = self.client.get(BRIDGE_AI_STATUS_URL, {"bridge_id": "BRIDGE_DEV"}).data[0]

        self.assertEqual(data["latest_event"]["impact_event_id"], event["impact_event_id"])
        self.assertEqual(data["display_mode"], "GRADE")
        # 상태 메시지를 받은 적이 없으면 AI 연결 끊김으로 본다.
        self.assertTrue(data["is_ai_stale"])


# =========================================================
# 충격 이벤트 조회와 충격 전후 1초 기록
# =========================================================
class ImpactEventQueryTests(AI2IngestTestBase):

    def setUp(self):
        super().setUp()
        self.impact_at = timezone.now() - timedelta(minutes=3)
        self.event = make_grade_event(impact_at=self.impact_at.isoformat())
        self.send(make_grade_message(self.event))
        self.uuid = self.event["impact_event_id"]

    def add_row(self, received_at, measured_at=None):
        payload = make_payload(uptime_ms=DeviceMeasurement.objects.count() + 1)
        payload["received_at"] = received_at.isoformat()
        if measured_at is not None:
            payload["measured_at"] = measured_at.isoformat()
        response = self.post(payload)
        self.assertEqual(response.status_code, 201, response.data)
        return response.data["measurement_id"]

    def detail(self):
        return self.client.get(f"{IMPACT_EVENTS_URL}{self.uuid}/").data

    def test_detail_by_impact_event_id(self):
        data = self.detail()

        self.assertEqual(data["impact_event_id"], self.uuid)
        self.assertEqual(data["bridge_id"], "BRIDGE_DEV")
        self.assertEqual(data["alert"]["status"], "UNCONFIRMED")
        self.assertIn("raw_payload", data)
        self.assertEqual(data["context"]["collection_status"], "COLLECTING")
        self.assertEqual(data["context"]["received_rows"], 0)

        self.assertEqual(self.client.get(f"{IMPACT_EVENTS_URL}not-uuid/").status_code, 404)
        self.assertEqual(self.client.get(f"{IMPACT_EVENTS_URL}{uuid.uuid4()}/").status_code, 404)

    def test_window_rows_include_late_arrivals_and_prefer_measured_at(self):
        inside = self.add_row(self.impact_at - timedelta(minutes=4))
        outside = self.add_row(self.impact_at - timedelta(minutes=6))
        # received_at은 구간 밖이지만 measured_at이 구간 안
        by_measured = self.add_row(
            self.impact_at + timedelta(minutes=5, seconds=30),
            measured_at=self.impact_at + timedelta(minutes=4),
        )

        url = f"{IMPACT_EVENTS_URL}{self.uuid}/measurements/"
        ids = [row["id"] for row in self.client.get(url).data]
        self.assertEqual(ids, [inside, by_measured])
        self.assertNotIn(outside, ids)

        # 늦게 도착한 기록도 다음 조회에 포함된다.
        late = self.add_row(self.impact_at + timedelta(seconds=1))
        ids = [row["id"] for row in self.client.get(url).data]
        self.assertEqual(ids, [inside, late, by_measured])

        self.assertEqual(self.detail()["context"]["received_rows"], 3)

    def test_collection_complete_after_window_end(self):
        self.add_row(self.impact_at)
        self.assertEqual(self.detail()["context"]["collection_status"], "COLLECTING")

        # 구간 끝(impact_at + 5분) 이후 기록 도착
        self.add_row(self.impact_at + timedelta(minutes=5, seconds=1))
        self.assertEqual(self.detail()["context"]["collection_status"], "COMPLETE")

    def test_collection_incomplete_after_grace(self):
        old = make_grade_event(impact_at=(timezone.now() - timedelta(minutes=20)).isoformat())
        self.send(make_grade_message(old))

        data = self.client.get(f"{IMPACT_EVENTS_URL}{old['impact_event_id']}/").data
        self.assertEqual(data["context"]["collection_status"], "INCOMPLETE")

    def test_list_filters_and_after_id(self):
        second = make_grade_event(risk_level="CAUTION", risk_score=40)
        self.send(make_grade_message(second))
        first_id = ImpactEvent.objects.get(impact_event_id=self.uuid).id

        data = self.client.get(IMPACT_EVENTS_URL, {"after_id": first_id}).data
        self.assertEqual([item["impact_event_id"] for item in data], [second["impact_event_id"]])

        data = self.client.get(IMPACT_EVENTS_URL, {"risk_level": "CAUTION"}).data
        self.assertEqual(len(data), 1)
        self.assertIsNone(data[0]["alert"])

    def test_alert_list_includes_impact_event(self):
        data = self.client.get(ALERTS_URL).data[0]

        self.assertEqual(data["impact_event_id"], self.uuid)
        self.assertEqual(data["risk_score"], 62.4)
        self.assertEqual(data["display_mode"], "GRADE")
        self.assertIsNotNone(data["impact_at"])

    def test_read_only(self):
        login(self.client)
        url = f"{IMPACT_EVENTS_URL}{self.uuid}/"
        self.assertEqual(self.client.post(IMPACT_EVENTS_URL, {}).status_code, 405)
        self.assertEqual(self.client.delete(url).status_code, 405)


# =========================================================
# 서비스 토큰 발급 명령
# =========================================================
class IssueServiceTokenCommandTests(TestCase):

    def run_command(self, *args):
        out = io.StringIO()
        call_command("issue_service_token", *args, stdout=out)
        return out.getvalue()

    def token_from(self, output):
        lines = output.splitlines()
        index = next(i for i, line in enumerate(lines) if line.startswith("서비스 토큰"))
        return next(line for line in lines[index + 1:] if line.strip())

    def test_issue_reissue_and_deactivate(self):
        first = self.token_from(self.run_command("--name", "ai2"))
        service = ServiceToken.objects.get(name="AI2")
        self.assertEqual(service.token_hash, hash_device_token(first))

        second = self.token_from(self.run_command("--name", "AI2"))
        service.refresh_from_db()
        self.assertNotEqual(first, second)
        self.assertEqual(service.token_hash, hash_device_token(second))

        self.run_command("--name", "AI2", "--deactivate")
        service.refresh_from_db()
        self.assertFalse(service.is_active)
        self.assertNotIn(second, ServiceToken.objects.values_list("token_hash", flat=True))


# =========================================================
# FE 연동 확인용 시험 이벤트 명령
# =========================================================
class CreateTestImpactEventCommandTests(TestCase):

    def setUp(self):
        self.bridge = Bridge.objects.create(bridge_id="TRUSS_01", bridge_type="STEEL_TRUSS")

    def run_command(self, *args):
        out = io.StringIO()
        call_command("create_test_impact_event", "--bridge-id", "TRUSS_01", *args, stdout=out)
        return out.getvalue()

    def test_warning_creates_alert_and_latest_event(self):
        self.run_command()
        event = ImpactEvent.objects.get()
        self.assertEqual(event.risk_level, "WARNING")
        self.assertEqual(event.source_bridge, "TRUSS")
        self.assertEqual(event.display_mode, "GRADE")
        self.assertEqual(Alert.objects.get().impact_event, event)
        self.assertEqual(BridgeAIState.objects.get(bridge=self.bridge).latest_event, event)

    def test_hold_display_creates_no_alert(self):
        self.run_command("--level", "DANGER", "--display", "HOLD")
        self.assertEqual(ImpactEvent.objects.get().display_mode, "HOLD")
        self.assertFalse(Alert.objects.exists())

    def test_cleanup_removes_only_test_events(self):
        self.run_command("--minutes-ago", "5")
        self.run_command("--level", "DANGER")
        alert = Alert.objects.filter(risk_level="DANGER").get()
        AlertStatusHistory.objects.create(alert=alert, from_status="UNCONFIRMED", to_status="INSPECTING")

        out = io.StringIO()
        call_command("create_test_impact_event", "--cleanup", stdout=out)

        self.assertFalse(ImpactEvent.objects.exists())
        self.assertFalse(Alert.objects.exists())
        self.assertIsNone(BridgeAIState.objects.get(bridge=self.bridge).latest_event)

    def test_unknown_bridge(self):
        with self.assertRaises(CommandError):
            call_command("create_test_impact_event", "--bridge-id", "NOPE", stdout=io.StringIO())


# =========================================================
# 1초 기록 보관 정리 명령
# =========================================================
class PruneMeasurementsTests(DeviceIngestTestBase):

    def save(self, uptime_ms, received_at, measured_at=None):
        payload = make_payload(uptime_ms=uptime_ms)
        payload["received_at"] = received_at.isoformat()
        if measured_at is not None:
            payload["measured_at"] = measured_at.isoformat()
        response = self.post(payload)
        self.assertEqual(response.status_code, 201, response.data)

    def run_prune(self, *args):
        out = io.StringIO()
        call_command("prune_measurements", *args, stdout=out)
        return out.getvalue()

    def test_prune_keeps_recent_and_impact_window(self):
        now = timezone.now()
        old = now - timedelta(hours=30)
        impact_at = old + timedelta(minutes=10)

        self.save(1000, old)                                   # 삭제
        self.save(2030, impact_at - timedelta(minutes=3))      # 충격 전후 5분: 보존
        self.save(3060, impact_at + timedelta(minutes=4))      # 보존
        self.save(4090, now - timedelta(hours=1))              # 보관 기간 안: 보존
        self.save(5120, old, measured_at=now - timedelta(hours=2))  # measured_at 기준 보존

        ImpactEvent.objects.create(
            impact_event_id=uuid.uuid4(), bridge=self.bridge, source_bridge="TRUSS",
            ai1_model="b2", ai1_model_version="v2", impact_at=impact_at,
            risk_level="HELD", display_mode="HOLD", schema_version="ai2-hw-grade-v2",
            raw_payload={}, payload_hash="x",
        )
        ImpactEvent.objects.create(
            impact_event_id=uuid.uuid4(), bridge=self.bridge, source_bridge="TRUSS", demo=True,
            ai1_model="b2", ai1_model_version="v2", impact_at=old,
            risk_level="HELD", display_mode="DEMO", schema_version="ai2-hw-grade-v2",
            raw_payload={}, payload_hash="y",
        )

        output = self.run_prune("--dry-run")
        self.assertIn("삭제 대상 1행", output)
        self.assertEqual(DeviceMeasurement.objects.count(), 5)

        self.run_prune()
        self.assertEqual(DeviceMeasurement.objects.count(), 4)
        self.assertFalse(DeviceMeasurement.objects.filter(uptime_ms=1000).exists())


class CreateTestImpactEventCleanupDisplayTests(TestCase):

    def test_cleanup_clears_test_display_mode(self):
        bridge = Bridge.objects.create(bridge_id="TRUSS_01", bridge_type="STEEL_TRUSS")
        call_command("create_test_impact_event", "--bridge-id", "TRUSS_01", stdout=io.StringIO())
        state = BridgeAIState.objects.get(bridge=bridge)
        self.assertEqual(state.display_mode, "GRADE")

        call_command("create_test_impact_event", "--cleanup", stdout=io.StringIO())
        state.refresh_from_db()
        self.assertEqual(state.display_mode, "")
        self.assertEqual(state.display_text, "")


# =========================================================
# 전문 모델 관리: 모델 목록·적합성 평가·교량 적용 모델
# =========================================================
EXPERT_MODELS_URL = "/api/v1/expert-models/"
EVALUATIONS_URL = "/api/v1/model-evaluations/"


class ExpertModelApiTests(TestCase):

    def setUp(self):
        self.client = APIClient()
        self.bridge = Bridge.objects.create(
            bridge_id="BRIDGE_DEV", bridge_type="STEEL_TRUSS"
        )
        self.other_bridge = Bridge.objects.create(
            bridge_id="BOX_01", bridge_type="STEEL_BOX"
        )

    def seed(self):
        call_command("seed_expert_models", stdout=io.StringIO())

    def test_empty_lists(self):
        self.assertEqual(self.client.get(EXPERT_MODELS_URL).data, [])
        response = self.client.get(EVALUATIONS_URL, {"bridge_id": "BRIDGE_DEV"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, [])

        response = self.client.get(f"/api/v1/bridges/{self.bridge.pk}/")
        self.assertIsNone(response.data["applied_model_id"])

    def test_seed_and_model_list(self):
        self.seed()
        response = self.client.get(EXPERT_MODELS_URL)
        self.assertEqual(response.status_code, 200)

        by_id = {row["model_id"]: row for row in response.data}
        self.assertEqual(
            set(by_id), {"B2", "SHOCK", "A1", "B1", "C1", "D1"}
        )
        self.assertEqual(by_id["B2"]["version"], "1.0")
        self.assertEqual(by_id["B2"]["role"], "PRIMARY")
        self.assertEqual(by_id["B2"]["status"], "VALIDATING")
        self.assertEqual(by_id["B2"]["applied_bridges"], ["BRIDGE_DEV"])
        self.assertEqual(by_id["SHOCK"]["role"], "AUXILIARY")
        self.assertEqual(by_id["SHOCK"]["applied_bridges"], ["BRIDGE_DEV"])
        self.assertEqual(by_id["D1"]["status"], "EXCLUDED")
        self.assertEqual(by_id["D1"]["applied_bridges"], [])
        self.assertIn("20/20", by_id["B2"]["validation_summary"])

        detail = self.client.get(f"{EXPERT_MODELS_URL}B2/")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.data["model_id"], "B2")

        filtered = self.client.get(EXPERT_MODELS_URL, {"status": "EXCLUDED"})
        self.assertEqual({row["model_id"] for row in filtered.data}, {"A1", "B1", "D1"})

    def test_seed_is_idempotent_and_keeps_edits(self):
        self.seed()
        ExpertModel.objects.filter(model_id="B2").update(validation_summary="AI① 검증")
        self.seed()

        self.assertEqual(ExpertModel.objects.count(), 6)
        self.assertEqual(BridgeModelAssignment.objects.count(), 2)
        self.assertEqual(ModelEvaluation.objects.count(), 1)
        self.assertEqual(
            ExpertModel.objects.get(model_id="B2").validation_summary, "AI① 검증"
        )

    def test_applied_model_id_on_bridge(self):
        self.seed()
        response = self.client.get(f"/api/v1/bridges/{self.bridge.pk}/")
        # 보조 모델(SHOCK)이 아니라 주 모델이 나온다.
        self.assertEqual(response.data["applied_model_id"], "B2")

        listing = {row["bridge_id"]: row for row in self.client.get("/api/v1/bridges/").data}
        self.assertIsNone(listing["BOX_01"]["applied_model_id"])

        # 모델 교체: 이전 적용은 종료로 남고 새 모델이 적용 모델이 된다.
        BridgeModelAssignment.objects.filter(
            bridge=self.bridge, model__model_id="B2"
        ).update(ended_at=timezone.now())
        BridgeModelAssignment.objects.create(
            bridge=self.bridge, model=ExpertModel.objects.get(model_id="C1")
        )
        response = self.client.get(f"/api/v1/bridges/{self.bridge.pk}/")
        self.assertEqual(response.data["applied_model_id"], "C1")
        self.assertEqual(BridgeModelAssignment.objects.filter(bridge=self.bridge).count(), 3)

    def test_evaluation_list_and_latest_first(self):
        self.seed()
        response = self.client.get(EVALUATIONS_URL, {"bridge_id": "BRIDGE_DEV"})
        self.assertEqual(len(response.data), 1)
        row = response.data[0]
        self.assertEqual(row["bridge_id"], "BRIDGE_DEV")
        self.assertEqual(row["decision"], "APPLY")
        self.assertEqual(row["recommended_model_id"], "B2")
        self.assertEqual(row["source"], "BE_REGISTERED")
        self.assertTrue(row["evaluated_at"].startswith("2026-12-10T01:53:45"))
        self.assertEqual(row["validation_status"], "NOT_VALIDATED")

        ModelEvaluation.objects.create(
            bridge=self.bridge,
            decision="HOLD",
            reason="정상 거동 데이터 부족",
            validation_status="NOT_VALIDATED",
            evaluated_at=timezone.now() + timedelta(minutes=1),
        )
        response = self.client.get(EVALUATIONS_URL, {"bridge_id": "BRIDGE_DEV"})
        self.assertEqual([r["decision"] for r in response.data], ["HOLD", "APPLY"])
        self.assertIsNone(response.data[0]["recommended_model_id"])
        self.assertEqual(response.data[0]["source"], "AI")

        other = self.client.get(EVALUATIONS_URL, {"bridge_id": "BOX_01"})
        self.assertEqual(other.data, [])

    def test_validation_status_falls_back_to_ai_state(self):
        self.seed()
        ModelEvaluation.objects.update(validation_status="")
        BridgeAIState.objects.create(
            bridge=self.bridge,
            models_state=[{"model_family": "B2", "hw_state_code": "HW_SUITABLE"}],
        )
        response = self.client.get(EVALUATIONS_URL, {"bridge_id": "BRIDGE_DEV"})
        self.assertEqual(response.data[0]["validation_status"], "HW_SUITABLE")

    def test_read_only(self):
        self.seed()
        login(self.client)
        response = self.client.post(EXPERT_MODELS_URL, {"model_id": "X"}, format="json")
        self.assertEqual(response.status_code, 405)
        response = self.client.post(EVALUATIONS_URL, {}, format="json")
        self.assertEqual(response.status_code, 405)
