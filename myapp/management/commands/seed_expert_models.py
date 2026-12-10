# myapp/management/commands/seed_expert_models.py
#
# 전문 모델 목록과 BRIDGE_DEV 적용·평가 기록을 등록한다.
#
# 예)
#   python manage.py seed_expert_models
#   python manage.py seed_expert_models --bridge-id BRIDGE_DEV
#
# - 이미 있는 모델은 덮어쓰지 않는다 (관리자 화면에서 고친 값 유지).
# - 내용 출처: 발표 자료 04. AI①(후보 A~D), AI-2#27 합의(B2·SHOCK).
#   AI①에게 받지 않은 값(검증 요약, 평가 사유 상세)은 비워 둔다.
# - BRIDGE_DEV 평가는 AI가 B2를 선택한 결과를 BE가 대신 기록한 것이므로
#   source=BE_REGISTERED, evaluated_at=null로 둔다.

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
        "status": ExpertModelStatus.OPERATING,
        "target_bridge_type": TRUSS,
        "data_source": "HW 축소 트러스 모형 충격 후 원시 파형",
        "algorithm": "충격 후 자유 진동 고유진동수(f1) 변화 (score_ratio)",
        "required_sensors": ["3축 가속도 1개 (S1, 300mm L/2)"],
        "applicable_conditions": "TRUSS 축소 모형, 충격 시험",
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
        "algorithm": "1초 요약값 5분 기준 학습 후 임계 배수(score_ratio) 초과 감지",
        "required_sensors": ["3축 가속도 1개 (S1, 300mm L/2)"],
        "applicable_conditions": "B2 보조, 충격 발생 시각 감지",
    },
    {
        "model_id": "A_TRUSS",
        "name": "AR + 마할라노비스 거리",
        "role": ExpertModelRole.PRIMARY,
        "status": ExpertModelStatus.DEVELOPING,
        "target_bridge_type": TRUSS,
        "data_source": "HBTA 철도 트러스교 (논문 데이터)",
        "algorithm": "AR 계수 + 정상과의 마할라노비스 거리",
        "required_sensors": ["가속도"],
    },
    {
        "model_id": "B_TRUSS",
        "name": "TCN-GAT 오토인코더",
        "role": ExpertModelRole.PRIMARY,
        "status": ExpertModelStatus.DEVELOPING,
        "target_bridge_type": TRUSS,
        "data_source": "Old ADA 강트러스교 (논문 데이터)",
        "algorithm": "TCN-GAT 오토인코더 정상 학습",
        "required_sensors": ["진동"],
    },
    {
        "model_id": "C_TRUSS",
        "name": "온도 보정 + Z 관리도",
        "role": ExpertModelRole.PRIMARY,
        "status": ExpertModelStatus.DEVELOPING,
        "target_bridge_type": TRUSS,
        "data_source": "Vänersborg 철도 트러스교 (논문 데이터)",
        "algorithm": "온도 보정 변형률 + Z 관리도",
        "required_sensors": ["변형률", "기온"],
    },
    {
        "model_id": "D_BOX",
        "name": "조건부 PCA + MEWMA",
        "role": ExpertModelRole.PRIMARY,
        "status": ExpertModelStatus.DEVELOPING,
        "target_bridge_type": BOX,
        "data_source": "함부르크 PC Box교 (논문 데이터)",
        "algorithm": "조건부 PCA + MEWMA 관리도",
        "required_sensors": ["변형률", "온도"],
    },
]

APPLIED_MODEL_IDS = ["B2", "SHOCK"]
SELECTED_MODEL_ID = "B2"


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
                reason="AI①이 B2를 선택한 결과를 BE가 대신 기록 (AI 평가 전송 전)",
                source=EvaluationSource.BE_REGISTERED,
            )

        self.stdout.write(
            f"평가 {bridge_id} → {SELECTED_MODEL_ID}: {'있음(유지)' if exists else '등록'}"
        )
        self.stdout.write(self.style.SUCCESS("완료"))
