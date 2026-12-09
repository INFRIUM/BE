# myapp/views.py

from django.conf import settings
from django.db import IntegrityError, transaction
from django.contrib.auth import authenticate
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from rest_framework.exceptions import ParseError, ValidationError
from rest_framework import mixins, status, viewsets, generics
from rest_framework.authtoken.models import Token
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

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
    AlertStatus,
    AlertStatusHistory,
    OperationLog,
)

from .device_ingest import (
    extract_bearer_token,
    hash_device_token,
    hash_payload,
    validate_batch_payload,
    validate_ingest_payload,
)

from .serializers import (
    BridgeSerializer,
    ComponentSerializer,
    SensorSerializer,
    ExperimentSerializer,
    MeasurementSerializer,
    DeviceSerializer,
    DeviceMeasurementSerializer,
    DeviceMeasurementDetailSerializer,
    AnalysisWindowSerializer,
    AnomalyResultSerializer,
    RiskResultSerializer,
    AI2AnalysisResultSerializer,
    AI2AnalysisResultIngestSerializer,
    AlertSerializer,
    AlertStatusHistorySerializer,
    OperationLogSerializer,
    UserSerializer,
    RegisterSerializer,
    LoginSerializer,

)


# =========================================================
# 회원가입
# =========================================================
class RegisterView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = RegisterSerializer(
            data=request.data
        )

        serializer.is_valid(
            raise_exception=True
        )

        user = serializer.save()

        return Response(
            {
                "message": "회원가입이 완료되었습니다.",
                "user": UserSerializer(user).data,
            },
            status=status.HTTP_201_CREATED,
        )


# =========================================================
# 로그인
# =========================================================
class LoginView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = LoginSerializer(
            data=request.data
        )

        serializer.is_valid(
            raise_exception=True
        )

        email = (
            serializer.validated_data["email"]
            .strip()
            .lower()
        )

        password = serializer.validated_data[
            "password"
        ]

        user = authenticate(
            username=email,
            password=password,
        )

        if user is None:
            return Response(
                {
                    "error": "이메일 또는 비밀번호가 올바르지 않습니다."
                },
                status=status.HTTP_401_UNAUTHORIZED,
            )

        token, _ = Token.objects.get_or_create(
            user=user
        )

        return Response(
            {
                "message": "로그인되었습니다.",
                "token": token.key,
                "user": UserSerializer(user).data,
            },
            status=status.HTTP_200_OK,
        )


# =========================================================
# 현재 로그인 사용자
# =========================================================
class MeView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(
            UserSerializer(
                request.user
            ).data,
            status=status.HTTP_200_OK,
        )


# =========================================================
# 로그아웃
# =========================================================
class LogoutView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        Token.objects.filter(
            user=request.user
        ).delete()

        return Response(
            {
                "message": "로그아웃되었습니다."
            },
            status=status.HTTP_200_OK,
        )


# =========================================================
# 교량
# =========================================================
class BridgeViewSet(viewsets.ModelViewSet):
    queryset = Bridge.objects.all()
    serializer_class = BridgeSerializer


# =========================================================
# 구조 부재
# =========================================================
class ComponentViewSet(viewsets.ModelViewSet):
    queryset = Component.objects.all()
    serializer_class = ComponentSerializer


# =========================================================
# 센서
# =========================================================
class SensorViewSet(viewsets.ModelViewSet):
    queryset = Sensor.objects.all()
    serializer_class = SensorSerializer

    def get_queryset(self):
        queryset = super().get_queryset()

        bridge_id = self.request.query_params.get("bridge_id")

        if bridge_id:
            queryset = queryset.filter(
                bridge__bridge_id=bridge_id
            )

        return queryset


# =========================================================
# 실험
# =========================================================
class ExperimentViewSet(viewsets.ModelViewSet):
    queryset = Experiment.objects.all()
    serializer_class = ExperimentSerializer


# =========================================================
# 원시 계측 데이터
# =========================================================
class MeasurementViewSet(viewsets.ModelViewSet):
    queryset = (
        Measurement.objects
        .select_related(
            "bridge",
            "sensor",
            "sensor__component",
            "experiment",
        )
        .all()
    )

    serializer_class = MeasurementSerializer

    # =========================================================
    # GET /api/v1/measurements/
    #
    # Query Parameter
    # - bridge_id
    # - sensor_id
    # - from
    # - to
    #
    # 예:
    # /measurements/?bridge_id=BOX_01
    # /measurements/?sensor_id=ACC_BOX_01
    # =========================================================
    def get_queryset(self):

        queryset = super().get_queryset()

        bridge_id = self.request.query_params.get("bridge_id")
        sensor_id = self.request.query_params.get("sensor_id")

        from_time = self.request.query_params.get("from")
        to_time = self.request.query_params.get("to")

        # -----------------------------------------------------
        # Bridge 필터
        # -----------------------------------------------------
        if bridge_id:
            queryset = queryset.filter(
                bridge__bridge_id=bridge_id
            )

        # -----------------------------------------------------
        # Sensor 필터
        # -----------------------------------------------------
        if sensor_id:
            queryset = queryset.filter(
                sensor__sensor_id=sensor_id
            )

        # -----------------------------------------------------
        # 시작 시간 필터
        # measured_at >= from
        # -----------------------------------------------------
        if from_time:

            parsed_from = parse_datetime(from_time)

            if parsed_from is None:
                raise ValidationError({
                    "from":
                        "올바른 ISO 8601 날짜/시간 형식을 입력하세요."
                })

            if timezone.is_naive(parsed_from):
                parsed_from = timezone.make_aware(
                    parsed_from
                )

            queryset = queryset.filter(
                measured_at__gte=parsed_from
            )

        # -----------------------------------------------------
        # 종료 시간 필터
        # measured_at <= to
        # -----------------------------------------------------
        if to_time:

            parsed_to = parse_datetime(to_time)

            if parsed_to is None:
                raise ValidationError({
                    "to":
                        "올바른 ISO 8601 날짜/시간 형식을 입력하세요."
                })

            if timezone.is_naive(parsed_to):
                parsed_to = timezone.make_aware(
                    parsed_to
                )

            queryset = queryset.filter(
                measured_at__lte=parsed_to
            )

        # -----------------------------------------------------
        # 최신 측정값부터 반환
        # -----------------------------------------------------
        return queryset.order_by(
            "-measured_at",
            "-sequence",
        )


    # =========================================================
    # POST /api/v1/measurements/batch/
    #
    # 여러 센서 측정값을 한 번에 저장
    # =========================================================
    @action(
        detail=False,
        methods=["post"],
        url_path="batch",
    )
    def batch(self, request):

        # -----------------------------------------------------
        # 1. 요청 데이터 확인
        # -----------------------------------------------------
        bridge_id = request.data.get("bridge_id")
        measurements = request.data.get("measurements")
        experiment_id = request.data.get("experiment_id")

        if not bridge_id:
            return Response(
                {
                    "error": "bridge_id는 필수입니다."
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        if not isinstance(measurements, list) or not measurements:
            return Response(
                {
                    "error": "measurements는 비어 있지 않은 배열이어야 합니다."
                },
                status=status.HTTP_400_BAD_REQUEST,
            )


        # -----------------------------------------------------
        # 2. Bridge 확인
        # -----------------------------------------------------
        try:
            bridge = Bridge.objects.get(
                bridge_id=bridge_id
            )

        except Bridge.DoesNotExist:
            return Response(
                {
                    "error": f"등록되지 않은 Bridge입니다: {bridge_id}"
                },
                status=status.HTTP_404_NOT_FOUND,
            )


        # -----------------------------------------------------
        # 3. Experiment 확인
        # 현재는 없어도 됨
        # -----------------------------------------------------
        experiment = None

        if experiment_id:
            try:
                experiment = Experiment.objects.get(
                    experiment_id=experiment_id,
                    bridge=bridge,
                )

            except Experiment.DoesNotExist:
                return Response(
                    {
                        "error":
                            f"해당 Bridge에 등록되지 않은 Experiment입니다: "
                            f"{experiment_id}"
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )


        # -----------------------------------------------------
        # 4. event_id 검사
        # -----------------------------------------------------
        event_ids = []

        for index, item in enumerate(measurements):

            event_id = item.get("event_id")

            if not event_id:
                return Response(
                    {
                        "error":
                            f"measurements[{index}].event_id가 없습니다."
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            event_ids.append(event_id)


        # -----------------------------------------------------
        # 5. 요청 내부 event_id 중복 검사
        # -----------------------------------------------------
        duplicate_event_ids = {
            event_id
            for event_id in event_ids
            if event_ids.count(event_id) > 1
        }

        if duplicate_event_ids:
            return Response(
                {
                    "error": "요청 데이터 내부에 중복 event_id가 있습니다.",
                    "duplicate_event_ids": list(
                        duplicate_event_ids
                    ),
                },
                status=status.HTTP_400_BAD_REQUEST,
            )


        # -----------------------------------------------------
        # 6. DB에 이미 존재하는 event_id 검사
        # -----------------------------------------------------
        existing_event_ids = list(
            Measurement.objects
            .filter(event_id__in=event_ids)
            .values_list(
                "event_id",
                flat=True,
            )
        )

        if existing_event_ids:
            return Response(
                {
                    "error":
                        "이미 저장된 event_id가 포함되어 있습니다.",
                    "existing_event_ids":
                        existing_event_ids,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )


        # -----------------------------------------------------
        # 7. Sensor 확인
        # -----------------------------------------------------
        sensor_ids = []

        for index, item in enumerate(measurements):

            sensor_id = item.get("sensor_id")

            if not sensor_id:
                return Response(
                    {
                        "error":
                            f"measurements[{index}].sensor_id가 없습니다."
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            sensor_ids.append(sensor_id)


        sensors = {
            sensor.sensor_id: sensor
            for sensor in Sensor.objects.filter(
                bridge=bridge,
                sensor_id__in=sensor_ids,
                is_active=True,
            )
        }


        # 등록되지 않은 Sensor 확인
        missing_sensor_ids = [
            sensor_id
            for sensor_id in sensor_ids
            if sensor_id not in sensors
        ]

        if missing_sensor_ids:
            return Response(
                {
                    "error":
                        "등록되지 않았거나 비활성화된 Sensor가 있습니다.",
                    "sensor_ids":
                        missing_sensor_ids,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )


        # -----------------------------------------------------
        # 8. Serializer용 데이터 생성
        # -----------------------------------------------------
        serializer_data = []

        for item in measurements:

            sensor = sensors[
                item["sensor_id"]
            ]

            serializer_data.append(
                {
                    "event_id":
                        item["event_id"],

                    "bridge":
                        bridge.pk,

                    "sensor":
                        sensor.pk,

                    "experiment":
                        experiment.pk
                        if experiment
                        else None,

                    "measured_at":
                        item.get("measured_at"),

                    "sequence":
                        item.get("sequence"),

                    "value":
                        item.get("value"),

                    # 가속도 센서(X/Y/Z) 값을 빠뜨리지 않고 전달
                    "ax_g":
                        item.get("ax_g"),
                    "ay_g":
                        item.get("ay_g"),
                    "az_g":
                        item.get("az_g"),

                    # unit을 보내지 않으면
                    # Sensor 기본 단위를 사용
                    "unit":
                        item.get("unit")
                        or sensor.default_unit,

                    "quality_status":
                        item.get(
                            "quality_status",
                            "VALID",
                        ),
                }
            )


        # -----------------------------------------------------
        # 9. Serializer 검증
        # -----------------------------------------------------
        serializer = self.get_serializer(
            data=serializer_data,
            many=True,
        )

        serializer.is_valid(
            raise_exception=True
        )


        # -----------------------------------------------------
        # 10. 전체 저장
        #
        # 한 건이라도 실패하면 전체 rollback
        # -----------------------------------------------------
        with transaction.atomic():

            created_measurements = (
                serializer.save()
            )


        # -----------------------------------------------------
        # 11. 저장 결과 반환
        # -----------------------------------------------------
        result_serializer = self.get_serializer(
            created_measurements,
            many=True,
        )

        return Response(
            {
                "message":
                    "측정 데이터 Batch 저장 완료",

                "bridge_id":
                    bridge.bridge_id,

                "created_count":
                    len(created_measurements),

                "measurements":
                    result_serializer.data,
            },
            status=status.HTTP_201_CREATED,
        )


# =========================================================
# 조회 Query Parameter 공통 처리
# =========================================================
def _parse_datetime_param(request, name):
    value = request.query_params.get(name)

    if not value:
        return None

    try:
        parsed = parse_datetime(value)

    except ValueError:
        parsed = None

    if parsed is None:
        raise ValidationError({
            name: "올바른 ISO 8601 날짜/시간 형식을 입력하세요."
        })

    if timezone.is_naive(parsed):
        parsed = timezone.make_aware(parsed)

    return parsed


def _parse_int_param(request, name, default, minimum, maximum):
    value = request.query_params.get(name)

    if value in (None, ""):
        return default

    try:
        parsed = int(value)

    except ValueError:
        raise ValidationError({
            name: "정수를 입력하세요."
        })

    if not minimum <= parsed <= maximum:
        raise ValidationError({
            name: f"{minimum} 이상 {maximum} 이하로 입력하세요."
        })

    return parsed


# =========================================================
# HW 수신 오류 응답
#
# INFREUM HW-BE 통신 연동 명세 v0.1 6절 형식
# {"status":"error","code":"...","detail":"..."}
# =========================================================
def _ingest_error(http_status, code, detail, errors=None, headers=None):
    body = {
        "status": "error",
        "code": code,
        "detail": detail,
    }

    if errors:
        body["errors"] = errors

    return Response(
        body,
        status=http_status,
        headers=headers,
    )


# =========================================================
# HW 구간 집계 계측값
#
# POST /api/v1/measurements/        Pi4 → BE 수신 (장치 Bearer 토큰)
# GET  /api/v1/measurements/        FE·AI① 조회
# GET  /api/v1/measurements/{id}/   단건 조회 (raw_payload 포함)
#
# 측정값은 수정·삭제하지 않는다.
# =========================================================
class DeviceMeasurementViewSet(
    mixins.CreateModelMixin,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    viewsets.GenericViewSet,
):
    queryset = (
        DeviceMeasurement.objects
        .select_related(
            "device",
            "bridge",
        )
        .all()
    )

    serializer_class = DeviceMeasurementSerializer

    # 장치 인증은 create에서 Bearer 토큰으로 직접 처리한다.
    # 전역 TokenAuthentication(Authorization: Token ...)과
    # 전역 권한(쓰기 시 로그인 필요)을 거치지 않는다.
    authentication_classes = []
    permission_classes = [AllowAny]

    DEFAULT_LIMIT = 500
    MAX_LIMIT = 5000

    def get_serializer_class(self):
        if self.action == "retrieve":
            return DeviceMeasurementDetailSerializer

        return DeviceMeasurementSerializer

    # =====================================================
    # GET /api/v1/measurements/
    #
    # Query Parameter (모두 선택, AND 결합)
    # - bridge_id, device_id
    # - from, to : received_at 포함 경계 (ISO 8601)
    # - after_id : 이 id보다 큰 행만, id 오름차순 (AI① 증분 수집)
    # - limit    : 기본 500, 최대 5000
    #
    # after_id가 없으면 최신 수신값부터 반환한다.
    # =====================================================
    def get_queryset(self):

        queryset = super().get_queryset()

        if self.action != "list":
            return queryset

        params = self.request.query_params

        bridge_id = params.get("bridge_id")
        device_id = params.get("device_id")

        if bridge_id:
            queryset = queryset.filter(
                bridge__bridge_id=bridge_id
            )

        if device_id:
            queryset = queryset.filter(
                device__device_id__iexact=device_id
            )

        from_time = _parse_datetime_param(
            self.request,
            "from",
        )

        to_time = _parse_datetime_param(
            self.request,
            "to",
        )

        if from_time:
            queryset = queryset.filter(
                received_at__gte=from_time
            )

        if to_time:
            queryset = queryset.filter(
                received_at__lte=to_time
            )

        after_id = _parse_int_param(
            self.request,
            "after_id",
            default=None,
            minimum=0,
            maximum=2**63 - 1,
        )

        limit = _parse_int_param(
            self.request,
            "limit",
            default=self.DEFAULT_LIMIT,
            minimum=1,
            maximum=self.MAX_LIMIT,
        )

        if after_id is not None:
            queryset = queryset.filter(
                id__gt=after_id
            ).order_by("id")

        else:
            queryset = queryset.order_by(
                "-received_at",
                "-id",
            )

        return queryset[:limit]

    # =====================================================
    # POST /api/v1/measurements/
    #
    # 1초 집계값 1건 수신. 이상 이벤트 즉시 전송에도 사용한다.
    #
    # Authorization: Bearer <장치 토큰>
    #
    # 201 신규 저장
    # 200 같은 event_id + 같은 본문 재전송 (중복 저장 없음)
    # 400 본문 오류 / 401 토큰 없음·불일치 / 403 장치·교량 불일치
    # 409 같은 event_id + 다른 본문
    # =====================================================
    def create(self, request, *args, **kwargs):

        device, error = self._authenticate_device(request)

        if error:
            return error

        payload, error = self._read_json(request)

        if error:
            return error

        cleaned, errors = validate_ingest_payload(payload)

        if errors:
            return _ingest_error(
                status.HTTP_400_BAD_REQUEST,
                "INVALID_PAYLOAD",
                "필드 검증 실패",
                errors=errors,
            )

        error = self._ownership_error(cleaned, device)

        if error:
            return error

        event_id = cleaned["event_id"]
        payload_hash = hash_payload(payload)

        if event_id is not None:
            replay = self._replay_response(
                event_id,
                payload_hash,
            )

            if replay is not None:
                return replay

        # 동시 재전송으로 event_id 고유 제약에 걸리면
        # 먼저 저장된 행 기준으로 다시 판단한다.
        try:
            with transaction.atomic():
                measurement = self._build_row(
                    device,
                    cleaned,
                    payload,
                    payload_hash,
                )
                measurement.save()

        except IntegrityError:
            replay = (
                self._replay_response(event_id, payload_hash)
                if event_id is not None
                else None
            )

            if replay is not None:
                return replay

            raise

        return Response(
            {
                "status": "received",
                "measurement_id": measurement.id,
            },
            status=status.HTTP_201_CREATED,
        )

    # =====================================================
    # POST /api/v1/measurements/batch/
    #
    # Pi4가 로컬에 보관한 1초 집계값 여러 건을 한 요청으로 보낸다.
    # 값을 평균 내지 않고 1초 단위 행을 그대로 저장한다.
    #
    # { "items": [ <단건 POST 본문>, ... ] }
    #
    # - 항목 하나라도 검증·소유권 오류면 400/403, 아무것도 저장하지 않는다.
    # - 이미 저장된 event_id + 같은 본문은 건너뛴다 (재전송).
    # - 이미 저장된 event_id + 다른 본문이 하나라도 있으면 409, 저장 없음.
    # - 나머지는 한 트랜잭션에서 bulk_create로 저장한다.
    #
    # 201 한 건 이상 신규 저장 / 200 전부 이미 저장된 재전송
    # =====================================================
    @action(
        detail=False,
        methods=["post"],
        url_path="batch",
    )
    def batch(self, request):

        device, error = self._authenticate_device(request)

        if error:
            return error

        payload, error = self._read_json(request)

        if error:
            return error

        items, errors = validate_batch_payload(
            payload,
            settings.DEVICE_BATCH_MAX_ITEMS,
        )

        if errors:
            return _ingest_error(
                status.HTTP_400_BAD_REQUEST,
                "INVALID_PAYLOAD",
                "필드 검증 실패",
                errors=errors,
            )

        for index, (cleaned, _) in enumerate(items):

            error = self._ownership_error(
                cleaned,
                device,
                prefix=f"items[{index}].",
            )

            if error:
                return error

        rows = [
            (cleaned, item, hash_payload(item))
            for cleaned, item in items
        ]

        # 동시 재전송으로 고유 제약에 걸리면 전체를 롤백하고
        # 한 번 더 기존 행 기준으로 판단한다.
        for attempt in range(2):
            try:
                return self._save_batch(device, rows)

            except IntegrityError:
                if attempt:
                    raise

    def _save_batch(self, device, rows):

        event_ids = [
            cleaned["event_id"]
            for cleaned, _, _ in rows
            if cleaned["event_id"] is not None
        ]

        existing = dict(
            DeviceMeasurement.objects
            .filter(event_id__in=event_ids)
            .values_list("event_id", "payload_hash")
        )

        conflicts = [
            str(cleaned["event_id"])
            for cleaned, _, payload_hash in rows
            if cleaned["event_id"] in existing
            and existing[cleaned["event_id"]] != payload_hash
        ]

        if conflicts:
            return _ingest_error(
                status.HTTP_409_CONFLICT,
                "EVENT_CONFLICT",
                "같은 event_id로 다른 본문이 이미 저장되어 있습니다.",
                errors={"event_ids": conflicts},
            )

        new_rows = [
            self._build_row(device, cleaned, item, payload_hash)
            for cleaned, item, payload_hash in rows
            if cleaned["event_id"] not in existing
        ]

        with transaction.atomic():
            DeviceMeasurement.objects.bulk_create(new_rows)

        created_count = len(new_rows)

        return Response(
            {
                "status": "received",
                "received_count": len(rows),
                "created_count": created_count,
                "duplicate_count": len(rows) - created_count,
            },
            status=(
                status.HTTP_201_CREATED
                if created_count
                else status.HTTP_200_OK
            ),
        )

    # =====================================================
    # 수신 공통 처리
    # =====================================================
    def _authenticate_device(self, request):

        token = extract_bearer_token(request)

        if token is None:
            return None, _ingest_error(
                status.HTTP_401_UNAUTHORIZED,
                "UNAUTHORIZED",
                "Authorization: Bearer <장치 토큰> 헤더가 필요합니다.",
                headers={"WWW-Authenticate": "Bearer"},
            )

        device = (
            Device.objects
            .select_related("bridge")
            .filter(
                token_hash=hash_device_token(token)
            )
            .first()
        )

        if device is None:
            return None, _ingest_error(
                status.HTTP_401_UNAUTHORIZED,
                "INVALID_TOKEN",
                "등록되지 않은 장치 토큰입니다.",
                headers={"WWW-Authenticate": "Bearer"},
            )

        if not device.is_active:
            return None, _ingest_error(
                status.HTTP_403_FORBIDDEN,
                "DEVICE_INACTIVE",
                "비활성화된 장치입니다.",
            )

        return device, None

    def _read_json(self, request):
        try:
            return request.data, None

        except ParseError:
            return None, _ingest_error(
                status.HTTP_400_BAD_REQUEST,
                "INVALID_JSON",
                "JSON 본문을 해석할 수 없습니다.",
            )

    def _ownership_error(self, cleaned, device, prefix=""):

        if cleaned["device_id"].upper() != device.device_id.upper():
            return _ingest_error(
                status.HTTP_403_FORBIDDEN,
                "DEVICE_MISMATCH",
                f"토큰의 장치와 {prefix}measurement.device_id가 다릅니다.",
            )

        if cleaned["bridge_id"] != device.bridge.bridge_id:
            return _ingest_error(
                status.HTTP_403_FORBIDDEN,
                "BRIDGE_MISMATCH",
                f"장치에 등록된 교량과 {prefix}measurement.bridge_id가 다릅니다.",
            )

        return None

    def _build_row(self, device, cleaned, payload, payload_hash):
        return DeviceMeasurement(
            event_id=cleaned["event_id"],
            device=device,
            bridge=device.bridge,
            received_at=cleaned["received_at"],
            measured_at=cleaned["measured_at"],
            uptime_ms=cleaned["uptime_ms"],
            x_g=cleaned["x_g"],
            y_g=cleaned["y_g"],
            z_g=cleaned["z_g"],
            temperature_c=cleaned["temperature_c"],
            temperature_valid=cleaned["temperature_valid"],
            vibration_rms_g=cleaned["vibration_rms_g"],
            delta_peak_g=cleaned["delta_peak_g"],
            sampling_hz=cleaned["sampling_hz"],
            samples=cleaned["samples"],
            clips=cleaned["clips"],
            missed=cleaned["missed"],
            raw_payload=payload,
            payload_hash=payload_hash,
        )

    def _replay_response(self, event_id, payload_hash):
        existing = (
            DeviceMeasurement.objects
            .filter(event_id=event_id)
            .first()
        )

        if existing is None:
            return None

        if existing.payload_hash != payload_hash:
            return _ingest_error(
                status.HTTP_409_CONFLICT,
                "EVENT_CONFLICT",
                "같은 event_id로 다른 본문이 이미 저장되어 있습니다.",
            )

        return Response(
            {
                "status": "received",
                "measurement_id": existing.id,
                "duplicate": True,
            },
            status=status.HTTP_200_OK,
        )


# =========================================================
# HW 장치와 연결 상태
#
# GET /api/v1/devices/?bridge_id=
# GET /api/v1/devices/{id}/
#
# 장치 등록과 토큰 발급은 관리 명령으로만 한다.
#   python manage.py register_device --help
# =========================================================
class DeviceViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = (
        Device.objects
        .select_related("bridge")
        .all()
    )

    serializer_class = DeviceSerializer

    def get_queryset(self):
        queryset = super().get_queryset()

        bridge_id = self.request.query_params.get("bridge_id")

        if bridge_id:
            queryset = queryset.filter(
                bridge__bridge_id=bridge_id
            )

        return queryset

    def get_serializer_context(self):
        context = super().get_serializer_context()

        context["now"] = timezone.now()

        context["stale_after_seconds"] = _parse_int_param(
            self.request,
            "stale_after",
            default=settings.DEVICE_STALE_AFTER_SECONDS,
            minimum=1,
            maximum=86400,
        )

        return context


# =========================================================
# 분석 Window
# =========================================================
class AnalysisWindowViewSet(viewsets.ModelViewSet):
    queryset = AnalysisWindow.objects.all()
    serializer_class = AnalysisWindowSerializer


# =========================================================
# AI① 이상징후 탐지 결과
# =========================================================
class AnomalyResultViewSet(viewsets.ModelViewSet):
    queryset = AnomalyResult.objects.all()
    serializer_class = AnomalyResultSerializer


# =========================================================
# AI② 위험도 분석 결과
# =========================================================
class RiskResultViewSet(viewsets.ModelViewSet):
    queryset = RiskResult.objects.all()
    serializer_class = RiskResultSerializer


# =========================================================
# AI② 구조 상태 분석 결과
#
# GET
# /api/v1/ai2-analysis-results/
#
# POST
# /api/v1/ai2-analysis-results/ingest/
#
# AI② → Django Backend → DB → Frontend
#
# 주의:
# - damage_class는 구조 상태 분류 결과
# - risk_score / risk_level이 NULL이어도 정상
# - Backend에서 임의로 위험도를 생성하지 않음
# - AI② 원본 payload 전체를 raw_payload에 보존
# =========================================================
class AI2AnalysisResultViewSet(viewsets.ReadOnlyModelViewSet):

    queryset = (
        AI2AnalysisResult.objects
        .select_related(
            "window",
            "window__bridge",
        )
        .all()
    )

    serializer_class = AI2AnalysisResultSerializer

    # =====================================================
    # GET /api/v1/ai2-analysis-results/
    #
    # Query Parameter
    # - bridge_id
    # - window_id
    # - experiment_id
    # - damage_class
    # - processing_status
    # =====================================================
    def get_queryset(self):

        queryset = super().get_queryset()

        bridge_id = self.request.query_params.get(
            "bridge_id"
        )

        window_id = self.request.query_params.get(
            "window_id"
        )

        experiment_id = self.request.query_params.get(
            "experiment_id"
        )

        damage_class = self.request.query_params.get(
            "damage_class"
        )

        processing_status = self.request.query_params.get(
            "processing_status"
        )

        if bridge_id:
            queryset = queryset.filter(
                window__bridge__bridge_id=bridge_id
            )

        if window_id:
            queryset = queryset.filter(
                source_window_id=window_id
            )

        if experiment_id:
            queryset = queryset.filter(
                experiment_id=experiment_id
            )

        if damage_class:
            queryset = queryset.filter(
                damage_class=damage_class
            )

        if processing_status:
            queryset = queryset.filter(
                processing_status=processing_status
            )

        return queryset.order_by(
            "-backend_received_at",
            "-id",
        )

    # =====================================================
    # POST /api/v1/ai2-analysis-results/ingest/
    #
    # AI② 분석 결과 수신
    # =====================================================
    @action(
        detail=False,
        methods=["post"],
        url_path="ingest",
    )
    def ingest(self, request):

        # -------------------------------------------------
        # 1. AI② Payload 검증
        # -------------------------------------------------
        ingest_serializer = (
            AI2AnalysisResultIngestSerializer(
                data=request.data
            )
        )

        ingest_serializer.is_valid(
            raise_exception=True
        )

        data = ingest_serializer.validated_data

        # -------------------------------------------------
        # 2. HTTP 재전송 Idempotency 확인
        #
        # 주의:
        # AI②가 판단한 DUPLICATE / WINDOW_CONFLICT와
        # Backend HTTP 재전송은 서로 다른 개념이다.
        #
        # 같은 message_id + 완전히 같은 payload인 경우만
        # 동일 HTTP 요청의 재전송으로 판단한다.
        # -------------------------------------------------
        message_id = data.get("message_id")

        if message_id:

            existing_results = (
                AI2AnalysisResult.objects
                .select_related(
                    "window",
                    "window__bridge",
                )
                .filter(
                    message_id=message_id
                )
                .order_by("-id")
            )

            for existing in existing_results:

                if existing.raw_payload == request.data:
                    return Response(
                        {
                            "message":
                                "동일한 AI② HTTP 요청이 이미 처리되었습니다.",

                            # AI②의 duplicate 필드와 구분
                            "ingest_duplicate": True,

                            "matched_window":
                                existing.window is not None,

                            "result":
                                AI2AnalysisResultSerializer(
                                    existing
                                ).data,
                        },
                        status=status.HTTP_200_OK,
                    )


        # -------------------------------------------------
        # 3. AI② 원본 window_id
        #
        # 오류 결과에서는 window_id가 NULL일 수 있다.
        # -------------------------------------------------
        source_window_id = data.get("window_id")


        # -------------------------------------------------
        # 4. Backend AnalysisWindow 연결 시도
        #
        # window_id가 NULL이면 연결을 시도하지 않는다.
        # 등록된 AnalysisWindow가 없어도
        # AI② 결과 자체는 DB에 보존한다.
        # -------------------------------------------------
        window = None

        if source_window_id:
            window = (
                AnalysisWindow.objects
                .select_related("bridge")
                .filter(
                    window_id=source_window_id
                )
                .first()
            )


        # -------------------------------------------------
        # 5. AI② 결과 저장
        #
        # risk_score / risk_level은 전달된 값을 그대로
        # 저장하며 NULL을 임의 값으로 변경하지 않는다.
        # -------------------------------------------------
        with transaction.atomic():

            result = AI2AnalysisResult.objects.create(

                schema_version=data[
                    "schema_version"
                ],

                bridge_type=data.get(
                    "bridge_type"
                ),

                experiment_id=data.get(
                    "experiment_id"
                ),

                window=window,

                source_window_id=(
                    source_window_id
                ),

                source_timestamp=data.get(
                    "timestamp"
                ),

                event_time=data.get(
                    "event_time"
                ),

                message_id=data.get(
                    "message_id"
                ),

                damage_class=data.get(
                    "damage_class"
                ),

                damage_probabilities=data.get(
                    "damage_probabilities"
                ),

                risk_score=data.get(
                    "risk_score"
                ),

                risk_level=data.get(
                    "risk_level"
                ),

                risk_status=data[
                    "risk_status"
                ],

                data_quality=data.get(
                    "data_quality",
                    {},
                ),

                evidence=data.get(
                    "evidence",
                    {},
                ),

                processing_status=data[
                    "processing_status"
                ],

                duplicate=data.get(
                    "duplicate",
                    False,
                ),

                out_of_order=data.get(
                    "out_of_order",
                    False,
                ),

                ai2_received_at=data.get(
                    "received_at"
                ),

                ai1_status=data.get(
                    "ai1_status"
                ),

                backend_received_at=(
                    timezone.now()
                ),

                # AI②가 실제로 전송한 JSON 전체 보존
                raw_payload=request.data,
            )

        # -------------------------------------------------
        # 6. Frontend 조회 형식으로 응답
        # -------------------------------------------------
        result_serializer = (
            AI2AnalysisResultSerializer(
                result
            )
        )

        return Response(
            {
                "message":
                    "AI② 분석 결과가 저장되었습니다.",

                "matched_window":
                    window is not None,

                "result":
                    result_serializer.data,
            },
            status=status.HTTP_201_CREATED,
        )


# =========================================================
# 위험 알림
#
# 알림은 BE가 분석 결과로 만든다. API로 생성·수정·삭제하지 않고
# 조회와 읽음·처리 상태 변경 동작(read, read-all, status)만 연다.
# =========================================================
class AlertViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    viewsets.GenericViewSet,
):
    queryset = (
        Alert.objects
        .select_related(
            "bridge",
            "risk_result",
            "impact_event",
        )
        .all()
    )

    serializer_class = AlertSerializer

    def get_queryset(self):
        queryset = super().get_queryset()

        bridge_id = self.request.query_params.get(
            "bridge_id"
        )
        status_value = self.request.query_params.get(
            "status"
        )
        risk_level = self.request.query_params.get(
            "risk_level"
        )
        is_read = self.request.query_params.get(
            "is_read"
        )

        if bridge_id:
            queryset = queryset.filter(
                bridge__bridge_id=bridge_id
            )

        if status_value:
            queryset = queryset.filter(
                status=status_value
            )

        if risk_level:
            queryset = queryset.filter(
                risk_level=risk_level
            )

        if is_read is not None:
            if is_read.lower() == "true":
                queryset = queryset.filter(
                    is_read=True
                )

            elif is_read.lower() == "false":
                queryset = queryset.filter(
                    is_read=False
                )

        # after_id: 이 id보다 큰 알림만 id 오름차순으로 (새 알림만 이어 받기)
        after_id = _parse_int_param(
            self.request,
            "after_id",
            default=None,
            minimum=0,
            maximum=2**63 - 1,
        )

        if after_id is not None:
            return queryset.filter(
                id__gt=after_id
            ).order_by("id")

        return queryset.order_by(
            "-occurred_at",
            "-id",
        )

    # =====================================================
    # GET /api/v1/alerts/summary/
    # 알림 개수 요약
    # =====================================================
    @action(
        detail=False,
        methods=["get"],
        url_path="summary",
    )
    def summary(self, request):
        queryset = self.get_queryset()

        return Response({
            "total_count":
                queryset.count(),

            "unread_count":
                queryset.filter(
                    is_read=False
                ).count(),

            "unconfirmed_count":
                queryset.filter(
                    status=AlertStatus.UNCONFIRMED
                ).count(),

            "inspecting_count":
                queryset.filter(
                    status=AlertStatus.INSPECTING
                ).count(),
        })

    # =====================================================
    # POST /api/v1/alerts/{id}/read/
    # 알림 하나 읽음 처리
    # =====================================================
    @action(
        detail=True,
        methods=["post"],
        url_path="read",
    )
    def mark_read(self, request, pk=None):
        alert = self.get_object()

        if not alert.is_read:
            alert.is_read = True
            alert.read_at = timezone.now()

            alert.save(
                update_fields=[
                    "is_read",
                    "read_at",
                ]
            )

        return Response(
            self.get_serializer(alert).data
        )

    # =====================================================
    # POST /api/v1/alerts/read-all/
    # 모두 읽음
    # =====================================================
    @action(
        detail=False,
        methods=["post"],
        url_path="read-all",
    )
    def read_all(self, request):
        queryset = self.get_queryset().filter(
            is_read=False
        )

        updated_count = queryset.update(
            is_read=True,
            read_at=timezone.now(),
        )

        return Response({
            "message": "모든 알림을 읽음 처리했습니다.",
            "updated_count": updated_count,
        })

    # =====================================================
    # POST /api/v1/alerts/1/status/
    # 확인/점검/해결
    # =====================================================
    @action(
        detail=True,
        methods=["post"],
        url_path="status",
    )
    def change_status(self, request, pk=None):
        alert = self.get_object()

        new_status = request.data.get(
            "status"
        )

        note = request.data.get(
            "note",
            "",
        )

        valid_statuses = {
            value
            for value, _
            in AlertStatus.choices
        }

        if new_status not in valid_statuses:
            return Response(
                {
                    "error":
                        "올바르지 않은 알림 상태입니다."
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        old_status = alert.status

        if old_status == new_status:
            return Response(
                self.get_serializer(alert).data
            )

        with transaction.atomic():

            alert.status = new_status

            if new_status == AlertStatus.RESOLVED:
                alert.resolved_at = timezone.now()

            alert.save(
                update_fields=[
                    "status",
                    "resolved_at",
                ]
            )

            AlertStatusHistory.objects.create(
                alert=alert,
                from_status=old_status,
                to_status=new_status,
                changed_by=(
                    request.user
                    if request.user.is_authenticated
                    else None
                ),
                note=note,
            )

        return Response(
            self.get_serializer(alert).data
        )

# =========================================================
# 알림 처리상태 이력
# =========================================================
class AlertStatusHistoryViewSet(
    viewsets.ReadOnlyModelViewSet
):
    queryset = (
        AlertStatusHistory.objects
        .select_related(
            "alert",
            "alert__bridge",
            "changed_by",
        )
        .all()
    )

    serializer_class = (
        AlertStatusHistorySerializer
    )

    def get_queryset(self):
        queryset = super().get_queryset()

        bridge_id = self.request.query_params.get(
            "bridge_id"
        )

        alert_id = self.request.query_params.get(
            "alert_id"
        )

        if bridge_id:
            queryset = queryset.filter(
                alert__bridge__bridge_id=
                    bridge_id
            )

        if alert_id:
            queryset = queryset.filter(
                alert__alert_id=alert_id
            )

        return queryset.order_by(
            "-changed_at"
        )


# =========================================================
# 운영 로그
# =========================================================
class OperationLogViewSet(viewsets.ModelViewSet):
    queryset = OperationLog.objects.all()
    serializer_class = OperationLogSerializer