# myapp/management/commands/prune_measurements.py
#
# 오래된 HW 1초 기록 정리 (충격 이벤트 전후 구간은 보존)
#
# 예)
#   python manage.py prune_measurements --dry-run      # 지울 행 수만 확인
#   python manage.py prune_measurements                # MEASUREMENT_RETENTION_HOURS(기본 24시간) 이전 삭제
#   python manage.py prune_measurements --hours 72
#
# 보존 대상
# - 시각 기준 measured_at(없으면 received_at)이 보관 기간 안인 행
# - 같은 교량 충격 이벤트의 impact_at ± IMPACT_CONTEXT_MINUTES 안의 행 (합성 시연 이벤트 제외)
# - AnalysisWindow(v1)에 연결된 행

from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Q
from django.db.models.functions import Coalesce
from django.utils import timezone

from myapp.models import DeviceMeasurement, ImpactEvent


def prunable_measurements(hours, now=None):
    now = now or timezone.now()
    cutoff = now - timedelta(hours=hours)
    span = timedelta(minutes=settings.IMPACT_CONTEXT_MINUTES)

    rows = (
        DeviceMeasurement.objects
        .annotate(time_basis=Coalesce("measured_at", "received_at"))
        .filter(time_basis__lt=cutoff)
        .filter(analysis_windows__isnull=True)
    )

    protected = Q()

    for bridge_pk, impact_at in (
        ImpactEvent.objects
        .filter(demo=False, impact_at__lt=cutoff + span)
        .values_list("bridge_id", "impact_at")
    ):
        protected |= Q(
            bridge_id=bridge_pk,
            time_basis__gte=impact_at - span,
            time_basis__lte=impact_at + span,
        )

    if protected:
        rows = rows.exclude(protected)

    return rows, cutoff


class Command(BaseCommand):
    help = "보관 기간이 지난 HW 1초 기록을 삭제한다 (충격 이벤트 전후 구간 보존)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--hours",
            type=int,
            default=settings.MEASUREMENT_RETENTION_HOURS,
            help="보관 기간(시간). 기본 MEASUREMENT_RETENTION_HOURS",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="삭제하지 않고 대상 행 수만 출력한다.",
        )

    def handle(self, *args, **options):
        hours = options["hours"]

        if hours < 1:
            raise CommandError("--hours는 1 이상이어야 합니다.")

        total = DeviceMeasurement.objects.count()

        with transaction.atomic():
            rows, cutoff = prunable_measurements(hours)
            ids = list(rows.values_list("id", flat=True).distinct())

            if not options["dry_run"]:
                for start in range(0, len(ids), 5000):
                    DeviceMeasurement.objects.filter(
                        id__in=ids[start:start + 5000]
                    ).delete()

        action = "삭제 대상" if options["dry_run"] else "삭제"
        self.stdout.write(
            f"기준 시각: {cutoff.isoformat()} (보관 {hours}시간)\n"
            f"전체 {total}행 중 {action} {len(ids)}행, 보존 {total - len(ids)}행"
        )
