# myapp/management/commands/seed_expert_models.py
#
# 전문 모델 목록과 BRIDGE_DEV 적용·평가 기록을 등록한다.
#
# 예)
#   python manage.py seed_expert_models
#   python manage.py seed_expert_models --bridge-id BRIDGE_DEV
#
# - 이미 있는 모델은 덮어쓰지 않는다 (관리자 화면에서 고친 값 유지).
# - 내용 출처: AI① 답변(AI-2#27 7572195585, 2026-12-10).
# - BRIDGE_DEV 평가는 AI①의 B2 선택을 BE가 대신 기록한 것이므로 source=BE_REGISTERED.
#   evaluated_at은 AI① 요청대로 그 답변 작성 시각을 쓴다.

from datetime import datetime, timezone as dt_timezone

from django.core.management.base import BaseCommand
from django.db import transaction

from myapp.models import (
    Bridge,
    BridgeModelAssignment,
    BridgeType,
    EvaluationDecision,
    EvaluationSource,
    ExpertModel,
    ExpertModelRole,
    ExpertModelStatus,
    ModelEvaluation,
)


TRUSS = BridgeType.STEEL_TRUSS
BOX = BridgeType.STEEL_BOX_GIRDER

EXPERT_MODELS = [
    {
        "model_id": "B2",
        "name": "자유 진동 고유진동수 이상탐지",
        "version": "1.0",
        "ai2_version": "ai2-hw-grade-v2",
        "role": ExpertModelRole.PRIMARY,
        "status": ExpertModelStatus.VALIDATING,
        "target_bridge_type": TRUSS,
        "data_source": "HW 축소 트러스 모형 충격 후 원시 파형",
        "algorithm": "충격 후 자유 진동 고유진동수(f1) 변화 (score_ratio)",
        "required_sensors": ["3축 가속도 1개 (S1, 300mm L/2)"],
        "applicable_conditions": "TRUSS 축소 모형, 충격 시험",
        "validation_summary": (
            "공개 트러스교 개발 시험에서 완전 절단 20/20, 반 절단 0/12 탐지, "
            "정상 오경보 0/3. 실제 모형 교량은 정상 기준 수집 전."
        ),
    },
    {
        "model_id": "SHOCK",
        "name": "충격 감지",
        "version": "1.0",
        "ai2_version": "ai2-hw-grade-v2",
        "role": ExpertModelRole.AUXILIARY,
        "status": ExpertModelStatus.OPERATING,
        "target_bridge_type": TRUSS,
        "data_source": "HW 1초 기록 요약값",
        "algorithm": "유효 1초 값 300건으로 정상 기준 학습 후 임계 배수(score_ratio) 초과 감지",
        "required_sensors": ["3축 가속도 1개 (S1, 300mm L/2)"],
        "applicable_conditions": "B2 보조. 충격 발생만 감지하며 구조 손상은 판정하지 않음",
        "validation_summary": (
            "모형 교량 실측에서 1.47g 타격 감지(임계값의 약 40배). "
            "센서 재부착으로 재학습 대기 중이며, 오경보율은 아직 측정하지 않음."
        ),
    },
    {
        "model_id": "A1",
        "name": "AR + 마할라노비스 거리",
        "version": "1.0",
        "role": ExpertModelRole.PRIMARY,
        "status": ExpertModelStatus.EXCLUDED,
        "target_bridge_type": TRUSS,
        "data_source": "HBTA 강 트러스 철도교",
        "algorithm": "AR 계수 + 정상과의 마할라노비스 거리",
        "required_sensors": ["가속도 40개 (2개 구성 시험 포함)"],
    },
    {
        "model_id": "B1",
        "name": "TCN-GAT 오토인코더",
        "version": "v2",
        "role": ExpertModelRole.PRIMARY,
        "status": ExpertModelStatus.EXCLUDED,
        "target_bridge_type": TRUSS,
        "data_source": "Old ADA 강 트러스교",
        "algorithm": "TCN-GAT 오토인코더 정상 학습",
        "required_sensors": ["가속도 8개"],
    },
    {
        "model_id": "C1",
        "name": "온도 보정 + Z 관리도",
        "version": "1.1",
        "role": ExpertModelRole.PRIMARY,
        "status": ExpertModelStatus.DEVELOPING,
        "target_bridge_type": TRUSS,
        "data_source": "Vänersborg 개폐식 철도 트러스교",
        "algorithm": "온도 보정 변형률 + Z 관리도",
        "required_sensors": ["변형률 2개", "기온"],
        "applicable_conditions": "센서 구성이 달라 BRIDGE_DEV에는 미적용",
    },
    {
        "model_id": "D1",
        "name": "조건부 PCA + MEWMA",
        "version": "1.0",
        "role": ExpertModelRole.PRIMARY,
        "status": ExpertModelStatus.EXCLUDED,
        "target_bridge_type": "",
        "data_source": "LUMO 강 격자 철탑",
        "algorithm": "조건부 PCA + MEWMA 관리도 (방법: 함부르크 PC Box교 논문)",
        "required_sensors": ["변형률 3개", "온도"],
    },
]

APPLIED_MODEL_IDS = ["B2", "SHOCK"]
SELECTED_MODEL_ID = "B2"
EVALUATION = {
    "reason": (
        "트러스 구조, 가속도 센서 1개, 타격 후 자유 진동 확보 가능. "
        "S1이 300mm(L/2)라 f1만 사용."
    ),
    "validation_status": "NOT_VALIDATED",
    "evaluated_at": datetime(2026, 12, 10, 1, 53, 45, tzinfo=dt_timezone.utc),
}


class Command(BaseCommand):
    help = "전문 모델 목록과 교량 적용·평가 기록을 등록한다 (이미 있으면 건너뜀)."

    def add_arguments(self, parser):
        parser.add_argument("--bridge-id", default="BRIDGE_DEV")

    @transaction.atomic
    def handle(self, *args, **options):
        models_by_id = {}

        for spec in EXPERT_MODELS:
            data = dict(spec)
            model_id = data.pop("model_id")
            model, created = ExpertModel.objects.get_or_create(
                model_id=model_id, defaults=data
            )
            models_by_id[model_id] = model
            self.stdout.write(f"모델 {model_id}: {'등록' if created else '있음(유지)'}")

        bridge_id = options["bridge_id"]
        bridge = Bridge.objects.filter(bridge_id=bridge_id).first()

        if bridge is None:
            self.stdout.write(
                self.style.WARNING(f"교량 {bridge_id}가 없어 적용·평가 기록은 건너뜁니다.")
            )
            return

        for model_id in APPLIED_MODEL_IDS:
            _, created = BridgeModelAssignment.objects.get_or_create(
                bridge=bridge,
                model=models_by_id[model_id],
                ended_at=None,
                defaults={"note": "AI① 선택 (BE 등록)"},
            )
            self.stdout.write(
                f"적용 {bridge_id} ← {model_id}: {'등록' if created else '있음(유지)'}"
            )

        selected = models_by_id[SELECTED_MODEL_ID]
        exists = ModelEvaluation.objects.filter(
            bridge=bridge,
            recommended_model=selected,
            source=EvaluationSource.BE_REGISTERED,
        ).exists()

        if not exists:
            ModelEvaluation.objects.create(
                bridge=bridge,
                decision=EvaluationDecision.APPLY,
                recommended_model=selected,
                source=EvaluationSource.BE_REGISTERED,
                **EVALUATION,
            )

        self.stdout.write(
            f"평가 {bridge_id} → {SELECTED_MODEL_ID}: {'있음(유지)' if exists else '등록'}"
        )
        self.stdout.write(self.style.SUCCESS("완료"))
