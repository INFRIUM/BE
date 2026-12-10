# myapp/impact_views.py
#
# AI② 계약 v2: 충격 이상 이벤트 수신·조회, 교량별 AI 상태
#
# POST /api/v1/ai2-hw-grades/ingest/                       AI② → BE (서비스 Bearer 토큰)
# GET  /api/v1/impact-events/                              이벤트 목록 (demo 기본 제외)
# GET  /api/v1/impact-events/{impact_event_id}/            단건 + 충격 전후 수집 상태
# GET  /api/v1/impact-events/{impact_event_id}/measurements/  충격 전후 1초 기록
# GET  /api/v1/bridge-ai-status/                           교량별 AI 상태·마지막 판정
#
# 기준: INFRIUM/AI-2#27 AI② 수정안(7555347539), BE 회신(7555775253)

from datetime import timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Max
from django.db.models.functions import Coalesce
from django.utils import timezone

from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ParseError, ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from .ai2_ingest import AI_STATUS, GRADE_EVENT, validate_ai2_message
from .device_ingest import extract_bearer_token, hash_device_token, hash_payload
from .models import (
    Alert,
    Bridge,
    BridgeAIState,
    DeviceMeasurement,
    DisplayMode,
    ExpertModel,
    ImpactEvent,
    ModelEvaluation,
    ServiceToken,
)
from .serializers import (
    BridgeAIStateSerializer,
    DeviceMeasurementSerializer,
    ExpertModelSerializer,
    ImpactEventDetailSerializer,
    ImpactEventSerializer,
    ModelEvaluationSerializer,
)
from .views import _ingest_error, _parse_datetime_param, _parse_int_param


ALERT_LEVELS = ("WARNING", "DANGER")


class _Conflict(Exception):
    def __init__(self, impact_event_ids):
        self.impact_event_ids = impact_event_ids


# =========================================================
# 교량 식별
#
# - demo: AI2_DEMO_BRIDGES의 시연 전용 교량 (없으면 만든다)
# - 실측: 메시지의 bridge_id → 없으면 AI2_BRIDGE_ID_MAP[bridge]
# =========================================================
def _resolve_bridge(source_bridge, bridge_id, demo):
    if demo:
        entry = settings.AI2_DEMO_BRIDGES.get(source_bridge.upper())

        if entry is None:
            return None, (
                "합성 시연 교량은 "
                f"{'/'.join(settings.AI2_DEMO_BRIDGES)} 중 하나여야 합니다."
            )

        demo_bridge_id, bridge_type = entry
        bridge, _ = Bridge.objects.get_or_create(
            bridge_id=demo_bridge_id,
            defaults={
                "bridge_type": bridge_type,
                "name": f"합성 시연 {source_bridge.upper()}",
                "description": "AI② 합성 시연 결과 전용 (실측 아님)",
            },
        )
        return bridge, None

    target = bridge_id or settings.AI2_BRIDGE_ID_MAP.get(source_bridge.upper())

    if not target:
        return None, (
            "실측 메시지에는 BE bridge_id가 필요합니다 "
            f"(bridge={source_bridge}에 대한 대응표 없음)."
        )

    bridge = Bridge.objects.filter(bridge_id=target).first()

    if bridge is None:
        return None, f"등록되지 않은 bridge_id입니다: {target}"

    return bridge, None


def _authenticate_service(request):
    token = extract_bearer_token(request)

    if token is None:
        return _ingest_error(
            status.HTTP_401_UNAUTHORIZED,
            "UNAUTHORIZED",
            "Authorization: Bearer <서비스 토큰> 헤더가 필요합니다.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    service = ServiceToken.objects.filter(
        token_hash=hash_device_token(token),
        is_active=True,
    ).first()

    if service is None:
        return _ingest_error(
            status.HTTP_401_UNAUTHORIZED,
            "INVALID_TOKEN",
            "등록되지 않았거나 비활성화된 서비스 토큰입니다.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return None


# =========================================================
# POST /api/v1/ai2-hw-grades/ingest/
# =========================================================
class AI2HwGradeIngestView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):
        error = _authenticate_service(request)

        if error:
            return error

        try:
            data = request.data
        except ParseError:
            return _ingest_error(
                status.HTTP_400_BAD_REQUEST,
                "INVALID_JSON",
                "JSON 본문을 해석할 수 없습니다.",
            )

        return self.handle_message(data)

    # -----------------------------------------------------
    # 인증 이후 처리 (시험 이벤트 명령도 같은 경로를 쓴다)
    # -----------------------------------------------------
    def handle_message(self, data):
        message, errors = validate_ai2_message(
            data,
            settings.AI2_INGEST_MAX_EVENTS,
        )

        if errors:
            return _ingest_error(
                status.HTTP_400_BAD_REQUEST,
                "VALIDATION_ERROR",
                "요청 본문이 계약과 맞지 않습니다.",
                errors=errors,
            )

        # 교량 식별 (메시지 전체를 먼저 확인하고 저장)
        bridge_errors = {}
        bridges = []

        for i, entry in enumerate(message["bridges"]):
            bridge, error = _resolve_bridge(
                entry["bridge"], entry["bridge_id"], message["demo"]
            )
            if error:
                bridge_errors[f"bridges[{i}].bridge_id"] = error
            bridges.append((bridge, entry))

        events = []

        for i, (event, item) in enumerate(message["events"]):
            bridge, error = _resolve_bridge(
                event["bridge"], event["bridge_id"], message["demo"]
            )
            if error:
                bridge_errors[f"events[{i}].bridge_id"] = error
            events.append((bridge, event, item))

        if bridge_errors:
            return _ingest_error(
                status.HTTP_400_BAD_REQUEST,
                "UNKNOWN_BRIDGE",
                "교량을 식별할 수 없습니다.",
                errors=bridge_errors,
            )

        if message["message_type"] == AI_STATUS:
            return self._save_status(bridges)

        # 동시 재전송으로 고유 키 충돌이 나면 한 번 다시 판단한다.
        for attempt in range(2):
            try:
                return self._save_events(message, data, bridges, events)

            except _Conflict as conflict:
                return _ingest_error(
                    status.HTTP_409_CONFLICT,
                    "EVENT_CONFLICT",
                    "같은 impact_event_id에 다른 내용이 이미 저장되어 있습니다.",
                    errors={"impact_event_ids": conflict.impact_event_ids},
                )

            except IntegrityError:
                if attempt == 1:
                    raise

    # -----------------------------------------------------
    # AI_STATUS: 교량별 ai_status_at·ai1_state만 갱신 (기록을 쌓지 않음)
    # -----------------------------------------------------
    def _save_status(self, bridges):
        updated = 0

        with transaction.atomic():
            for bridge, entry in bridges:
                state, _ = (
                    BridgeAIState.objects
                    .select_for_update()
                    .get_or_create(bridge=bridge)
                )

                # 늦게 도착한 상태로 되돌리지 않는다.
                if (
                    state.ai_status_at is not None
                    and entry["ai_status_at"] <= state.ai_status_at
                ):
                    continue

                state.ai_status_at = entry["ai_status_at"]
                state.ai1_state = entry["ai1_state"]
                state.save(update_fields=["ai_status_at", "ai1_state", "updated_at"])
                updated += 1

        return Response(
            {
                "status": "received",
                "message_type": AI_STATUS,
                "received_count": len(bridges),
                "updated_count": updated,
            },
            status=status.HTTP_200_OK,
        )

    # -----------------------------------------------------
    # GRADE_EVENT: 이벤트 저장, 교량 표시 상태·마지막 판정 갱신, 알림 생성
    # -----------------------------------------------------
    def _save_events(self, message, data, bridges, events):
        hashes = {
            event["impact_event_id"]: hash_payload(item)
            for _, event, item in events
        }

        with transaction.atomic():
            existing = {
                row.impact_event_id: row.payload_hash
                for row in ImpactEvent.objects.filter(
                    impact_event_id__in=list(hashes)
                )
            }

            conflicts = [
                str(key)
                for key, stored in existing.items()
                if stored != hashes[key]
            ]

            if conflicts:
                raise _Conflict(sorted(conflicts))

            # 교량 표시 상태 (bridges[]의 display·models)
            states = {}
            display_by_bridge = {}

            for bridge, entry in bridges:
                state = self._state(states, bridge)

                if entry["display_mode"]:
                    state.display_mode = entry["display_mode"]
                    state.display_text = entry["display_text"]
                    display_by_bridge[bridge.pk] = entry["display_mode"]

                if entry["models"] is not None:
                    state.models_state = entry["models"]

            created = []

            for bridge, event, item in events:
                if event["impact_event_id"] in existing:
                    continue

                state = self._state(states, bridge)
                display_mode = (
                    display_by_bridge.get(bridge.pk)
                    or state.display_mode
                    or (DisplayMode.DEMO if message["demo"] else DisplayMode.HOLD)
                )

                created.append(
                    ImpactEvent.objects.create(
                        impact_event_id=event["impact_event_id"],
                        bridge=bridge,
                        source_bridge=event["bridge"],
                        demo=message["demo"],
                        ai1_model=event["ai1_model"],
                        ai1_model_version=event["ai1_model_version"],
                        impact_at=event["impact_at"],
                        judged_at=event["judged_at"],
                        graded_at=event["graded_at"],
                        score_ratio=event["score_ratio"],
                        risk_score=event["risk_score"],
                        risk_level=event["risk_level"],
                        risk_level_ko=event["risk_level_ko"],
                        hold_code=event["hold_code"],
                        hold_reason=event["hold_reason"],
                        hold_text=event["hold_text"],
                        reason=event["reason"],
                        display_mode=display_mode,
                        indicators=event["indicators"],
                        schema_version=message["schema_version"],
                        raw_payload=data,
                        payload_hash=hashes[event["impact_event_id"]],
                    )
                )

            # 마지막 판정: 도착 순서가 아니라 impact_at이 더 늦을 때만 바꾼다.
            for event in created:
                state = self._state(states, event.bridge)
                latest = state.latest_event

                if latest is None or event.impact_at > latest.impact_at:
                    state.latest_event = event

            for state in states.values():
                state.save()

            # 알림: 실측 + 등급 표시(검증 완료) + 경고·위험 (안 A)
            alerts = [
                Alert.objects.create(
                    bridge=event.bridge,
                    impact_event=event,
                    risk_level=event.risk_level,
                    recommendation=event.reason,
                )
                for event in created
                if not event.demo
                and event.display_mode == DisplayMode.GRADE
                and event.risk_level in ALERT_LEVELS
            ]

        return Response(
            {
                "status": "received",
                "message_type": GRADE_EVENT,
                "received_count": len(events),
                "created_count": len(created),
                "duplicate_count": len(events) - len(created),
                "duplicate": not created,
                "alert_count": len(alerts),
            },
            status=(
                status.HTTP_201_CREATED if created else status.HTTP_200_OK
            ),
        )

    def _state(self, states, bridge):
        if bridge.pk not in states:
            states[bridge.pk], _ = (
                BridgeAIState.objects
                .select_for_update()
                .select_related("latest_event")
                .get_or_create(bridge=bridge)
            )
        return states[bridge.pk]


# =========================================================
# 충격 전후 1초 기록 범위와 수집 상태
#
# 시간 기준: measured_at(계측 구간 종료)이 있으면 그것, 없으면 received_at.
# 기록은 조회할 때마다 시간 범위로 찾으므로 늦게 도착한 기록도 포함된다.
#
# collection_status
# - COLLECTING: 구간 끝(impact_at + N분) 이후 기록이 아직 없음
# - COMPLETE: 구간 끝 이후 기록이 도착함
# - INCOMPLETE: 구간 끝 + 대기 시간이 지나도 COMPLETE가 아님
# - NOT_APPLICABLE: 합성 시연 (실측 기록 없음)
# =========================================================
def _measurement_queryset(bridge):
    return (
        DeviceMeasurement.objects
        .filter(bridge=bridge)
        .select_related("device", "bridge")
        .annotate(time_basis=Coalesce("measured_at", "received_at"))
    )


def impact_window(event):
    span = timedelta(minutes=settings.IMPACT_CONTEXT_MINUTES)
    return event.impact_at - span, event.impact_at + span


def impact_context(event, now=None):
    now = now or timezone.now()
    window_from, window_to = impact_window(event)

    context = {
        "window_from": window_from,
        "window_to": window_to,
        "time_basis": "measured_at, 없으면 received_at",
        "received_rows": 0,
        "collection_status": "NOT_APPLICABLE",
    }

    if event.demo:
        return context

    rows = _measurement_queryset(event.bridge)

    context["received_rows"] = rows.filter(
        time_basis__gte=window_from,
        time_basis__lte=window_to,
    ).count()

    latest = rows.aggregate(latest=Max("time_basis"))["latest"]
    grace = timedelta(minutes=settings.IMPACT_COLLECTION_GRACE_MINUTES)

    if latest is not None and latest >= window_to:
        context["collection_status"] = "COMPLETE"
    elif now >= window_to + grace:
        context["collection_status"] = "INCOMPLETE"
    else:
        context["collection_status"] = "COLLECTING"

    return context


# =========================================================
# GET /api/v1/impact-events/
# =========================================================
def _demo_filter(request, queryset, field="demo"):
    """demo: 기본 false(실측만), true(시연만), all(전체)."""

    value = (request.query_params.get("demo") or "false").lower()

    if value == "all":
        return queryset

    if value not in ("true", "false"):
        raise ValidationError({"demo": "true, false, all 중 하나여야 합니다."})

    return queryset.filter(**{field: value == "true"})


class ImpactEventViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = ImpactEvent.objects.select_related("bridge", "alert")
    lookup_field = "impact_event_id"

    DEFAULT_LIMIT = 200
    MAX_LIMIT = 1000

    def get_serializer_class(self):
        if self.action == "retrieve":
            return ImpactEventDetailSerializer
        return ImpactEventSerializer

    def get_queryset(self):
        queryset = super().get_queryset()

        if self.action != "list":
            return queryset

        queryset = _demo_filter(self.request, queryset)

        bridge_id = self.request.query_params.get("bridge_id")
        risk_level = self.request.query_params.get("risk_level")

        if bridge_id:
            queryset = queryset.filter(bridge__bridge_id=bridge_id)

        if risk_level:
            queryset = queryset.filter(risk_level=risk_level)

        from_time = _parse_datetime_param(self.request, "from")
        to_time = _parse_datetime_param(self.request, "to")

        if from_time:
            queryset = queryset.filter(impact_at__gte=from_time)

        if to_time:
            queryset = queryset.filter(impact_at__lte=to_time)

        after_id = _parse_int_param(
            self.request, "after_id", default=None, minimum=0, maximum=2**63 - 1
        )
        limit = _parse_int_param(
            self.request, "limit",
            default=self.DEFAULT_LIMIT, minimum=1, maximum=self.MAX_LIMIT,
        )

        if after_id is not None:
            queryset = queryset.filter(id__gt=after_id).order_by("id")
        else:
            queryset = queryset.order_by("-impact_at", "-id")

        return queryset[:limit]

    def retrieve(self, request, *args, **kwargs):
        event = self.get_object()
        serializer = self.get_serializer(
            event,
            context={
                **self.get_serializer_context(),
                "impact_context": impact_context(event),
            },
        )
        return Response(serializer.data)

    @action(detail=True, methods=["get"], url_path="measurements")
    def measurements(self, request, impact_event_id=None):
        event = self.get_object()

        if event.demo:
            return Response([])

        window_from, window_to = impact_window(event)

        rows = (
            _measurement_queryset(event.bridge)
            .filter(time_basis__gte=window_from, time_basis__lte=window_to)
            .order_by("time_basis", "id")
        )

        return Response(DeviceMeasurementSerializer(rows, many=True).data)


# =========================================================
# GET /api/v1/bridge-ai-status/
# =========================================================
class BridgeAIStatusViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    queryset = BridgeAIState.objects.select_related("bridge", "latest_event")
    serializer_class = BridgeAIStateSerializer

    def get_queryset(self):
        queryset = super().get_queryset()

        demo_ids = [entry[0] for entry in settings.AI2_DEMO_BRIDGES.values()]
        value = (self.request.query_params.get("demo") or "false").lower()

        if value == "false":
            queryset = queryset.exclude(bridge__bridge_id__in=demo_ids)
        elif value == "true":
            queryset = queryset.filter(bridge__bridge_id__in=demo_ids)
        elif value != "all":
            raise ValidationError({"demo": "true, false, all 중 하나여야 합니다."})

        bridge_id = self.request.query_params.get("bridge_id")

        if bridge_id:
            queryset = queryset.filter(bridge__bridge_id=bridge_id)

        return queryset.order_by("bridge__bridge_id")

    def get_serializer_context(self):
        context = super().get_serializer_context()
        context["now"] = timezone.now()
        context["stale_after"] = _parse_int_param(
            self.request,
            "stale_after",
            default=settings.AI_STATUS_STALE_AFTER_SECONDS,
            minimum=1,
            maximum=86400,
        )
        return context


# =========================================================
# 전문 모델 관리 (조회 전용, 등록은 관리자·seed_expert_models)
# =========================================================
class ExpertModelViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = ExpertModel.objects.prefetch_related("assignments__bridge")
    serializer_class = ExpertModelSerializer
    lookup_field = "model_id"

    def get_queryset(self):
        queryset = super().get_queryset()

        status_value = self.request.query_params.get("status")
        bridge_type = self.request.query_params.get("bridge_type")

        if status_value:
            queryset = queryset.filter(status=status_value)

        if bridge_type:
            queryset = queryset.filter(target_bridge_type=bridge_type)

        return queryset.order_by("model_id")


class ModelEvaluationViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = ModelEvaluation.objects.select_related(
        "bridge", "bridge__ai_state", "recommended_model"
    )
    serializer_class = ModelEvaluationSerializer

    def get_queryset(self):
        # 최신순: AI 판단 시각(evaluated_at), 없으면 등록 시각(created_at).
        queryset = super().get_queryset().annotate(
            sort_at=Coalesce("evaluated_at", "created_at")
        )

        bridge_id = self.request.query_params.get("bridge_id")

        if bridge_id:
            queryset = queryset.filter(bridge__bridge_id=bridge_id)

        return queryset.order_by("-sort_at", "-id")
