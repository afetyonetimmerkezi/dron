import json
from pathlib import Path
from django.core.management.base import BaseCommand
from django.db import transaction
from core.models import Province, Unit, Year

class Command(BaseCommand):
    help = "81 il, varsayılan il müdürlükleri ve kaynak görev yıllarını tanımlar."

    @transaction.atomic
    def handle(self, *args, **options):
        provinces = Path(__file__).resolve().parents[2] / "provinces.json"
        for order, (code, name) in enumerate(json.loads(provinces.read_text()), 1):
            province, _ = Province.objects.update_or_create(code=code, defaults={"name": name, "order": order})
            Unit.objects.get_or_create(province=province, name="İl AFAD Müdürlüğü")
        for year in (2024, 2025, 2026, 2027):
            Year.objects.get_or_create(value=year)
        self.stdout.write(self.style.SUCCESS("81 il ve başlangıç yılları hazır."))
