# myapp/management/commands/check_measurements.py
#
# HW 1초 기록(DeviceMeasurement)의 누락·중복·지연 점검
#
# 예)
#   python manage.py check_measurements --bridge-id BRIDGE_DEV --minutes 30
#   python manage.py check_measurements --device-id 20:E7:C8:65:D8:FC \
#       --from 2026-12-10T01:00:00Z --to 2026-12-10T02:00:00Z
#
# 장치별로 received_at 순서대로 보며 다음을 센다.
# - 누락: 이웃한 두 기록의 uptime_ms 간격이 기준 주기의 1.5배(또는 --gap-ms)를 넘음
# - 중복: 같은 장치에서 uptime_ms와 received_at이 같은 기록이 2건 이상
#         (같은 기록을 다른 event_id로 다시 보낸 경우)
# - 재부팅: uptime_ms가 줄어듦 (그 지점은 누락 계산에서 뺀다)
# - 지연: ingested_at - received_at (BE 저장 시각 - Pi4 수신 시각)

from collections import Counter
from datetime import timedelta, timezone as dt_timezone
from statistics import median
from zoneinfo import ZoneInfo

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from myapp.models import DeviceMeasurement

KST = ZoneInfo("Asia/Seoul")


def _parse_time(value, name):
    parsed = parse_datetime(value)

    if parsed is None:
        raise CommandError(f"--{name} 형식이 올바르지 않습니다: {value}")

    if timezone.is_naive(parsed):
        parsed = timezone.make_aware(parsed, dt_timezone.utc)

    return parsed


def _fmt(dt):
    utc = dt.astimezone(dt_timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    kst = dt.astimezone(KST).strftime("%H:%M:%S")
    return f"{utc}Z (KST {kst})"


def _percentile(sorted_values, ratio):
    index = min(
        len(sorted_values) - 1,
        max(0, round(ratio * (len(sorted_values) - 1))),
    )
    return sorted_values[index]


def analyze_rows(rows, gap_ms=None):
    """rows: received_at 순서의 (id, uptime_ms, received_at, ingested_at)."""

    deltas = [
        cur[1] - prev[1]
        for prev, cur in zip(rows, rows[1:])
    ]

    positive = [d for d in deltas if 0 < d <= 5000]
    period = median(positive) if positive else None

    threshold = gap_ms
    if threshold is None and period:
        threshold = period * 1.5

    gaps = []
    reboots = []

    for (prev, cur), delta in zip(zip(rows, rows[1:]), deltas):
        if delta <= 0:
            if (cur[1], cur[2]) != (prev[1], prev[2]):
                reboots.append((prev, cur))
            continue

        if threshold and delta > threshold:
            missing = max(1, round(delta / period) - 1) if period else 1
            gaps.append((prev, cur, delta, missing))

    keys = Counter((row[1], row[2]) for row in rows)
    duplicates = sum(count - 1 for count in keys.values() if count > 1)

    lags = sorted(
        (row[3] - row[2]).total_seconds()
        for row in rows
    )

    return {
        "count": len(rows),
        "period_ms": period,
        "threshold_ms": threshold,
        "gaps": gaps,
        "missing": sum(gap[3] for gap in gaps),
        "reboots": reboots,
        "duplicates": duplicates,
        "lags": lags,
    }


class Command(BaseCommand):
    help = "HW 1초 기록의 누락·중복·저장 지연을 장치별로 점검한다."

    def add_arguments(self, parser):
        parser.add_argument("--bridge-id")
        parser.add_argument("--device-id")
        parser.add_argument(
            "--from",
            dest="from_",
            help="received_at 시작 (ISO 8601, 시간대가 없으면 UTC)",
        )
        parser.add_argument(
            "--to",
            help="received_at 끝 (ISO 8601, 시간대가 없으면 UTC)",
        )
        parser.add_argument(
            "--minutes",
            type=int,
            help="최근 N분 (received_at 기준). --from과 함께 쓰지 않는다.",
        )
        parser.add_argument(
            "--gap-ms",
            type=int,
            help="누락으로 볼 uptime_ms 간격. 기본: 기준 주기 × 1.5",
        )
        parser.add_argument(
            "--show",
            type=int,
            default=10,
            help="출력할 누락 구간 수 (기본 10)",
        )

    def handle(self, *args, **options):
        queryset = DeviceMeasurement.objects.select_related("device")

        if options["bridge_id"]:
            queryset = queryset.filter(
                bridge__bridge_id=options["bridge_id"]
            )

        if options["device_id"]:
            queryset = queryset.filter(
                device__device_id__iexact=options["device_id"].strip()
            )

        if options["minutes"] is not None and options["from_"]:
            raise CommandError("--minutes와 --from은 함께 쓸 수 없습니다.")

        if options["minutes"] is not None:
            if options["minutes"] <= 0:
                raise CommandError("--minutes는 1 이상이어야 합니다.")
            queryset = queryset.filter(
                received_at__gte=timezone.now()
                - timedelta(minutes=options["minutes"])
            )

        if options["from_"]:
            queryset = queryset.filter(
                received_at__gte=_parse_time(options["from_"], "from")
            )

        if options["to"]:
            queryset = queryset.filter(
                received_at__lte=_parse_time(options["to"], "to")
            )

        rows_by_device = {}

        for device_id, *row in queryset.order_by(
            "device__device_id", "received_at", "id"
        ).values_list(
            "device__device_id",
            "id",
            "uptime_ms",
            "received_at",
            "ingested_at",
        ):
            rows_by_device.setdefault(device_id, []).append(tuple(row))

        if not rows_by_device:
            self.stdout.write("조건에 맞는 기록이 없습니다.")
            return

        problem = False

        for device_id, rows in rows_by_device.items():
            result = analyze_rows(rows, options["gap_ms"])
            lags = result["lags"]

            self.stdout.write(self.style.MIGRATE_HEADING(f"[{device_id}]"))
            self.stdout.write(
                f"  기간: {_fmt(rows[0][2])} ~ {_fmt(rows[-1][2])}"
            )
            self.stdout.write(f"  저장 건수: {result['count']}")

            if result["period_ms"]:
                self.stdout.write(
                    f"  기준 주기: {result['period_ms']:.0f} ms "
                    f"(누락 기준 > {result['threshold_ms']:.0f} ms)"
                )

            self.stdout.write(
                f"  누락: {len(result['gaps'])}구간, 약 {result['missing']}건"
            )
            self.stdout.write(f"  중복: {result['duplicates']}건")
            self.stdout.write(f"  재부팅: {len(result['reboots'])}회")
            self.stdout.write(
                "  저장 지연(초): "
                f"최소 {lags[0]:.1f} / 중앙 {median(lags):.1f} / "
                f"95% {_percentile(lags, 0.95):.1f} / 최대 {lags[-1]:.1f}"
            )

            for prev, cur, delta, missing in result["gaps"][: options["show"]]:
                self.stdout.write(
                    f"    - id {prev[0]} → {cur[0]}: "
                    f"{_fmt(prev[2])} ~ {_fmt(cur[2])}, "
                    f"uptime 간격 {delta} ms, 약 {missing}건 누락"
                )

            for prev, cur in result["reboots"]:
                self.stdout.write(
                    f"    - 재부팅 추정: id {prev[0]} → {cur[0]} "
                    f"({_fmt(cur[2])}, uptime {prev[1]} → {cur[1]})"
                )

            if result["gaps"] or result["duplicates"]:
                problem = True

        self.stdout.write("")
        if problem:
            self.stdout.write(self.style.WARNING("결과: 누락 또는 중복 있음"))
        else:
            self.stdout.write(self.style.SUCCESS("결과: 누락·중복 없음"))
