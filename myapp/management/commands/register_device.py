# myapp/management/commands/register_device.py
#
# HW 장치(ESP32) 등록과 Pi4 → BE 수신용 토큰 발급
#
# 예)
#   python manage.py register_device \
#       --device-id 20:E7:C8:65:D8:FC --bridge-id BRIDGE_DEV
#
# 새 장치이거나 --issue-token을 주면 토큰을 새로 발급해
# 한 번만 출력한다. DB에는 해시만 저장하므로 다시 볼 수 없다.
# 기존 토큰은 즉시 무효가 된다.

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from myapp.device_ingest import (
    generate_device_token,
    hash_device_token,
)
from myapp.models import Bridge, Device


class Command(BaseCommand):
    help = "HW 장치를 등록·수정하고 장치 토큰을 발급한다."

    def add_arguments(self, parser):
        parser.add_argument(
            "--device-id",
            required=True,
            help="ESP32 Wi-Fi MAC 주소 (예: 20:E7:C8:65:D8:FC)",
        )

        parser.add_argument(
            "--bridge-id",
            help="등록된 Bridge의 bridge_id. 새 장치에는 필수.",
        )

        parser.add_argument("--name")
        parser.add_argument("--location")
        parser.add_argument("--firmware-version")

        parser.add_argument(
            "--issue-token",
            action="store_true",
            help="기존 장치의 토큰을 새로 발급한다 (기존 토큰 무효).",
        )

        state = parser.add_mutually_exclusive_group()

        state.add_argument(
            "--deactivate",
            action="store_true",
            help="장치 수신을 중지한다.",
        )

        state.add_argument(
            "--activate",
            action="store_true",
            help="장치 수신을 다시 허용한다.",
        )

    @transaction.atomic
    def handle(self, *args, **options):
        device_id = options["device_id"].strip().upper()

        if not device_id:
            raise CommandError("--device-id가 비어 있습니다.")

        bridge = None

        if options["bridge_id"]:
            try:
                bridge = Bridge.objects.get(
                    bridge_id=options["bridge_id"]
                )

            except Bridge.DoesNotExist:
                raise CommandError(
                    f"등록되지 않은 Bridge입니다: {options['bridge_id']} "
                    f"(POST /api/v1/bridges/ 로 먼저 등록하세요)"
                )

        device = (
            Device.objects
            .select_for_update()
            .filter(device_id__iexact=device_id)
            .first()
        )

        created = device is None

        if created:
            if bridge is None:
                raise CommandError(
                    "새 장치에는 --bridge-id가 필요합니다."
                )

            device = Device(device_id=device_id)

        if bridge is not None:
            device.bridge = bridge

        for option, field in (
            ("name", "name"),
            ("location", "location"),
            ("firmware_version", "firmware_version"),
        ):
            if options[option] is not None:
                setattr(device, field, options[option])

        if options["deactivate"]:
            device.is_active = False

        if options["activate"]:
            device.is_active = True

        token = None

        if created or options["issue_token"]:
            token = generate_device_token()
            device.token_hash = hash_device_token(token)
            device.token_issued_at = timezone.now()

        device.save()

        self.stdout.write(
            self.style.SUCCESS(
                f"{'등록' if created else '수정'} 완료: "
                f"{device.device_id} → {device.bridge.bridge_id} "
                f"(active={device.is_active})"
            )
        )

        if token:
            self.stdout.write(
                "\n장치 토큰 (지금 한 번만 표시됩니다. "
                "비공개 채널로 HW 담당자에게 전달하세요):\n"
            )
            self.stdout.write(token)
            self.stdout.write(
                "\nPi4 요청 헤더: Authorization: Bearer <위 토큰>\n"
            )
