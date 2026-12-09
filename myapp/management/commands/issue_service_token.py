# myapp/management/commands/issue_service_token.py
#
# 외부 서비스(AI②) → BE 수신용 토큰 발급
#
# 예)
#   python manage.py issue_service_token --name AI2
#   python manage.py issue_service_token --name AI2 --deactivate
#
# 발급할 때마다 새 토큰을 한 번만 출력하고 기존 토큰은 즉시 무효가 된다.
# DB에는 SHA-256 해시만 저장한다.

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from myapp.device_ingest import generate_device_token, hash_device_token
from myapp.models import ServiceToken


class Command(BaseCommand):
    help = "외부 서비스 수신용 토큰을 발급하거나 비활성화한다."

    def add_arguments(self, parser):
        parser.add_argument(
            "--name",
            required=True,
            help="서비스 이름 (예: AI2)",
        )

        parser.add_argument(
            "--deactivate",
            action="store_true",
            help="토큰을 비활성화한다 (새로 발급하지 않음).",
        )

    @transaction.atomic
    def handle(self, *args, **options):
        name = options["name"].strip().upper()

        if not name:
            raise CommandError("--name이 비어 있습니다.")

        service = (
            ServiceToken.objects
            .select_for_update()
            .filter(name=name)
            .first()
        )

        if options["deactivate"]:
            if service is None:
                raise CommandError(f"발급된 토큰이 없습니다: {name}")

            service.is_active = False
            service.save(update_fields=["is_active"])
            self.stdout.write(self.style.WARNING(f"비활성화 완료: {name}"))
            return

        token = generate_device_token()

        if service is None:
            service = ServiceToken(name=name)

        service.token_hash = hash_device_token(token)
        service.is_active = True
        service.issued_at = timezone.now()
        service.save()

        self.stdout.write(self.style.SUCCESS(f"발급 완료: {name}"))
        self.stdout.write(
            "\n서비스 토큰 (지금 한 번만 표시됩니다. "
            "비공개 채널로 담당자에게 전달하세요):\n"
        )
        self.stdout.write(token)
        self.stdout.write(
            "\n요청 헤더: Authorization: Bearer <위 토큰>\n"
        )
