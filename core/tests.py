import json
from io import BytesIO
from pathlib import Path
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from openpyxl import Workbook, load_workbook

from .models import Audit, Profile, Province, Record, Unit
from .services import save_record, summarize

User = get_user_model()
PASSWORD = "Example-password-3926"

def workbook_upload(with_task=False):
    book = Workbook()
    book.remove(book.active)
    for year in (2024, 2025, 2026):
        sheet = book.create_sheet(str(year))
        for row, province in enumerate(Province.objects.all(), 4):
            sheet.cell(row, 2, "Afyon" if province.pk == "03" else province.name)
        sheet["C85"] = "=SUM(C4:C84)"
        sheet["C86"] = 1234
        sheet["E89"] = "=C85+I85+N85+S85"
    if with_task:
        sheet = book["2025"]
        sheet["C4"], sheet["D4"], sheet["E4"] = 0, "Kurgusal kurum", 1.5
    buffer = BytesIO()
    book.save(buffer)
    return SimpleUploadedFile("gorev.xlsx", buffer.getvalue())

class Workflow(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("initialize", verbosity=0)
        cls.admin = User.objects.create_superuser("admin@example.test", "admin@example.test", PASSWORD)
        cls.person = User.objects.create_user("personel@example.test", "personel@example.test", PASSWORD)
        cls.unit = Unit.objects.get(province_id="01")
        cls.another_unit = Unit.objects.create(province_id="01", name="Başka birim")
        Profile.objects.create(user=cls.person, requested_unit="Adana").units.add(cls.unit)

    def add_drone(self):
        return save_record(self.person, "drone", self.unit, {
            "number": "D-42", "brand": "Kurgusal", "model": "A", "active": "yes", "hgys": "yes",
            "work": "ready", "fault": "",
        })

    def test_deactivation_and_unit_scope(self):
        drone = self.add_drone()
        other = save_record(self.admin, "drone", self.another_unit, {**drone.data, "number": "D-43"})
        self.client.force_login(self.person)
        self.assertContains(self.client.get("/il/01/drone/"), "D-42")
        self.assertNotContains(self.client.get("/il/01/drone/"), "D-43")
        self.assertEqual(self.client.get(f"/il/01/drone/{other.pk}/").status_code, 404)
        self.assertEqual(self.client.get("/il/06/tasks/").status_code, 404)
        self.assertEqual(self.client.get("/?export=1").status_code, 403)
        outcome = self.client.post("/il/01/drone/yeni/", {"unit": self.another_unit.pk, **drone.data})
        self.assertEqual(outcome.status_code, 200)
        self.assertEqual(Record.objects.count(), 2)
        self.person.is_active = False
        self.person.save()
        self.assertRedirects(self.client.get("/"), "/giris/?next=/", fetch_redirect_response=False)

    def test_registration_and_approval(self):
        response = self.client.post("/kayit/", {"name": "Deneme Personel", "email": "yeni@example.test",
                                               "unit": "Adana", "password1": PASSWORD, "password2": PASSWORD})
        self.assertRedirects(response, reverse("login"))
        new = User.objects.get(username="yeni@example.test")
        self.assertFalse(new.is_active)
        self.client.force_login(self.admin)
        self.assertRedirects(self.client.post(reverse("account", args=[new.pk]),
                                             {"active": "on", "units": [self.unit.pk]}), reverse("accounts"))
        new.refresh_from_db()
        self.assertTrue(new.is_active)
        self.assertTrue(new.profile.units.filter(pk=self.unit.pk).exists())

    def test_import_template_and_idempotency(self):
        self.client.force_login(self.admin)
        endpoint = reverse("upload")
        response = self.client.post(endpoint, {"workbook": workbook_upload()})
        self.assertContains(response, "2024 · 86. satır")
        self.assertContains(response, "2025 · 86. satır")
        self.assertContains(response, "2026 · 86. satır")
        self.assertContains(response, "Aktarılacak il görevi bulunmadı")
        self.assertFalse(Record.objects.exists())
        for expected in ("Yeni kayıt", "Değişiklik yok"):
            response = self.client.post(endpoint, {"workbook": workbook_upload(with_task=True)})
            self.assertContains(response, expected)
            confirmation = self.client.post(endpoint, {"confirm": "yes", "token": response.context["token"], "reason": "Deneme"})
            self.assertRedirects(confirmation, endpoint)
        record = Record.objects.get()
        self.assertEqual(record.data["count"], 0)
        self.assertEqual(record.data["minutes"], 90)
        self.assertIsNone(record.data["alive"])
        self.assertEqual(record.version, 1)

    def test_full_workbook_maps_all_years_provinces_and_categories(self):
        self.client.force_login(self.admin)
        book = load_workbook(BytesIO(workbook_upload().read()))
        for sheet in book:
            for row in range(4, 85):
                for start, count in ((3, 6), (9, 5), (14, 5), (19, 6)):
                    for offset in range(count):
                        sheet.cell(row, start + offset, "Kurgusal kurum" if offset == 1 else start + offset)
        buffer = BytesIO()
        book.save(buffer)
        endpoint = reverse("upload")
        response = self.client.post(endpoint, {"workbook": SimpleUploadedFile("dolu.xlsx", buffer.getvalue())})
        self.assertEqual(len(response.context["pending"]), 972)
        self.assertFalse(response.context["errors"])
        confirmation = self.client.post(endpoint, {"confirm": "yes", "token": response.context["token"],
                                                    "reason": "Toplu Excel aktarımı"}, follow=True)
        self.assertContains(confirmation, "972 yeni")
        self.assertEqual(Record.objects.count(), 972)
        for year in (2024, 2025, 2026):
            self.assertEqual(Record.objects.filter(data__year=year).count(), 324)
        aircraft = Record.objects.get(unit__province_id="03", data__year=2024, data__category="airplane")
        self.assertEqual(aircraft.data["organs"], 24)
        self.assertEqual(aircraft.data["minutes"], 21 * 60)
        drone = Record.objects.get(unit__province_id="01", data__year=2026, data__category="drone")
        self.assertEqual(drone.data["animals"], 8)

    def test_report_scope_export_and_mapping(self):
        self.add_drone()
        self.client.force_login(self.admin)
        response = self.client.get("/?year=")
        self.assertEqual(len(response.context["map_data"]), 81)
        self.assertEqual(response.context["map_data"]["01"]["value"], 1)
        self.assertIsNone(response.context["map_data"]["06"]["value"])
        boundaries = json.loads((Path(__file__).parent / "static" / "provinces.geojson").read_text())["features"]
        self.assertEqual({f["properties"]["shapeISO"][3:] for f in boundaries}, set(response.context["map_data"]))
        for code, row in response.context["map_data"].items():
            self.assertEqual(row["url"], f"/il/{code}/tasks/?year=")
        workbook = load_workbook(BytesIO(self.client.get("/?province=01&export=1").content), read_only=True)
        values = list(workbook["İl icmali"].values)
        self.assertEqual(len(values), 2)
        self.assertEqual(values[1][values[0].index("Aktif dron")], 1)
        self.assertContains(self.client.get("/il/01/drone/"), "Aktif dron")

    def test_province_summary_edit_updates_province_and_report(self):
        self.client.force_login(self.person)
        task = save_record(self.person, "tasks", self.unit, {
            "category": "drone", "year": 2026, "agency": "Deneme", "count": 1,
            "minutes": None, "alive": None, "dead": None, "animals": None,
        })
        report = self.client.get("/?year=2026&category=drone")
        self.assertContains(report, 'aria-label="Adana bilgilerini düzenle"')
        self.assertNotContains(report, 'aria-label="Ankara bilgilerini düzenle"')
        province, _, detail_url, editable = report.context["summary_rows"][0]
        self.assertEqual(province.pk, "01")
        self.assertTrue(editable)
        self.assertIn("year=2026", detail_url)
        details = self.client.get(detail_url)
        self.assertEqual(details.context["entries"][0][0].pk, task.pk)
        edit_url = reverse("edit", args=["01", "tasks", task.pk])
        self.assertContains(details, edit_url)
        self.assertRedirects(self.client.post(edit_url, {
            "unit": self.unit.pk, "category": "drone", "year": 2026,
            "agency": "Deneme", "count": 7, "version": task.version,
        }), "/il/01/tasks/?year=2026")
        self.assertEqual(self.client.get(detail_url).context["entries"][0][0].data["count"], 7)
        self.assertEqual(self.client.get("/?year=2026&category=drone").context["summary_rows"][0][1][0], 7)

    def test_2027_year_follows_filter_form_and_saved_record(self):
        self.client.force_login(self.person)
        dashboard = self.client.get("/?year=2027")
        self.assertContains(dashboard, "Görev icmali · 2027")
        detail_url = dashboard.context["map_data"]["01"]["url"]
        detail = self.client.get(detail_url)
        self.assertContains(detail, "Dron görevi ekle · 2027")
        entry_url = "/il/01/tasks/yeni/?category=drone&year=2027"
        self.assertEqual(self.client.get(entry_url).context["form"].initial["year"], "2027")
        self.assertRedirects(self.client.post(entry_url, {
            "unit": self.unit.pk, "category": "drone", "year": 2027,
            "agency": "Deneme", "count": 4,
        }), "/il/01/tasks/?year=2027")
        self.assertEqual(len(self.client.get("/il/01/tasks/?year=2027").context["entries"]), 1)
        self.assertEqual(len(self.client.get("/il/01/tasks/?year=2026").context["entries"]), 0)
        self.assertEqual(len(self.client.get("/il/01/tasks/?year=").context["entries"]), 1)

    def test_headquarters_scope_and_delegated_admin(self):
        ankara = Unit.objects.get(province_id="06")
        self.client.force_login(self.admin)
        endpoint = reverse("account", args=[self.person.pk])
        self.assertRedirects(self.client.post(endpoint, {"role": "user", "headquarters": "on", "active": "on"}),
                             reverse("accounts"))
        self.client.force_login(self.person)
        self.assertEqual(len(self.client.get("/").context["map_data"]), 81)
        self.assertEqual(self.client.get(reverse("accounts")).status_code, 403)
        self.assertEqual(self.client.post("/il/06/camera/yeni/", {
            "unit": ankara.pk, "number": "K-06", "brand": "Kurgusal", "model": "K1", "active": "yes", "hgys": "yes",
        }).status_code, 302)
        self.assertEqual(Record.objects.get(section="camera").unit, ankara)
        self.client.force_login(self.admin)
        self.assertRedirects(self.client.post(endpoint, {"role": "admin", "active": "on"}), reverse("accounts"))
        self.client.force_login(self.person)
        self.assertEqual(self.client.get(reverse("accounts")).status_code, 200)
        self.assertEqual(self.client.get(endpoint).status_code, 404)

    def test_updated_inventory_forms_and_map_metrics(self):
        self.client.force_login(self.person)
        report = self.client.get("/")
        self.assertEqual([key for key, _ in report.context["filter"].fields["metric"].choices],
                         ["drone", "camera", "drone_hgys", "camera_hgys"])
        self.assertNotContains(report, "Çalışır dron")
        self.assertNotContains(report, "HGYS’ye bağlı cihaz")
        self.assertNotContains(self.client.get("/il/01/drone/yeni/"), "Çalışma durumu")
        self.assertEqual(self.client.post("/il/01/drone/yeni/", {
            "unit": self.unit.pk, "number": "D-01", "brand": "Marka", "model": "Model",
            "active": "yes", "hgys": "yes",
        }).status_code, 302)
        self.assertEqual(self.client.get("/?metric=drone_hgys").context["map_data"]["01"]["value"], 1)
        for section, data in {
            "funds": {"date": "2026-12-01", "year": 2026, "amount": "450", "kind": "first", "source": "emergency"},
            "equipment": {key: "yes" for key in ["bag", "computer", "tent", "gsm", "power", "vest", "vehicle"]},
            "declaration": {"device": "camera", "purchase_budget": "2000", "brand": "A", "model": "B",
                            "description": "Örnek açıklama", "status": "reported"},
        }.items():
            self.assertEqual(self.client.post(f"/il/01/{section}/yeni/", {"unit": self.unit.pk, **data}).status_code, 302)
            self.assertContains(self.client.get(f"/il/01/{section}/"), {
                "funds": "Acil yardım", "equipment": "Dron aracı", "declaration": "Alınış bütçesi (TL)"
            }[section])

    def test_damage_operator_and_independent_years(self):
        drone = self.add_drone()
        for outcome in ("repair", "scrap"):
            save_record(self.person, "incident", self.unit, {"drone": drone.data["number"], "outcome": outcome,
                        "date": "2026-10-13", "description": "Deneme"})
        before = summarize(self.admin, {})
        self.assertEqual(before[1]["drone"], 0)
        self.assertEqual(before[1]["drone_hgys"], 0)
        self.assertEqual(before[1]["damaged"], 1)
        self.assertEqual(before[1]["incidents"], 2)
        self.assertEqual(Record.objects.get(pk=drone.pk).data["number"], "D-42")
        save_record(self.person, "operator", self.unit, {"identifier": "OP1", "name": "Örnek Operatör",
                    "active": "yes", "licenses": ["0", "1"]})
        save_record(self.person, "funds", self.unit, {"date": "2026-05-01", "year": 2026,
                    "amount": "500.00", "kind": "repair", "drone": "", "incident": None})
        save_record(self.person, "declaration", self.unit, {"device": "camera", "status": "reported"})
        for year in ("2024", "2026"):
            _, totals, groups, provinces, _, _ = summarize(self.admin, {"year": year, "fiscal": "2026"})
            self.assertEqual(totals["operators"], 1)
            self.assertEqual(groups["licenses"], {"İHA 0": 1, "İHA 1": 1})
            self.assertEqual(totals["funds"], 500)
            self.assertEqual(provinces["01"]["camera"], 0)

    def test_stale_form_preserves_first_change_and_audit(self):
        drone = self.add_drone()
        self.client.force_login(self.person)
        endpoint = reverse("edit", args=["01", "drone", drone.pk])
        base = {**drone.data, "unit": self.unit.pk, "version": 1}
        self.assertEqual(self.client.post(endpoint, {**base, "model": "Güncel"}).status_code, 302)
        coworker = User.objects.create_user("ikinci@example.test", "ikinci@example.test", PASSWORD)
        Profile.objects.create(user=coworker, requested_unit="Adana").units.add(self.unit)
        self.client.force_login(coworker)
        conflict = self.client.post(endpoint, {**base, "model": "Eski form"})
        self.assertContains(conflict, "Güncel", status_code=409)
        self.assertContains(conflict, "Eski form", status_code=409)
        drone.refresh_from_db()
        self.assertEqual(drone.data["model"], "Güncel")
        event = Audit.objects.filter(operation="Güncelle").get()
        self.assertEqual(event.actor, self.person)
        self.assertEqual(event.previous["model"], "A")
        self.assertEqual(event.current["model"], "Güncel")
