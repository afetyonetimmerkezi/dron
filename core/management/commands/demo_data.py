from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from core.models import Record, Unit
from core.services import identity_for, save_record

class Command(BaseCommand):
    help = "Yalnızca geliştirme ortamı için kurgusal görev ve envanter kaydı ekler."

    @transaction.atomic
    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("Bu komut yalnızca geliştirme ortamında kullanılabilir.")
        actor = get_user_model().objects.filter(is_superuser=True, is_active=True).first()
        if actor is None:
            raise CommandError("İlk yönetici hesabını oluşturun.")
        items = [
            ("01", "tasks", {"year": 2026, "category": "drone", "agency": "Kurgusal Eğitim Ekibi",
                              "count": 3, "minutes": 125, "alive": 1, "dead": 0, "animals": 0}),
            ("01", "drone", {"number": "DEMO-D01", "brand": "Kurgusal", "model": "Eğitim",
                              "active": "yes", "hgys": "yes", "work": "ready", "fault": ""}),
            ("06", "declaration", {"device": "drone", "status": "reported"}),
            ("35", "camera", {"number": "DEMO-K01", "brand": "Kurgusal", "model": "Kamera",
                               "active": "yes", "hgys": "unknown"}),
        ]
        for code, section, data in items:
            unit = Unit.objects.get(province_id=code, name="İl AFAD Müdürlüğü")
            if not Record.objects.filter(section=section, identity=identity_for(section, unit, data)).exists():
                save_record(actor, section, unit, data)
        self.stdout.write(self.style.SUCCESS("Kurgusal örnekler hazır."))
