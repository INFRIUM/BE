# myapp/serializers.py

from rest_framework import serializers
from django.conf import settings
from django.contrib.auth import get_user_model
from django.utils import timezone

from .models import (
    Bridge,
    Component,
    Sensor,
    Experiment,
    Measurement,
    Device,
    DeviceMeasurement,
    AnalysisWindow,
    AnomalyResult,
    RiskResult,
    AI2AnalysisResult,
    Alert,
    AlertStatusHistory,
    OperationLog,
    ImpactEvent,
    BridgeAIState,
    ExpertModel,
    BridgeModelAssignment,
    ModelEvaluation,
    ExpertModelRole,
)

User = get_user_model()


# =========================================================
# 사용자
# =========================================================
class UserSerializer(serializers.ModelSerializer):
    name = serializers.CharField(
        source="first_name",
        read_only=True,
    )

    class Meta:
        model = User
        fields = [
            "id",
            "name",
            "email",
        ]


# =========================================================
# 회원가입
# =========================================================
class RegisterSerializer(serializers.Serializer):
    name = serializers.CharField(
        max_length=150,
    )

    email = serializers.EmailField()

    password = serializers.CharField(
        write_only=True,
        min_length=8,
    )

    password_confirm = serializers.CharField(
        write_only=True,
        min_length=8,
    )

    def validate_email(self, value):
        email = value.strip().lower()

        if User.objects.filter(
            email__iexact=email
        ).exists():
            raise serializers.ValidationError(
                "이미 가입된 이메일입니다."
            )

        return email

    def validate(self, attrs):
        if attrs["password"] != attrs["password_confirm"]:
            raise serializers.ValidationError({
                "password_confirm":
                    "비밀번호가 일치하지 않습니다."
            })

        return attrs

    def create(self, validated_data):
        validated_data.pop(
            "password_confirm"
        )

        name = validated_data["name"]
        email = validated_data["email"]
        password = validated_data["password"]

        user = User.objects.create_user(
            username=email,
            email=email,
            password=password,
            first_name=name,
        )

        return user


# =========================================================
# 로그인
# =========================================================
class LoginSerializer(serializers.Serializer):
    email = serializers.EmailField()

    password = serializers.CharField(
        write_only=True,
    )


# =========================================================
# 교량
# =========================================================
class BridgeSerializer(serializers.ModelSerializer):
    # 현재 적용 중인 주 모델(PRIMARY). 없으면 null.
    applied_model_id = serializers.SerializerMethodField()

    class Meta:
        model = Bridge
        fields = "__all__"
        read_only_fields = [
            "created_at",
            "updated_at",
        ]

    def get_applied_model_id(self, bridge):
        assignment = (
            bridge.model_assignments.filter(
                ended_at__isnull=True,
                model__role=ExpertModelRole.PRIMARY,
            )
            .select_related("model")
            .order_by("-started_at", "-id")
            .first()
        )
        return assignment.model.model_id if assignment else None


# =========================================================
# 구조 부재
# =========================================================
class ComponentSerializer(serializers.ModelSerializer):
    class Meta:
        model = Component
        fields = "__all__"


# =========================================================
# 센서
# =========================================================
class SensorSerializer(serializers.ModelSerializer):
    class Meta:
        model = Sensor
        fields = "__all__"
        read_only_fields = [
            "created_at",
            "updated_at",
        ]


# =========================================================
# 실험
# =========================================================
class ExperimentSerializer(serializers.ModelSerializer):
    class Meta:
        model = Experiment
        fields = "__all__"
        read_only_fields = [
            "created_at",
        ]


# =========================================================
# 원시 계측 데이터
# =========================================================
class MeasurementSerializer(serializers.ModelSerializer):
    bridge_id = serializers.CharField(
        source="bridge.bridge_id",
        read_only=True,
    )

    sensor_id = serializers.CharField(
        source="sensor.sensor_id",
        read_only=True,
    )

    sensor_type = serializers.CharField(
        source="sensor.sensor_type",
        read_only=True,
    )

    class Meta:
        model = Measurement
        fields = "__all__"


# =========================================================
# HW 구간 집계 계측값 조회
#
# 수신(POST)은 views.DeviceMeasurementViewSet.create에서
# device_ingest.validate_ingest_payload로 검증한다.
# =========================================================
class DeviceMeasurementSerializer(serializers.ModelSerializer):
    device_id = serializers.CharField(
        source="device.device_id",
        read_only=True,
    )

    bridge_id = serializers.CharField(
        source="bridge.bridge_id",
        read_only=True,
    )

    class Meta:
        model = DeviceMeasurement
        fields = [
            "id",
            "event_id",
            "device_id",
            "bridge_id",
            "received_at",
            "measured_at",
            "ingested_at",
            "uptime_ms",
            "x_g",
            "y_g",
            "z_g",
            "temperature_c",
            "temperature_valid",
            "vibration_rms_g",
            "delta_peak_g",
            "sampling_hz",
            "samples",
            "clips",
            "missed",
        ]
        read_only_fields = fields


class DeviceMeasurementDetailSerializer(DeviceMeasurementSerializer):
    class Meta(DeviceMeasurementSerializer.Meta):
        fields = [
            *DeviceMeasurementSerializer.Meta.fields,
            "raw_payload",
        ]
        read_only_fields = fields


# =========================================================
# HW 장치와 연결 상태
#
# 디지털 트윈용: 마지막 수신 시각과 지연 여부를 함께 제공한다.
# 토큰 해시는 노출하지 않는다.
# =========================================================
class DeviceSerializer(serializers.ModelSerializer):
    bridge_id = serializers.CharField(
        source="bridge.bridge_id",
        read_only=True,
    )

    last_received_at = serializers.SerializerMethodField()
    last_ingested_at = serializers.SerializerMethodField()
    seconds_since_last_ingest = serializers.SerializerMethodField()
    is_stale = serializers.SerializerMethodField()
    latest_measurement = serializers.SerializerMethodField()

    class Meta:
        model = Device
        fields = [
            "id",
            "device_id",
            "bridge",
            "bridge_id",
            "name",
            "location",
            "model_x",
            "model_y",
            "model_z",
            "firmware_version",
            "is_active",
            "last_received_at",
            "last_ingested_at",
            "seconds_since_last_ingest",
            "is_stale",
            "latest_measurement",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields

    def _latest(self, device):
        cache = self.context.setdefault(
            "_latest_measurements",
            {},
        )

        if device.pk not in cache:
            cache[device.pk] = (
                device.measurements
                .order_by("-ingested_at", "-id")
                .first()
            )

        return cache[device.pk]

    def _age_seconds(self, device):
        latest = self._latest(device)

        if latest is None:
            return None

        now = self.context.get("now") or timezone.now()

        return round(
            (now - latest.ingested_at).total_seconds(),
            3,
        )

    def get_last_received_at(self, device):
        latest = self._latest(device)

        if latest is None:
            return None

        return serializers.DateTimeField().to_representation(
            latest.received_at
        )

    def get_last_ingested_at(self, device):
        latest = self._latest(device)

        if latest is None:
            return None

        return serializers.DateTimeField().to_representation(
            latest.ingested_at
        )

    def get_seconds_since_last_ingest(self, device):
        return self._age_seconds(device)

    def get_is_stale(self, device):
        age = self._age_seconds(device)

        if age is None:
            return True

        return age > self.context.get(
            "stale_after_seconds",
            settings.DEVICE_STALE_AFTER_SECONDS,
        )

    def get_latest_measurement(self, device):
        latest = self._latest(device)

        if latest is None:
            return None

        return DeviceMeasurementSerializer(
            latest
        ).data


# =========================================================
# 분석 Window
# =========================================================
class AnalysisWindowSerializer(serializers.ModelSerializer):
    class Meta:
        model = AnalysisWindow
        fields = "__all__"
        read_only_fields = [
            "created_at",
        ]


# =========================================================
# AI① 이상징후 탐지 결과
# =========================================================
class AnomalyResultSerializer(serializers.ModelSerializer):
    class Meta:
        model = AnomalyResult
        fields = "__all__"
        read_only_fields = [
            "analyzed_at",
        ]


# =========================================================
# AI② 위험도 분석 결과
# =========================================================
class RiskResultSerializer(serializers.ModelSerializer):
    class Meta:
        model = RiskResult
        fields = "__all__"
        read_only_fields = [
            "analyzed_at",
        ]


# =========================================================
# AI② 구조 상태 분류 결과 - Frontend 조회용
#
# 주의:
# damage_class = 구조 상태 분류 결과
# risk_level   = 실제 안전 등급으로 확정된 값이 아님
# AI② v1에서는 risk_score / risk_level이 NULL일 수 있음
# =========================================================
class AI2AnalysisResultSerializer(serializers.ModelSerializer):

    bridge_id = serializers.SerializerMethodField()

    window_id = serializers.CharField(
        source="source_window_id",
        read_only=True,
    )

    class Meta:
        model = AI2AnalysisResult
        fields = "__all__"

        read_only_fields = [
            "id",
            "backend_received_at",
            "analyzed_at",
        ]

    def get_bridge_id(self, obj):
        if obj.window and obj.window.bridge:
            return obj.window.bridge.bridge_id

        return None


# =========================================================
# AI② → Backend 수신용 Serializer
#
# AI② API Schema:
# ai2-risk-evidence-v1
#
# 주의:
# - AI② v1에서는 risk_score / risk_level이 항상 NULL
# - damage_class는 구조 상태 분류 결과이며 안전 등급이 아님
# - data_quality / evidence 객체 전체를 보존
# - 오류 결과에서는 일부 식별 필드가 NULL일 수 있음
# =========================================================
class AI2AnalysisResultIngestSerializer(serializers.Serializer):

    # -----------------------------------------------------
    # 식별 / 메타데이터
    # -----------------------------------------------------
    schema_version = serializers.CharField(
        max_length=50,
        required=True,
    )

    bridge_type = serializers.ChoiceField(
        choices=[
            "BOX",
            "TRUSS",
        ],
        required=True,
        allow_null=True,
    )

    experiment_id = serializers.CharField(
        max_length=100,
        required=True,
        allow_null=True,
        allow_blank=True,
    )

    # 오류 결과에서는 NULL 가능
    window_id = serializers.CharField(
        max_length=100,
        required=True,
        allow_null=True,
        allow_blank=False,
    )

    # 오류 결과에서는 NULL 가능
    timestamp = serializers.CharField(
        max_length=100,
        required=True,
        allow_null=True,
        allow_blank=False,
    )

    event_time = serializers.JSONField(
        required=True,
        allow_null=True,
    )

    message_id = serializers.CharField(
        max_length=150,
        required=True,
        allow_null=True,
        allow_blank=True,
    )

    # -----------------------------------------------------
    # Model C 구조 상태 분류 결과
    # -----------------------------------------------------
    damage_class = serializers.ChoiceField(
        choices=[
            "NORMAL",
            "D1",
            "D2",
            "D3",
        ],
        required=True,
        allow_null=True,
    )

    damage_probabilities = serializers.JSONField(
        required=True,
        allow_null=True,
    )

    # -----------------------------------------------------
    # 위험도
    #
    # AI② v1에서는 두 값 모두 항상 NULL
    # -----------------------------------------------------
    risk_score = serializers.FloatField(
        required=True,
        allow_null=True,
    )

    risk_level = serializers.CharField(
        max_length=30,
        required=True,
        allow_null=True,
    )

    risk_status = serializers.ChoiceField(
        choices=[
            "PENDING_VALIDATION",
            "EVALUATION_ERROR",
        ],
        required=True,
    )

    # -----------------------------------------------------
    # 품질 / 판단 근거
    # -----------------------------------------------------
    data_quality = serializers.JSONField(
        required=True,
    )

    evidence = serializers.JSONField(
        required=True,
    )

    # -----------------------------------------------------
    # AI② 처리 상태
    # -----------------------------------------------------
    processing_status = serializers.ChoiceField(
        choices=[
            "PROCESSED",
            "DUPLICATE",
            "WINDOW_CONFLICT",
            "STALE_DATA",
            "FUTURE_TIMESTAMP",
            "OUT_OF_ORDER",
        ],
        required=True,
    )

    duplicate = serializers.BooleanField(
        required=True,
    )

    out_of_order = serializers.BooleanField(
        required=True,
    )

    received_at = serializers.DateTimeField(
        required=True,
    )

    # 정상 처리에서는 AVAILABLE / PENDING_WARMUP
    # 오류 응답 호환을 위해 NULL 허용
    ai1_status = serializers.ChoiceField(
        choices=[
            "AVAILABLE",
            "PENDING_WARMUP",
        ],
        required=False,
        allow_null=True,
    )

    # -----------------------------------------------------
    # 전체 Payload 검증
    # -----------------------------------------------------
    def validate(self, attrs):

        # =================================================
        # 1. Schema Version
        # =================================================
        if attrs["schema_version"] != "ai2-risk-evidence-v1":
            raise serializers.ValidationError({
                "schema_version":
                    "지원하지 않는 AI② schema_version입니다."
            })

        # =================================================
        # 2. AI② v1에서는 Risk 값이 반드시 NULL
        # =================================================
        if attrs.get("risk_score") is not None:
            raise serializers.ValidationError({
                "risk_score":
                    "AI② v1에서는 risk_score가 반드시 null이어야 합니다."
            })

        if attrs.get("risk_level") is not None:
            raise serializers.ValidationError({
                "risk_level":
                    "AI② v1에서는 risk_level이 반드시 null이어야 합니다."
            })

        # =================================================
        # 3. event_time 객체 타입 검증
        # =================================================
        event_time = attrs.get("event_time")

        if (
            event_time is not None
            and not isinstance(event_time, dict)
        ):
            raise serializers.ValidationError({
                "event_time":
                    "event_time은 object 또는 null이어야 합니다."
            })

        # =================================================
        # 4. damage_probabilities 객체 타입 / Key 검증
        # =================================================
        probabilities = attrs.get(
            "damage_probabilities"
        )

        if probabilities is not None:

            if not isinstance(probabilities, dict):
                raise serializers.ValidationError({
                    "damage_probabilities":
                        "damage_probabilities는 object 또는 null이어야 합니다."
                })

            allowed_keys = {
                "NORMAL",
                "D1",
                "D2",
                "D3",
            }

            unknown_keys = (
                set(probabilities.keys())
                - allowed_keys
            )

            if unknown_keys:
                raise serializers.ValidationError({
                    "damage_probabilities":
                        "허용되지 않은 damage class가 포함되어 있습니다."
                })

            # 확률 값은 숫자여야 함
            for key, value in probabilities.items():

                if (
                    isinstance(value, bool)
                    or not isinstance(value, (int, float))
                ):
                    raise serializers.ValidationError({
                        "damage_probabilities":
                            f"{key} 확률값은 숫자여야 합니다."
                    })

                if value < 0 or value > 1:
                    raise serializers.ValidationError({
                        "damage_probabilities":
                            f"{key} 확률값은 0 이상 1 이하여야 합니다."
                    })

        # =================================================
        # 5. data_quality는 object
        # =================================================
        data_quality = attrs.get("data_quality")

        if not isinstance(data_quality, dict):
            raise serializers.ValidationError({
                "data_quality":
                    "data_quality는 object여야 합니다."
            })

        # =================================================
        # 6. evidence는 object
        # =================================================
        evidence = attrs.get("evidence")

        if not isinstance(evidence, dict):
            raise serializers.ValidationError({
                "evidence":
                    "evidence는 object여야 합니다."
            })

        # =================================================
        # 7. duplicate / processing_status 일관성
        # =================================================
        processing_status = attrs["processing_status"]
        duplicate = attrs["duplicate"]
        out_of_order = attrs["out_of_order"]

        if processing_status in {
            "DUPLICATE",
            "WINDOW_CONFLICT",
        }:
            if duplicate is not True:
                raise serializers.ValidationError({
                    "duplicate":
                        "DUPLICATE 또는 WINDOW_CONFLICT에서는 "
                        "duplicate가 true여야 합니다."
                })

        else:
            if duplicate is True:
                raise serializers.ValidationError({
                    "duplicate":
                        "DUPLICATE 또는 WINDOW_CONFLICT가 아닌 경우 "
                        "duplicate는 false여야 합니다."
                })

        # =================================================
        # 8. OUT_OF_ORDER 일관성
        # =================================================
        if (
            processing_status == "OUT_OF_ORDER"
            and out_of_order is not True
        ):
            raise serializers.ValidationError({
                "out_of_order":
                    "OUT_OF_ORDER 상태에서는 "
                    "out_of_order가 true여야 합니다."
            })

        # =================================================
        # 9. 정상/중복/충돌 상태에서는
        #    out_of_order가 false여야 함
        # =================================================
        if (
                processing_status in {
            "PROCESSED",
            "DUPLICATE",
            "WINDOW_CONFLICT",
        }
                and out_of_order is True
        ):
            raise serializers.ValidationError({
                "out_of_order":
                    "PROCESSED, DUPLICATE, WINDOW_CONFLICT 상태에서는 "
                    "out_of_order가 false여야 합니다."
            })

        # =================================================
        # 10. 정상 분석에서는 ai1_status 필수
        # =================================================
        risk_status = attrs["risk_status"]
        ai1_status = attrs.get("ai1_status")

        if (
                risk_status == "PENDING_VALIDATION"
                and ai1_status not in {
            "AVAILABLE",
            "PENDING_WARMUP",
        }
        ):
            raise serializers.ValidationError({
                "ai1_status":
                    "PENDING_VALIDATION 상태에서는 "
                    "ai1_status가 AVAILABLE 또는 "
                    "PENDING_WARMUP이어야 합니다."
            })

        return attrs


# =========================================================
# 위험 알림
# =========================================================
class AlertSerializer(serializers.ModelSerializer):
    # bridge(정수 PK)와 함께 교량 문자열 ID를 준다.
    bridge_id = serializers.CharField(
        source="bridge.bridge_id",
        read_only=True,
    )

    # AI② v2 충격 이벤트 알림이면 이벤트 요약. v1 알림은 null
    impact_event_id = serializers.SerializerMethodField()
    impact_at = serializers.SerializerMethodField()
    risk_score = serializers.SerializerMethodField()
    display_mode = serializers.SerializerMethodField()

    def _event_value(self, alert, name):
        event = alert.impact_event
        return None if event is None else getattr(event, name)

    def get_impact_event_id(self, alert):
        value = self._event_value(alert, "impact_event_id")
        return None if value is None else str(value)

    def get_impact_at(self, alert):
        value = self._event_value(alert, "impact_at")
        return None if value is None else serializers.DateTimeField().to_representation(value)

    def get_risk_score(self, alert):
        return self._event_value(alert, "risk_score")

    def get_display_mode(self, alert):
        return self._event_value(alert, "display_mode")

    class Meta:
        model = Alert
        fields = "__all__"

        read_only_fields = [
            "alert_id",
            "occurred_at",
            "status",
            "resolved_at",
            "is_read",
            "read_at",
        ]


# =========================================================
# 알림 처리상태 변경 이력
# =========================================================
class AlertStatusHistorySerializer(serializers.ModelSerializer):
    class Meta:
        model = AlertStatusHistory
        fields = "__all__"
        read_only_fields = [
            "changed_at",
        ]


# =========================================================
# 운영 로그
# =========================================================
class OperationLogSerializer(serializers.ModelSerializer):
    class Meta:
        model = OperationLog
        fields = "__all__"
        read_only_fields = [
            "occurred_at",
        ]

# =========================================================
# 충격 이상 이벤트 (AI② 계약 v2)
# =========================================================
IMPACT_EVENT_FIELDS = [
    "id",
    "impact_event_id",
    "bridge_id",
    "source_bridge",
    "demo",
    "ai1_model",
    "ai1_model_version",
    "impact_at",
    "judged_at",
    "graded_at",
    "backend_received_at",
    "score_ratio",
    "risk_score",
    "risk_level",
    "risk_level_ko",
    "hold_code",
    "hold_text",
    "hold_reason",
    "reason",
    "display_mode",
    "indicators",
]


class ImpactEventSummarySerializer(serializers.ModelSerializer):
    """교량 상태의 latest_event 등 짧은 표시용."""

    class Meta:
        model = ImpactEvent
        fields = [
            "impact_event_id",
            "impact_at",
            "risk_level",
            "risk_level_ko",
            "risk_score",
            "hold_code",
            "hold_text",
            "display_mode",
        ]
        read_only_fields = fields


class ImpactEventSerializer(serializers.ModelSerializer):
    bridge_id = serializers.CharField(
        source="bridge.bridge_id",
        read_only=True,
    )

    alert = serializers.SerializerMethodField()

    class Meta:
        model = ImpactEvent
        fields = IMPACT_EVENT_FIELDS + ["alert"]
        read_only_fields = fields

    def get_alert(self, event):
        alert = getattr(event, "alert", None)

        if alert is None:
            return None

        return {
            "id": alert.id,
            "alert_id": str(alert.alert_id),
            "status": alert.status,
            "is_read": alert.is_read,
        }


class ImpactEventDetailSerializer(ImpactEventSerializer):
    # 충격 전후 1초 기록 수집 상태 (뷰에서 context["impact_context"]로 계산)
    context = serializers.SerializerMethodField()

    class Meta(ImpactEventSerializer.Meta):
        fields = IMPACT_EVENT_FIELDS + ["alert", "context", "raw_payload"]
        read_only_fields = fields

    def get_context(self, event):
        return self.context.get("impact_context")


# =========================================================
# 교량별 AI 상태
# =========================================================
class BridgeAIStateSerializer(serializers.ModelSerializer):
    bridge_id = serializers.CharField(
        source="bridge.bridge_id",
        read_only=True,
    )

    models = serializers.JSONField(
        source="models_state",
        read_only=True,
    )

    seconds_since_ai_status = serializers.SerializerMethodField()
    is_ai_stale = serializers.SerializerMethodField()
    latest_event = ImpactEventSummarySerializer(read_only=True)

    class Meta:
        model = BridgeAIState
        fields = [
            "bridge_id",
            "ai_status_at",
            "ai1_state",
            "seconds_since_ai_status",
            "is_ai_stale",
            "display_mode",
            "display_text",
            "models",
            "latest_event",
            "updated_at",
        ]
        read_only_fields = fields

    def get_seconds_since_ai_status(self, state):
        if state.ai_status_at is None:
            return None

        now = self.context.get("now") or timezone.now()
        return round((now - state.ai_status_at).total_seconds(), 1)

    def get_is_ai_stale(self, state):
        seconds = self.get_seconds_since_ai_status(state)

        if seconds is None:
            return True

        stale_after = self.context.get(
            "stale_after",
            settings.AI_STATUS_STALE_AFTER_SECONDS,
        )
        return seconds > stale_after


# =========================================================
# 전문 모델 관리
# =========================================================
class ExpertModelSerializer(serializers.ModelSerializer):
    applied_bridges = serializers.SerializerMethodField()

    class Meta:
        model = ExpertModel
        fields = [
            "model_id",
            "name",
            "version",
            "ai2_version",
            "role",
            "status",
            "target_bridge_type",
            "data_source",
            "algorithm",
            "required_sensors",
            "applicable_conditions",
            "validation_summary",
            "applied_bridges",
            "updated_at",
        ]
        read_only_fields = fields

    def get_applied_bridges(self, expert_model):
        return sorted(
            assignment.bridge.bridge_id
            for assignment in expert_model.assignments.all()
            if assignment.ended_at is None
        )


class ModelEvaluationSerializer(serializers.ModelSerializer):
    bridge_id = serializers.CharField(
        source="bridge.bridge_id",
        read_only=True,
    )

    recommended_model_id = serializers.CharField(
        source="recommended_model.model_id",
        read_only=True,
        default=None,
    )

    validation_status = serializers.SerializerMethodField()

    class Meta:
        model = ModelEvaluation
        fields = [
            "id",
            "bridge_id",
            "decision",
            "recommended_model_id",
            "reason",
            "validation_status",
            "evaluated_at",
            "source",
            "created_at",
        ]
        read_only_fields = fields

    def get_validation_status(self, evaluation):
        # 평가에 값이 없으면 AI②가 보낸 교량 상태(models[].hw_state_code)에서 찾는다.
        if evaluation.validation_status:
            return evaluation.validation_status

        model = evaluation.recommended_model
        state = getattr(evaluation.bridge, "ai_state", None)

        if model is None or state is None:
            return None

        for entry in state.models_state or []:
            if not isinstance(entry, dict):
                continue
            if model.model_id in (entry.get("model_family"), entry.get("ai1_model")):
                return entry.get("hw_state_code") or None

        return None
