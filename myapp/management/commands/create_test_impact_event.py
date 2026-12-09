# myapp/management/commands/create_test_impact_event.py
#
# FE 연동 확인용 시험 판정 이벤트를 AI② 수신 경로(계약 v2)로 넣는다.
#
# 예)
#   python manage.py create_test_impact_event                       # BRIDGE_DEV, WARNING, 알림 1건
#   python manage.py create_test_impact_event --level DANGER
#   python manage.py create_test_impact_event --display HOLD       # 검증 전 참고: 알림 없음
#   python manage.py create_test_impact_event --cleanup            # 시험 이벤트·알림 삭제
#
# 시험 이벤트는 ai1_model=BE_TEST로 구분한다. 토큰 확인만 건너뛰고
# 검증·저장·마지막 판정 갱신·알림 생성은 실제 수신과 같은 코드를 쓴다.

import uuid
from datetime import timedelta, timezone as dt_timezone

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from myapp.impact_views import AI2HwGradeIngestView
from myapp.models import Alert, Bridge, BridgeAIState, ImpactEvent


TEST_MODEL = "BE_TEST"

LEVELS = {
    "NORMAL": (12.0, "정상"),
    "CAUTION": (41.5, "주의"),
    "WARNING": (62.4, "경고"),
    "DANGER": (86.0, "위험"),
    "HELD": (None, "판정 보류"),
}


def _iso(value):
    return value.astimezone(dt_timezone.utc).isoformat(timespec="milliseconds").replace(
        "+00:00", "Z"
    )


class Command(BaseCommand):
    help = "FE 연동 확인용 시험 판정 이벤트를 넣거나 삭제한다."

    def add_arguments(self, parser):
        parser.add_argument("--bridge-id", default="BRIDGE_DEV")
        parser.add_argument("--level", default="WARNING", choices=list(LEVELS))
        parser.add_argument("--display", default="GRADE", choices=["GRADE", "HOLD"])
        parser.add_argument(
            "--minutes-ago",
            type=int,
            default=0,
            help="impact_at을 지금보다 몇 분 앞으로 둘지 (기본 0)",
        )
        parser.add_argument(
            "--cleanup",
            action="store_true",
            help="시험 이벤트(ai1_model=BE_TEST)와 연결 알림을 삭제한다.",
        )

    def handle(self, *args, **options):
        if options["cleanup"]:
            return self.cleanup()

        bridge = Bridge.objects.filter(bridge_id=options["bridge_id"]).first()

        if bridge is None:
            raise CommandError(f"등록되지 않은 bridge_id입니다: {options['bridge_id']}")

        level = options["level"]
        score, level_ko = LEVELS[level]
        now = timezone.now()
        impact_at = now - timedelta(minutes=options["minutes_ago"])
        source_bridge = "TRUSS" if bridge.bridge_type == "STEEL_TRUSS" else "BOX"

        event = {
            "impact_event_id": str(uuid.uuid4()),
            "impact_at": _iso(impact_at),
            "judged_at": _iso(now),
            "graded_at": _iso(now),
            "bridge": source_bridge,
            "bridge_id": bridge.bridge_id,
            "ai1_model": TEST_MODEL,
            "ai1_model_version": "test",
            "score_ratio": None if score is None else round(score / 26.0, 2),
            "risk_score": score,
            "risk_level": level,
            "risk_level_ko": level_ko,
            "hold_code": "BE_TEST_HOLD" if level == "HELD" else "",
            "hold_text": "[BE 시험] 판정 보류 표시 확인용" if level == "HELD" else "",
            "reason": f"[BE 시험] FE 연동 확인용 {level_ko} 이벤트",
        }

        message = {
            "schema_version": "ai2-hw-grade-v2",
            "message_type": "GRADE_EVENT",
            "demo": False,
            "provenance": {"source": "create_test_impact_event"},
            "bridges": [{
                "bridge": source_bridge,
                "bridge_id": bridge.bridge_id,
                "display": {
                    "mode": options["display"],
                    "text": "[BE 시험] 표시 확인용",
                },
            }],
            "events": [event],
        }

        response = AI2HwGradeIngestView().handle_message(message)

        if response.status_code >= 300:
            raise CommandError(f"저장 실패 {response.status_code}: {response.data}")

        saved = ImpactEvent.objects.select_related("alert").get(
            impact_event_id=event["impact_event_id"]
        )
        alert = getattr(saved, "alert", None)

        self.stdout.write(f"impact_event_id: {saved.impact_event_id}")
        self.stdout.write(f"bridge_id: {bridge.bridge_id}  impact_at: {event['impact_at']}")
        self.stdout.write(f"risk_level: {level}  risk_score: {score}  display_mode: {saved.display_mode}")
        self.stdout.write(
            f"alert: id={alert.id} alert_id={alert.alert_id}" if alert else "alert: 없음 (알림 조건 아님)"
        )
        self.stdout.write(self.style.SUCCESS("시험 이벤트를 저장했습니다. 삭제: --cleanup"))

    @transaction.atomic
    def cleanup(self):
        events = ImpactEvent.objects.filter(ai1_model=TEST_MODEL)
        bridge_pks = set(events.values_list("bridge_id", flat=True))

        alert_count, _ = Alert.objects.filter(impact_event__in=events).delete()
        event_count, _ = events.delete()

        # 마지막 판정과 표시 상태를 남은 실제 이벤트 기준으로 다시 맞춘다.
        # 남은 이벤트가 없으면 표시 상태를 비운다(AI②의 다음 판정 때 다시 채워짐).
        for state in BridgeAIState.objects.filter(bridge_id__in=bridge_pks):
            latest = (
                ImpactEvent.objects
                .filter(bridge_id=state.bridge_id)
                .order_by("-impact_at", "-id")
                .first()
            )
            state.latest_event = latest

            if state.display_text.startswith("[BE 시험]"):
                state.display_mode = latest.display_mode if latest else ""
                state.display_text = ""

            state.save(
                update_fields=["latest_event", "display_mode", "display_text", "updated_at"]
            )

        self.stdout.write(
            self.style.SUCCESS(
                f"시험 이벤트 {event_count}건, 관련 알림·이력 {alert_count}건을 삭제했습니다."
            )
        )
