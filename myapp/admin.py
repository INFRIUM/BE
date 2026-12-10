from django.contrib import admin

from .models import BridgeModelAssignment, ExpertModel, ModelEvaluation


# 전문 모델 관리: 등록·수정은 관리자 화면에서 한다 (API는 조회 전용).
@admin.register(ExpertModel)
class ExpertModelAdmin(admin.ModelAdmin):
    list_display = ("model_id", "name", "version", "role", "status", "target_bridge_type")
    list_filter = ("status", "role", "target_bridge_type")
    search_fields = ("model_id", "name")


@admin.register(BridgeModelAssignment)
class BridgeModelAssignmentAdmin(admin.ModelAdmin):
    list_display = ("bridge", "model", "started_at", "ended_at")
    list_filter = ("ended_at",)


@admin.register(ModelEvaluation)
class ModelEvaluationAdmin(admin.ModelAdmin):
    list_display = ("bridge", "decision", "recommended_model", "source", "evaluated_at", "created_at")
    list_filter = ("decision", "source")
