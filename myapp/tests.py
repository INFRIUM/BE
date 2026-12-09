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
