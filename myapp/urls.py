# myapp/urls.py

from django.urls import path
from rest_framework.routers import DefaultRouter

from .views import (
    # 인증
    RegisterView,
    LoginView,
    MeView,
    LogoutView,

    # 기존 API
    BridgeViewSet,
    ComponentViewSet,
    SensorViewSet,
    ExperimentViewSet,
    MeasurementViewSet,
    DeviceMeasurementViewSet,
    DeviceViewSet,
    AnalysisWindowViewSet,
    AnomalyResultViewSet,
    RiskResultViewSet,
    AI2AnalysisResultViewSet,
    AlertViewSet,
    AlertStatusHistoryViewSet,
    OperationLogViewSet,
)
from .impact_views import (
    AI2HwGradeIngestView,
    BridgeAIStatusViewSet,
    ExpertModelViewSet,
    ImpactEventViewSet,
    ModelEvaluationViewSet,
)


# =========================================================
# Router
# =========================================================
router = DefaultRouter()

router.register(r"bridges", BridgeViewSet)
router.register(r"components", ComponentViewSet)
router.register(r"sensors", SensorViewSet)
router.register(r"experiments", ExperimentViewSet)

# HW(Pi4) 구간 집계 계측 수신·조회
router.register(r"measurements", DeviceMeasurementViewSet)
router.register(r"devices", DeviceViewSet)

# 센서별 원시 계측 (기존 /measurements/ 및 /measurements/batch/)
router.register(r"sensor-measurements", MeasurementViewSet)
router.register(r"analysis-windows", AnalysisWindowViewSet)
router.register(r"anomaly-results", AnomalyResultViewSet)
router.register(r"risk-results", RiskResultViewSet)
router.register(r"ai2-analysis-results", AI2AnalysisResultViewSet)
router.register(r"alerts", AlertViewSet)
router.register(r"alert-histories", AlertStatusHistoryViewSet)
router.register(r"operation-logs", OperationLogViewSet)

# AI② 계약 v2: 충격 이벤트·교량별 AI 상태
router.register(r"impact-events", ImpactEventViewSet)
router.register(
    r"bridge-ai-status",
    BridgeAIStatusViewSet,
    basename="bridge-ai-status",
)

# 전문 모델 관리: 모델 목록·교량별 적합성 평가 (조회 전용)
router.register(r"expert-models", ExpertModelViewSet)
router.register(r"model-evaluations", ModelEvaluationViewSet)


# =========================================================
# 인증 API
# =========================================================
urlpatterns = [
    path(
        "ai2-hw-grades/ingest/",
        AI2HwGradeIngestView.as_view(),
        name="ai2-hw-grades-ingest",
    ),

    path(
        "auth/register/",
        RegisterView.as_view(),
        name="register",
    ),

    path(
        "auth/login/",
        LoginView.as_view(),
        name="login",
    ),

    path(
        "auth/me/",
        MeView.as_view(),
        name="me",
    ),

    path(
        "auth/logout/",
        LogoutView.as_view(),
        name="logout",
    ),
]


# =========================================================
# 기존 Router API 추가
# =========================================================
urlpatterns += router.urls