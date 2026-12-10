# models.py

import uuid

from django.conf import settings
from django.core.validators import MinValueValidator, MaxValueValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone


# =========================================================
# Choices
# =========================================================

class BridgeType(models.TextChoices):
    STEEL_BOX_GIRDER = "STEEL_BOX", "Steel Box Girder"
    STEEL_TRUSS = "STEEL_TRUSS", "Steel Truss"


class RiskLevel(models.TextChoices):
    NORMAL = "NORMAL", "정상"
    CAUTION = "CAUTION", "주의"
    WARNING = "WARNING", "경고"
    DANGER = "DANGER", "위험"


class AnomalyLabel(models.TextChoices):
    NORMAL = "NORMAL", "정상"
    ANOMALY = "ANOMALY", "이상"
    PENDING = "PENDING", "분석대기"


class DataStatus(models.TextChoices):
    VALID = "VALID", "유효"
    INVALID = "INVALID", "불량"
    DELAYED = "DELAYED", "지연"
    UNKNOWN = "UNKNOWN", "미확인"


class ExperimentStage(models.TextChoices):
    NORMAL = "NORMAL", "정상"
    ABNORMAL = "ABNORMAL", "이상"


class AlertStatus(models.TextChoices):
    UNCONFIRMED = "UNCONFIRMED", "미확인"
    CONFIRMED = "CONFIRMED", "확인"
    INSPECTING = "INSPECTING", "점검 중"
    RESOLVED = "RESOLVED", "조치 완료"


class LogLevel(models.TextChoices):
    INFO = "INFO", "INFO"
    WARNING = "WARNING", "WARNING"
    ERROR = "ERROR", "ERROR"


class ConditionCode(models.TextChoices):
    NORMAL = "NORMAL", "정상"
    D1 = "D1", "연결부 풀림"
    D2 = "D2", "지지조건 변경"
    D3 = "D3", "부재 강성 변경"


class LoadSource(models.TextChoices):
    LOAD_CELL = "LOAD_CELL", "Load Cell"
    KNOWN_MASS = "KNOWN_MASS", "Known Mass"


class LoadPosition(models.TextChoices):
    LEFT = "LEFT", "Left"
    CENTER = "CENTER", "Center"
    RIGHT = "RIGHT", "Right"


# =========================================================
# 1. 교량
# D01 Bridge_ID
# D02 Bridge_Type
# =========================================================

class Bridge(models.Model):
    bridge_id = models.CharField(
        max_length=50,
        unique=True,
        db_index=True,
    )

    bridge_type = models.CharField(
        max_length=30,
        choices=BridgeType.choices,
    )

    name = models.CharField(
        max_length=100,
        blank=True,
    )

    description = models.TextField(
        blank=True,
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    updated_at = models.DateTimeField(
        auto_now=True,
    )

    class Meta:
        db_table = "bridges"
        ordering = ["bridge_id"]

    def __str__(self):
        return f"{self.bridge_id} ({self.get_bridge_type_display()})"


# =========================================================
# 2. 구조 부재
#
# F08-02-04 Sensor-Component 매핑
# F08-06-04 위험 의심 부재 매핑
#
# 예)
# D03 = 중앙 대각재
# BOTTOM_CHORD_01 = 하현재
# =========================================================

class Component(models.Model):
    bridge = models.ForeignKey(
        Bridge,
        on_delete=models.CASCADE,
        related_name="components",
    )

    component_id = models.CharField(
        max_length=50,
    )

    name = models.CharField(
        max_length=100,
        blank=True,
    )

    description = models.TextField(
        blank=True,
    )

    class Meta:
        db_table = "components"

        constraints = [
            models.UniqueConstraint(
                fields=["bridge", "component_id"],
                name="unique_component_per_bridge",
            )
        ]

        indexes = [
            models.Index(fields=["bridge", "component_id"]),
        ]

        ordering = ["bridge", "component_id"]

    def __str__(self):
        return f"{self.bridge.bridge_id} - {self.component_id}"


# =========================================================
# 3. 센서
#
# D03 Sensor_ID
# D04 Sensor_Type
# D05 Location
# D16 model_x / y / z
# D17 zone_id
#
# F08-02-04 Sensor-Component 매핑
# =========================================================

class Sensor(models.Model):
    bridge = models.ForeignKey(
        Bridge,
        on_delete=models.CASCADE,
        related_name="sensors",
    )

    component = models.ForeignKey(
        Component,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="sensors",
    )

    sensor_id = models.CharField(
        max_length=50,
    )

    sensor_type = models.CharField(
        max_length=50,
    )

    # 사람이 읽는 실제 설치 위치
    location = models.CharField(
        max_length=255,
    )

    # 설치 구간 식별자
    zone_id = models.CharField(
        max_length=50,
        blank=True,
    )

    # Digital Twin 모델 내부 좌표
    model_x = models.FloatField(
        null=True,
        blank=True,
    )

    model_y = models.FloatField(
        null=True,
        blank=True,
    )

    model_z = models.FloatField(
        null=True,
        blank=True,
    )

    # 센서 기본 단위
    default_unit = models.CharField(
        max_length=30,
        blank=True,
    )

    is_active = models.BooleanField(
        default=True,
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    updated_at = models.DateTimeField(
        auto_now=True,
    )

    class Meta:
        db_table = "sensors"

        constraints = [
            models.UniqueConstraint(
                fields=["bridge", "sensor_id"],
                name="unique_sensor_per_bridge",
            )
        ]

        indexes = [
            models.Index(fields=["bridge", "sensor_id"]),
            models.Index(fields=["bridge", "component"]),
            models.Index(fields=["sensor_type"]),
        ]

        ordering = ["bridge", "sensor_id"]

    def __str__(self):
        return f"{self.bridge.bridge_id} - {self.sensor_id}"


# =========================================================
# 4. 실험
#
# D22 experiment_id / stage
# =========================================================

class Experiment(models.Model):
    experiment_id = models.CharField(
        max_length=100,
        unique=True,
    )

    bridge = models.ForeignKey(
        Bridge,
        on_delete=models.CASCADE,
        related_name="experiments",
    )

    stage = models.CharField(
        max_length=20,
        choices=ExperimentStage.choices,
    )

    # D01 / D02 / D03 / D04 등의 상세 이상상태를
    # 별도로 저장할 수 있도록 둠.
    damage_state = models.CharField(
        max_length=50,
        blank=True,
    )

    condition_code = models.CharField(
        max_length=20,
        choices=ConditionCode.choices,
        default=ConditionCode.NORMAL,
    )

    load_n = models.FloatField(
        null=True,
        blank=True,
    )

    load_position = models.CharField(
        max_length=20,
        choices=LoadPosition.choices,
        blank=True,
    )

    load_source = models.CharField(
        max_length=20,
        choices=LoadSource.choices,
        blank=True,
    )

    repeat_no = models.PositiveIntegerField(
        null=True,
        blank=True,
    )

    impact_condition = models.CharField(
        max_length=100,
        blank=True,
    )

    started_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    ended_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    description = models.TextField(
        blank=True,
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    class Meta:
        db_table = "experiments"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.experiment_id} - {self.stage}"


# =========================================================
# 5. 원시 계측 데이터
#
# D06 Timestamp
# D07 Sensor_Value
# D11 event_id
# D12 sequence
# D18 unit
# D20 quality / status
# D21 received_at
# D22 experiment_id
#
# F08-03 / F08-04
# =========================================================

class Measurement(models.Model):
    # 재전송 중복 제거용
    event_id = models.CharField(
        max_length=100,
        unique=True,
        db_index=True,
    )

    bridge = models.ForeignKey(
        Bridge,
        on_delete=models.CASCADE,
        related_name="measurements",
    )

    sensor = models.ForeignKey(
        Sensor,
        on_delete=models.CASCADE,
        related_name="measurements",
    )

    experiment = models.ForeignKey(
        Experiment,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="measurements",
    )

    # 원 측정시각
    measured_at = models.DateTimeField(
        db_index=True,
    )

    # 동일 센서·시각 내 순서가 필요할 경우
    sequence = models.PositiveIntegerField(
        null=True,
        blank=True,
    )

    # =========================================================
    # 단일값 센서용
    # TEMP, LOAD 등
    # =========================================================
    value = models.FloatField(
        null=True,
        blank=True,
    )

    # =========================================================
    # 3축 가속도 센서용
    # ADXL355
    # 단위: g
    # =========================================================
    ax_g = models.FloatField(
        null=True,
        blank=True,
    )

    ay_g = models.FloatField(
        null=True,
        blank=True,
    )

    az_g = models.FloatField(
        null=True,
        blank=True,
    )

    unit = models.CharField(
        max_length=30,
    )

    quality_status = models.CharField(
        max_length=20,
        choices=DataStatus.choices,
        default=DataStatus.VALID,
    )

    # Backend가 실제로 받은 시각
    received_at = models.DateTimeField(
        auto_now_add=True,
    )

    class Meta:
        db_table = "measurements"

        indexes = [
            models.Index(
                fields=["bridge", "measured_at"]
            ),
            models.Index(
                fields=["sensor", "measured_at"]
            ),
            models.Index(
                fields=["experiment", "measured_at"]
            ),
        ]

        ordering = ["measured_at", "sequence"]

    def __str__(self):
        return (
            f"{self.sensor.sensor_id} / "
            f"{self.measured_at} / "
            f"{self.value}{self.unit}"
        )


# =========================================================
# 5-1. HW 장치 (ESP32)
#
# INFREUM HW-BE 통신 연동 명세 v0.1 8절 Device
#
# device_id는 ESP32 Wi-Fi MAC 주소다. 식별자일 뿐 인증 수단이
# 아니므로, Pi4 → BE 수신은 장치별 Bearer 토큰으로 인증한다.
# 토큰 원문은 저장하지 않고 SHA-256 해시만 저장한다.
# =========================================================

class Device(models.Model):
    id = models.BigAutoField(
        primary_key=True,
    )

    device_id = models.CharField(
        max_length=64,
        unique=True,
        db_index=True,
    )

    bridge = models.ForeignKey(
        Bridge,
        on_delete=models.PROTECT,
        related_name="devices",
    )

    name = models.CharField(
        max_length=100,
        blank=True,
    )

    # 사람이 읽는 설치 위치
    location = models.CharField(
        max_length=255,
        blank=True,
    )

    # Digital Twin 모델 내부 좌표
    model_x = models.FloatField(
        null=True,
        blank=True,
    )

    model_y = models.FloatField(
        null=True,
        blank=True,
    )

    model_z = models.FloatField(
        null=True,
        blank=True,
    )

    firmware_version = models.CharField(
        max_length=50,
        blank=True,
    )

    is_active = models.BooleanField(
        default=True,
    )

    token_hash = models.CharField(
        max_length=64,
        blank=True,
        db_index=True,
        editable=False,
    )

    token_issued_at = models.DateTimeField(
        null=True,
        blank=True,
        editable=False,
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    updated_at = models.DateTimeField(
        auto_now=True,
    )

    class Meta:
        db_table = "devices"
        ordering = ["device_id"]

    def __str__(self):
        return f"{self.device_id} ({self.bridge.bridge_id})"


# =========================================================
# 5-2. HW 구간 집계 계측값
#
# INFREUM HW-BE 통신 연동 명세 v0.1 3·4절
#
# ESP32가 약 1초 구간을 집계한 값 1건을 Pi4가 전달한다.
# 필드명과 단위(g, °C, Hz)는 HW 계약을 그대로 유지한다.
#
# - received_at: Pi4 수신 시각 (계측 시각이 아님)
# - measured_at: ESP32 1초 계측 구간 종료 시각(Pi4 UTC 환산), 선택
# - ingested_at: Django 저장 시각
# - temperature_c: 측정 실패 시 NULL (0으로 치환하지 않음)
# - raw_payload: 수신 JSON 원본
#
# 측정값은 수정하지 않는다. 분석 결과는 별도 모델에 저장한다.
# =========================================================

class DeviceMeasurement(models.Model):
    # 약 1초마다 1행이 쌓이므로 BigAutoField 사용
    id = models.BigAutoField(
        primary_key=True,
    )

    # Pi4 → BE 재전송 중복 방지용 UUID
    # HW v0.1에는 아직 없으므로 선택값이다.
    event_id = models.UUIDField(
        null=True,
        blank=True,
        unique=True,
    )

    device = models.ForeignKey(
        Device,
        on_delete=models.PROTECT,
        related_name="measurements",
    )

    bridge = models.ForeignKey(
        Bridge,
        on_delete=models.PROTECT,
        related_name="device_measurements",
    )

    received_at = models.DateTimeField()

    # 계측 구간 종료 시각. HW가 보내기 전 기록은 NULL.
    measured_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    ingested_at = models.DateTimeField(
        auto_now_add=True,
    )

    # 부팅 이후 경과 시간. 32비트 순환 값을 담기 위해 BigInteger 사용
    uptime_ms = models.BigIntegerField()

    # 구간 평균 가속도 (중력 성분 포함)
    x_g = models.FloatField()
    y_g = models.FloatField()
    z_g = models.FloatField()

    temperature_c = models.FloatField(
        null=True,
        blank=True,
    )

    temperature_valid = models.BooleanField()

    vibration_rms_g = models.FloatField()
    delta_peak_g = models.FloatField()

    sampling_hz = models.FloatField()
    samples = models.PositiveIntegerField()
    clips = models.PositiveIntegerField()
    missed = models.PositiveIntegerField()

    raw_payload = models.JSONField()

    # 재전송 본문 비교용 SHA-256 (정렬된 키의 JSON 기준)
    # DB JSON 컬럼의 실수 표현 차이와 무관하게 비교하기 위해 둔다.
    payload_hash = models.CharField(
        max_length=64,
    )

    class Meta:
        db_table = "device_measurements"

        indexes = [
            models.Index(
                fields=["device", "received_at"]
            ),
            models.Index(
                fields=["bridge", "received_at"]
            ),
            models.Index(
                fields=["bridge", "measured_at"]
            ),
        ]

        ordering = ["received_at", "id"]

    def __str__(self):
        return (
            f"{self.device.device_id} / "
            f"{self.received_at}"
        )


# =========================================================
# 6. 분석 Window
#
# D13 window_id
#
# Measurement와 AI①/AI② 결과를 연결
# Sliding Window를 고려해서 M:N 관계 사용
# =========================================================

class AnalysisWindow(models.Model):
    window_id = models.CharField(
        max_length=100,
        unique=True,
        db_index=True,
    )

    bridge = models.ForeignKey(
        Bridge,
        on_delete=models.CASCADE,
        related_name="analysis_windows",
    )

    experiment = models.ForeignKey(
        Experiment,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="analysis_windows",
    )

    start_at = models.DateTimeField()

    end_at = models.DateTimeField(
        db_index=True,
    )

    measurements = models.ManyToManyField(
        Measurement,
        related_name="analysis_windows",
        blank=True,
    )

    # HW 구간 집계값(DeviceMeasurement) 묶음
    # AI①이 분석에 사용한 계측을 추적하는 데 사용한다.
    device_measurements = models.ManyToManyField(
        DeviceMeasurement,
        related_name="analysis_windows",
        blank=True,
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    class Meta:
        db_table = "analysis_windows"

        indexes = [
            models.Index(
                fields=["bridge", "end_at"]
            ),
        ]

        ordering = ["-end_at"]

    def __str__(self):
        return self.window_id


    # AI①/AI② 데이터 계약 버전
    schema_version = models.CharField(
        max_length=30,
        blank=True,
        default="",
    )

    # AI①에서 전달받은 원본 JSON
    ai1_payload = models.JSONField(
        null=True,
        blank=True,
    )

    # AI② 분석 API에 전달한 JSON
    ai2_request_payload = models.JSONField(
        null=True,
        blank=True,
    )


# =========================================================
# 7. AI① 이상징후 결과
#
# D08 Anomaly_Score
# D14 anomaly_label
# D19 model_version
#
# F08-05
# =========================================================

class AnomalyResult(models.Model):
    window = models.ForeignKey(
        AnalysisWindow,
        on_delete=models.CASCADE,
        related_name="anomaly_results",
    )

    sensor = models.ForeignKey(
        Sensor,
        on_delete=models.CASCADE,
        related_name="anomaly_results",
    )

    anomaly_score = models.FloatField()

    anomaly_label = models.CharField(
        max_length=20,
        choices=AnomalyLabel.choices,
        default=AnomalyLabel.PENDING,
    )

    model_version = models.CharField(
        max_length=100,
    )

    analyzed_at = models.DateTimeField(
        auto_now_add=True,
    )

    class Meta:
        db_table = "anomaly_results"

        constraints = [
            models.UniqueConstraint(
                fields=[
                    "window",
                    "sensor",
                    "model_version",
                ],
                name="unique_anomaly_result",
            )
        ]

        indexes = [
            models.Index(
                fields=["sensor", "analyzed_at"]
            ),
            models.Index(
                fields=["window"]
            ),
        ]

        ordering = ["-analyzed_at"]

    def __str__(self):
        return (
            f"{self.sensor.sensor_id} / "
            f"{self.anomaly_score}"
        )


# =========================================================
# 8. AI② 위험도 분석 결과
#
# D09 Risk_Score
# D10 Risk_Level
# D15 contributing_sensor_ids
# D19 model_version
#
# F08-06
# =========================================================

class RiskResult(models.Model):
    bridge = models.ForeignKey(
        Bridge,
        on_delete=models.CASCADE,
        related_name="risk_results",
    )

    window = models.ForeignKey(
        AnalysisWindow,
        on_delete=models.CASCADE,
        related_name="risk_results",
    )

    risk_score = models.FloatField(
        validators=[
            MinValueValidator(0),
            MaxValueValidator(100),
        ]
    )

    risk_level = models.CharField(
        max_length=20,
        choices=RiskLevel.choices,
    )

    model_version = models.CharField(
        max_length=100,
    )

    # D15
    contributing_sensors = models.ManyToManyField(
        Sensor,
        blank=True,
        related_name="contributed_risk_results",
    )

    # F08-06-04
    # contributing_sensor_ids를 통해 매핑한
    # 위험 의심 구조 부재
    suspected_components = models.ManyToManyField(
        Component,
        blank=True,
        related_name="suspected_risk_results",
    )

    analyzed_at = models.DateTimeField(
        auto_now_add=True,
        db_index=True,
    )

    class Meta:
        db_table = "risk_results"

        constraints = [
            models.CheckConstraint(
                condition=Q(
                    risk_score__gte=0,
                    risk_score__lte=100,
                ),
                name="risk_score_between_0_100",
            ),

            models.UniqueConstraint(
                fields=[
                    "window",
                    "model_version",
                ],
                name="unique_risk_result_per_model",
            ),
        ]

        indexes = [
            models.Index(
                fields=["bridge", "analyzed_at"]
            ),
            models.Index(
                fields=["risk_level"]
            ),
        ]

        ordering = ["-analyzed_at"]

    def __str__(self):
        return (
            f"{self.bridge.bridge_id} / "
            f"{self.risk_score} / "
            f"{self.get_risk_level_display()}"
        )


# =========================================================
# AI② 구조 상태 분석 결과
# AI② API Schema: ai2-risk-evidence-v1
# =========================================================
class AI2AnalysisResult(models.Model):

    # -----------------------------------------------------
    # AI② API Schema 버전
    #
    # 기존 DB 행에는 값이 없으므로 NULL 허용.
    # 신규 ingest에서는 Serializer에서 필수 검증 예정.
    # -----------------------------------------------------
    schema_version = models.CharField(
        max_length=50,
        null=True,
        blank=True,
        db_index=True,
    )

    # -----------------------------------------------------
    # AI②가 전달한 교량 유형
    # 예: BOX / TRUSS
    # -----------------------------------------------------
    bridge_type = models.CharField(
        max_length=20,
        null=True,
        blank=True,
    )

    # -----------------------------------------------------
    # AI②가 전달한 실험 ID
    # -----------------------------------------------------
    experiment_id = models.CharField(
        max_length=100,
        null=True,
        blank=True,
        db_index=True,
    )

    # -----------------------------------------------------
    # Backend AnalysisWindow 연결
    #
    # AI②의 window_id와 Backend의 AnalysisWindow가
    # 매칭되는 경우 연결한다.
    # -----------------------------------------------------
    window = models.ForeignKey(
        AnalysisWindow,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="ai2_analysis_results",
    )

    # -----------------------------------------------------
    # AI②가 실제로 보내온 원본 window_id
    #
    # 위 window FK와 별도로 원본 식별자를 보존한다.
    # -----------------------------------------------------
    source_window_id = models.CharField(
        max_length=100,
        null=True,
        blank=True,
        db_index=True,
    )

    # -----------------------------------------------------
    # AI② 원본 timestamp
    # -----------------------------------------------------
    source_timestamp = models.CharField(
        max_length=100,
        null=True,
        blank=True,
    )

    # -----------------------------------------------------
    # AI② event_time 객체
    #
    # window_start
    # window_start_us
    # window_end_us
    # 등을 JSON 그대로 보존
    # -----------------------------------------------------
    event_time = models.JSONField(
        null=True,
        blank=True,
    )

    # -----------------------------------------------------
    # AI② message_id
    # -----------------------------------------------------
    message_id = models.CharField(
        max_length=150,
        null=True,
        blank=True,
        db_index=True,
    )

    # -----------------------------------------------------
    # Model C 구조 상태 분류 결과
    #
    # NORMAL / D1 / D2 / D3
    #
    # 주의:
    # damage_class는 안전 등급이나 위험 등급이 아님.
    # -----------------------------------------------------
    damage_class = models.CharField(
        max_length=20,
        null=True,
        blank=True,
    )

    # -----------------------------------------------------
    # 구조 상태별 확률
    #
    # 예:
    # {
    #     "NORMAL": 0.05,
    #     "D1": 0.15,
    #     "D2": 0.72,
    #     "D3": 0.08
    # }
    # -----------------------------------------------------
    damage_probabilities = models.JSONField(
        null=True,
        blank=True,
    )

    # -----------------------------------------------------
    # 위험도 점수
    #
    # AI② v1에서는 NULL이 정상일 수 있음.
    # 절대로 NULL을 0으로 변환하지 않는다.
    # -----------------------------------------------------
    risk_score = models.FloatField(
        null=True,
        blank=True,
    )

    # -----------------------------------------------------
    # 위험 등급
    #
    # AI② v1에서는 NULL이 정상일 수 있음.
    # 절대로 NULL을 NORMAL로 변환하지 않는다.
    # -----------------------------------------------------
    risk_level = models.CharField(
        max_length=30,
        null=True,
        blank=True,
    )

    # -----------------------------------------------------
    # 위험도 산출 상태
    #
    # 예:
    # PENDING_VALIDATION
    # EVALUATION_ERROR
    #
    # 기존 DB 호환을 위해 NULL 허용.
    # -----------------------------------------------------
    risk_status = models.CharField(
        max_length=50,
        null=True,
        blank=True,
        db_index=True,
    )

    # -----------------------------------------------------
    # 데이터 품질 정보 전체
    #
    # primary_status 하나만 저장하지 않고
    # statuses 배열 등을 포함한 객체 전체를 저장한다.
    # -----------------------------------------------------
    data_quality = models.JSONField(
        default=dict,
        blank=True,
    )

    # -----------------------------------------------------
    # AI② 판단 근거 전체
    #
    # baseline
    # feature_changes
    # ai1_result
    # xgboost_model_c
    # error
    # 등을 그대로 저장
    # -----------------------------------------------------
    evidence = models.JSONField(
        default=dict,
        blank=True,
    )

    # -----------------------------------------------------
    # AI② 처리 상태
    #
    # 예:
    # PROCESSED
    # DUPLICATE
    # WINDOW_CONFLICT
    # STALE_DATA
    # FUTURE_TIMESTAMP
    # OUT_OF_ORDER
    #
    # 기존 DB 호환을 위해 NULL 허용.
    # -----------------------------------------------------
    processing_status = models.CharField(
        max_length=50,
        null=True,
        blank=True,
        db_index=True,
    )

    # -----------------------------------------------------
    # 중복 Window 여부
    # -----------------------------------------------------
    duplicate = models.BooleanField(
        default=False,
        db_index=True,
    )

    # -----------------------------------------------------
    # 순서 역전 여부
    # -----------------------------------------------------
    out_of_order = models.BooleanField(
        default=False,
        db_index=True,
    )

    # -----------------------------------------------------
    # AI②가 요청을 받은 시각
    #
    # 기존 DB에는 값이 없으므로 NULL 허용.
    # -----------------------------------------------------
    ai2_received_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    # -----------------------------------------------------
    # AI① 상태
    #
    # 예:
    # AVAILABLE
    # PENDING_WARMUP
    # -----------------------------------------------------
    ai1_status = models.CharField(
        max_length=50,
        null=True,
        blank=True,
    )

    # -----------------------------------------------------
    # Django Backend가 AI② 결과를 받은 시각
    #
    # 기존 데이터에는 값이 없으므로 NULL 허용.
    # 신규 ingest()에서 timezone.now() 기록 예정.
    # -----------------------------------------------------
    backend_received_at = models.DateTimeField(
        null=True,
        blank=True,
        db_index=True,
    )

    # -----------------------------------------------------
    # AI②가 전송한 JSON 원본 전체
    #
    # Schema 변경 및 디버깅을 위해 보존
    # -----------------------------------------------------
    raw_payload = models.JSONField(
        default=dict,
        blank=True,
    )

    # -----------------------------------------------------
    # 기존 AI② 결과 필드
    # 기존 DB 및 과거 테스트 데이터 호환을 위해 유지
    # -----------------------------------------------------

    # 기존 AI② 모델 버전
    model_version = models.CharField(
        max_length=100,
        blank=True,
    )

    # 기존 AI② 원본 응답
    raw_response = models.JSONField(
        null=True,
        blank=True,
    )

    # 기존 AI② 분석 결과 생성 시각
    analyzed_at = models.DateTimeField(
        auto_now_add=True,
    )

    class Meta:
        db_table = "ai2_analysis_results"
        ordering = [
            "-backend_received_at",
        ]

    def __str__(self):
        return (
            f"{self.source_window_id or 'NO_WINDOW'} "
            f"- {self.damage_class or 'NO_RESULT'}"
        )


# =========================================================
# 8-1. 외부 서비스 토큰
#
# AI② → BE 수신(POST /api/v1/ai2-hw-grades/ingest/) 인증용.
# 장치 토큰과 같이 SHA-256 해시만 저장하고 원문은 발급 때 한 번만 보여 준다.
# 발급: python manage.py issue_service_token --name AI2
# =========================================================
class ServiceToken(models.Model):
    id = models.BigAutoField(
        primary_key=True,
    )

    name = models.CharField(
        max_length=50,
        unique=True,
    )

    token_hash = models.CharField(
        max_length=64,
        db_index=True,
        editable=False,
    )

    is_active = models.BooleanField(
        default=True,
    )

    issued_at = models.DateTimeField()

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    class Meta:
        db_table = "service_tokens"
        ordering = ["name"]

    def __str__(self):
        return f"{self.name} (active={self.is_active})"


# =========================================================
# 8-2. 충격 이상 이벤트 (AI② 계약 v2 GRADE_EVENT)
#
# 충격 1회 = 1행. impact_event_id(Pi4 생성 UUID)가 HW → AI① → AI② → BE
# 전 구간의 키다. 같은 키 + 같은 내용은 중복, 다른 내용은 충돌(409).
#
# - impact_at: 실제 충격 시각 (Pi4 UTC)
# - risk_level HELD이면 risk_score는 NULL (0으로 바꾸지 않음)
# - display_mode: 받을 때 교량의 표시 모드 (GRADE/HOLD/DEMO)
# - demo: 합성 시연. 실측과 섞어 조회하지 않는다.
# =========================================================
class ImpactRiskLevel(models.TextChoices):
    NORMAL = "NORMAL", "정상"
    CAUTION = "CAUTION", "주의"
    WARNING = "WARNING", "경고"
    DANGER = "DANGER", "위험"
    HELD = "HELD", "판정 보류"


class DisplayMode(models.TextChoices):
    GRADE = "GRADE", "등급 표시"
    HOLD = "HOLD", "AI 판정 보류"
    DEMO = "DEMO", "합성 시연"


class ImpactEvent(models.Model):
    id = models.BigAutoField(
        primary_key=True,
    )

    impact_event_id = models.UUIDField(
        unique=True,
    )

    bridge = models.ForeignKey(
        Bridge,
        on_delete=models.PROTECT,
        related_name="impact_events",
    )

    # AI①·AI②가 보낸 교량 구분 (BOX / TRUSS)
    source_bridge = models.CharField(
        max_length=30,
    )

    demo = models.BooleanField(
        default=False,
        db_index=True,
    )

    ai1_model = models.CharField(
        max_length=100,
    )

    ai1_model_version = models.CharField(
        max_length=50,
    )

    impact_at = models.DateTimeField()

    judged_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    graded_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    score_ratio = models.FloatField(
        null=True,
        blank=True,
    )

    risk_score = models.FloatField(
        null=True,
        blank=True,
        validators=[
            MinValueValidator(0),
            MaxValueValidator(100),
        ],
    )

    risk_level = models.CharField(
        max_length=20,
        choices=ImpactRiskLevel.choices,
    )

    risk_level_ko = models.CharField(
        max_length=20,
        blank=True,
    )

    hold_code = models.CharField(
        max_length=200,
        blank=True,
    )

    hold_reason = models.TextField(
        blank=True,
    )

    # 보류 화면 문구 (계약 v2 6절, AI②가 hold_code로 만든 값)
    hold_text = models.CharField(
        max_length=500,
        blank=True,
    )

    reason = models.TextField(
        blank=True,
    )

    display_mode = models.CharField(
        max_length=10,
        choices=DisplayMode.choices,
    )

    # AI① 지표 (ind_f1_hz 등). 상세 화면용 선택 값
    indicators = models.JSONField(
        default=dict,
        blank=True,
    )

    schema_version = models.CharField(
        max_length=50,
    )

    # 이 이벤트가 담긴 요청 원본 전체
    raw_payload = models.JSONField()

    # 이벤트 객체(events[] 한 항목)의 정렬 JSON SHA-256. 재전송 비교용
    payload_hash = models.CharField(
        max_length=64,
    )

    backend_received_at = models.DateTimeField(
        auto_now_add=True,
    )

    class Meta:
        db_table = "impact_events"

        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(risk_score__isnull=True)
                    | Q(risk_score__gte=0, risk_score__lte=100)
                ),
                name="impact_risk_score_between_0_100",
            ),
            models.CheckConstraint(
                condition=(
                    ~Q(risk_level="HELD")
                    | Q(risk_score__isnull=True)
                ),
                name="impact_held_has_no_score",
            ),
        ]

        indexes = [
            models.Index(
                fields=["bridge", "impact_at"]
            ),
            models.Index(
                fields=["demo", "impact_at"]
            ),
        ]

        ordering = ["-impact_at", "-id"]

    def __str__(self):
        return f"{self.impact_event_id} {self.risk_level}"


# =========================================================
# 8-3. 교량별 AI 상태
#
# - ai_status_at·ai1_state: AI_STATUS(10초)로 갱신. 기록을 쌓지 않는다.
# - display_mode·display_text·models: GRADE_EVENT의 bridges[]로 갱신
# - latest_event: impact_at이 가장 늦은 이벤트 (도착 순서 아님)
# =========================================================
class BridgeAIState(models.Model):
    id = models.BigAutoField(
        primary_key=True,
    )

    bridge = models.OneToOneField(
        Bridge,
        on_delete=models.CASCADE,
        related_name="ai_state",
    )

    ai_status_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    ai1_state = models.CharField(
        max_length=30,
        blank=True,
    )

    display_mode = models.CharField(
        max_length=10,
        choices=DisplayMode.choices,
        blank=True,
    )

    display_text = models.CharField(
        max_length=200,
        blank=True,
    )

    models_state = models.JSONField(
        default=list,
        blank=True,
    )

    latest_event = models.ForeignKey(
        ImpactEvent,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )

    updated_at = models.DateTimeField(
        auto_now=True,
    )

    class Meta:
        db_table = "bridge_ai_states"

    def __str__(self):
        return f"{self.bridge_id} {self.display_mode or '-'}"


# =========================================================
# 9. 위험 알림
#
# D23 alert_id
# F08-12
# F11
# =========================================================

class Alert(models.Model):
    alert_id = models.UUIDField(
        default=uuid.uuid4,
        unique=True,
        editable=False,
    )

    bridge = models.ForeignKey(
        Bridge,
        on_delete=models.CASCADE,
        related_name="alerts",
    )

    # 같은 분석 결과를 반복 수신해도
    # 같은 알림을 중복 생성하지 않음
    # 기존 v1 위험 결과 연결 (v2 이벤트 알림에는 없음)
    risk_result = models.OneToOneField(
        RiskResult,
        on_delete=models.CASCADE,
        related_name="alert",
        null=True,
        blank=True,
    )

    # AI② v2 충격 이벤트 알림. 이벤트 1건에 알림 최대 1건
    impact_event = models.OneToOneField(
        ImpactEvent,
        on_delete=models.PROTECT,
        related_name="alert",
        null=True,
        blank=True,
    )

    risk_level = models.CharField(
        max_length=20,
        choices=RiskLevel.choices,
    )

    recommendation = models.TextField(
        blank=True,
    )

    status = models.CharField(
        max_length=20,
        choices=AlertStatus.choices,
        default=AlertStatus.UNCONFIRMED,
    )

    occurred_at = models.DateTimeField(
        auto_now_add=True,
        db_index=True,
    )

    resolved_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    is_read = models.BooleanField(
        default=False,
        db_index=True,
    )

    read_at = models.DateTimeField(
        null=True,
        blank=True,
    )


    class Meta:
        db_table = "alerts"

        indexes = [
            models.Index(
                fields=["bridge", "occurred_at"]
            ),
            models.Index(
                fields=["risk_level", "status"]
            ),
        ]

        ordering = ["-occurred_at"]

    def __str__(self):
        return (
            f"{self.bridge.bridge_id} - "
            f"{self.get_risk_level_display()}"
        )


# =========================================================
# 10. 알림 처리상태 변경 이력
#
# F08-12-03
# 미확인 → 확인 → 점검 중 → 조치 완료
# =========================================================

class AlertStatusHistory(models.Model):
    alert = models.ForeignKey(
        Alert,
        on_delete=models.CASCADE,
        related_name="status_history",
    )

    from_status = models.CharField(
        max_length=20,
        choices=AlertStatus.choices,
        blank=True,
    )

    to_status = models.CharField(
        max_length=20,
        choices=AlertStatus.choices,
    )

    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="alert_status_changes",
    )

    changed_at = models.DateTimeField(
        auto_now_add=True,
    )

    note = models.TextField(
        blank=True,
    )

    class Meta:
        db_table = "alert_status_history"
        ordering = ["-changed_at"]

    def __str__(self):
        return (
            f"{self.alert.alert_id}: "
            f"{self.from_status} -> {self.to_status}"
        )


# =========================================================
# 11. 운영 로그
#
# F12-03
# 수집·API·모델·재전송 실패 기록
# =========================================================

class OperationLog(models.Model):
    level = models.CharField(
        max_length=10,
        choices=LogLevel.choices,
        default=LogLevel.INFO,
    )

    source = models.CharField(
        max_length=50,
    )

    target_id = models.CharField(
        max_length=100,
        blank=True,
    )

    error_code = models.CharField(
        max_length=50,
        blank=True,
    )

    message = models.TextField()

    retry_result = models.TextField(
        blank=True,
    )

    occurred_at = models.DateTimeField(
        auto_now_add=True,
        db_index=True,
    )

    class Meta:
        db_table = "operation_logs"
        ordering = ["-occurred_at"]

    def __str__(self):
        return f"[{self.level}] {self.source} - {self.message[:30]}"

# =========================================================
# 12. 전문 모델 관리 (발표 자료 05. BE 설계안)
#
# - ExpertModel: AI① 전문 모델 단위 등록 정보. AI② 위험등급 버전은 필드로 둔다.
# - BridgeModelAssignment: 교량에 실제 적용된 모델. 교체 시 ended_at을 채워 이력을 남긴다.
# - ModelEvaluation: 교량별 모델 적합성 평가(판단은 AI, BE는 기록).
#   AI 평가 전송 경로가 생기기 전에는 BE가 대신 등록하고 source=BE_REGISTERED로 구분한다.
# =========================================================
class ExpertModelRole(models.TextChoices):
    PRIMARY = "PRIMARY", "주 모델"
    AUXILIARY = "AUXILIARY", "보조 모델"


class ExpertModelStatus(models.TextChoices):
    DEVELOPING = "DEVELOPING", "개발 중"
    VALIDATING = "VALIDATING", "검증 중(판정 보류)"
    VALIDATED = "VALIDATED", "검증 완료"
    OPERATING = "OPERATING", "운영 적용"
    EXCLUDED = "EXCLUDED", "적용 제외"


class ExpertModel(models.Model):
    model_id = models.CharField(
        max_length=50,
        unique=True,
        db_index=True,
    )

    name = models.CharField(
        max_length=100,
    )

    version = models.CharField(
        max_length=30,
        blank=True,
    )

    ai2_version = models.CharField(
        max_length=50,
        blank=True,
    )

    role = models.CharField(
        max_length=10,
        choices=ExpertModelRole.choices,
        default=ExpertModelRole.PRIMARY,
    )

    status = models.CharField(
        max_length=12,
        choices=ExpertModelStatus.choices,
        default=ExpertModelStatus.DEVELOPING,
    )

    target_bridge_type = models.CharField(
        max_length=30,
        choices=BridgeType.choices,
        blank=True,
    )

    data_source = models.CharField(
        max_length=200,
        blank=True,
    )

    algorithm = models.CharField(
        max_length=200,
        blank=True,
    )

    required_sensors = models.JSONField(
        default=list,
        blank=True,
    )

    applicable_conditions = models.TextField(
        blank=True,
    )

    validation_summary = models.TextField(
        blank=True,
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    updated_at = models.DateTimeField(
        auto_now=True,
    )

    class Meta:
        db_table = "expert_models"
        ordering = ["model_id"]

    def __str__(self):
        return f"{self.model_id} {self.version or '-'} ({self.status})"


class BridgeModelAssignment(models.Model):
    bridge = models.ForeignKey(
        Bridge,
        on_delete=models.CASCADE,
        related_name="model_assignments",
    )

    model = models.ForeignKey(
        ExpertModel,
        on_delete=models.PROTECT,
        related_name="assignments",
    )

    started_at = models.DateTimeField(
        default=timezone.now,
    )

    ended_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    note = models.CharField(
        max_length=200,
        blank=True,
    )

    class Meta:
        db_table = "bridge_model_assignments"
        # 같은 교량·모델의 적용 중 기록은 하나만 둔다. MySQL은 조건부 고유 제약을
        # 지원하지 않으므로 등록 코드(seed_expert_models, 관리자)에서 지킨다.
        ordering = ["-started_at", "-id"]

    def __str__(self):
        state = "적용 중" if self.ended_at is None else "종료"
        return f"{self.bridge.bridge_id} ← {self.model.model_id} ({state})"


class EvaluationDecision(models.TextChoices):
    APPLY = "APPLY", "적합 모델 있음"
    HOLD = "HOLD", "판정 보류"


class EvaluationSource(models.TextChoices):
    AI = "AI", "AI 전송"
    BE_REGISTERED = "BE_REGISTERED", "BE 대리 등록"


class ModelEvaluation(models.Model):
    bridge = models.ForeignKey(
        Bridge,
        on_delete=models.CASCADE,
        related_name="model_evaluations",
    )

    decision = models.CharField(
        max_length=10,
        choices=EvaluationDecision.choices,
    )

    recommended_model = models.ForeignKey(
        ExpertModel,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="evaluations",
    )

    reason = models.TextField(
        blank=True,
    )

    validation_status = models.CharField(
        max_length=30,
        blank=True,
    )

    evaluated_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    source = models.CharField(
        max_length=15,
        choices=EvaluationSource.choices,
        default=EvaluationSource.AI,
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    class Meta:
        db_table = "model_evaluations"
        ordering = ["-created_at", "-id"]

    def __str__(self):
        model_id = self.recommended_model.model_id if self.recommended_model else "-"
        return f"{self.bridge.bridge_id} {self.decision} {model_id}"
