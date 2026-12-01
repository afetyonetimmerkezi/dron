from django import forms
from .models import Record, Unit, Year

SECTIONS = dict(tasks="Görevler", drone="Dronlar", incident="Kaza Kırım", funds="Ödenekler",
                equipment="Ekip Donanımı", operator="Operatörler", camera="Kask Kameraları", declaration="Envanter Bildirimi")
TASKS = dict(drone="Dron", uav="İHA", helicopter="Helikopter", airplane="Uçak")
HGYS = dict(yes="Bağlı", no="Bağlı değil", unknown="Bilinmiyor")
OUTCOMES = dict(pending="Değerlendirme bekliyor", repair="Tamir sürecinde", repaired="Tamir edildi", scrap="Pert")
FUNDS = dict(first="İlk alım", replacement="Kaza kırım sonrası yeni alım", repair="Kaza kırım tamiri")
FUND_SOURCES = {"budget": "Bütçe", "emergency": "Acil yardım", "other": "Diğer"}
EQUIPMENT = {"bag": "Dron çantası", "computer": "Ekip bilgisayarı", "tent": "Görev çadırı",
             "gsm": "GSM modülü", "power": "Güç kaynağı", "vest": "Operatör yeleği", "vehicle": "Dron aracı"}
PRESENCE = dict(yes="Var", no="Yok", unknown="Bilinmiyor")
LICENSES = [(str(n), f"İHA {n}") for n in range(3)]
TASK_COLUMNS = {
    "drone": (3, ["count", "agency", "minutes", "alive", "dead", "animals"]),
    "uav": (9, ["count", "agency", "minutes", "alive", "dead"]),
    "helicopter": (14, ["count", "agency", "minutes", "alive", "dead"]),
    "airplane": (19, ["count", "agency", "minutes", "alive", "dead", "organs"]),
}
METRICS = dict(count="Görev sayısı", minutes="Uçuş süresi", alive="Bulunan/kurtarılan canlı",
               dead="Ulaşılan cenaze", organs="Organ nakli görevi", animals="Bulunan hayvan")

def choice(label, options):
    return forms.ChoiceField(label=label, choices=options.items())

def char(label, required=True):
    return forms.CharField(label=label, max_length=120, required=required)

def count(label, maximum=100000000):
    return forms.IntegerField(label=label, required=False, min_value=0, max_value=maximum)

def date(label):
    return forms.DateField(label=label, widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))

def fields(section, category="drone"):
    device = {"number": char("Envanter numarası"), "brand": char("Marka"), "model": char("Model"),
              "active": choice("Envanter durumu", {"yes": "Aktif", "no": "Pasif"}),
              "hgys": choice("HGYS durumu", HGYS)}
    return {
        "tasks": {"category": choice("Görev türü", TASKS), "year": forms.ModelChoiceField(queryset=Year.objects.order_by("-value"), label="Görev yılı", empty_label="Görev yılı seçin"),
                  "agency": char("Kurumu"), "count": count(METRICS["count"]), "hours": count("Uçuş saati", 1000000),
                  "minutes_part": count("Ek dakika", 59), "alive": count(METRICS["alive"]), "dead": count(METRICS["dead"]),
                  **({"animals": count(METRICS["animals"])} if category == "drone" else {}),
                  **({"organs": count(METRICS["organs"])} if category == "airplane" else {})},
        "declaration": {"device": choice("Envanter türü", {"drone": "Dron", "camera": "Kask kamerası"}),
                        "purchase_budget": forms.DecimalField(label="Alınış bütçesi (TL)", required=False,
                                                              min_value=0, max_digits=14, decimal_places=2),
                        "brand": char("Marka", False), "model": char("Model", False),
                        "description": forms.CharField(label="Açıklama", required=False, max_length=1000,
                                                       widget=forms.Textarea(attrs={"rows": 3})),
                        "status": choice("Bildirim durumu", {"reported": "Envanter durumu bildirildi", "unknown": "Henüz bildirilmedi"})},
        "drone": {**device, "fault": char("Arıza açıklaması", False)},
        "camera": device,
        "incident": {"drone": char("Dron envanter numarası"), "date": date("Olay tarihi"),
                     "description": char("Açıklama"), "outcome": choice("Sonuç", OUTCOMES)},
        "funds": {"date": date("Gönderim tarihi"), "year": forms.IntegerField(label="Mali yıl", min_value=1900, max_value=9999),
                  "amount": forms.DecimalField(label="Tutar (TL)", min_value=0, max_digits=14, decimal_places=2),
                  "kind": choice("Ödenek türü", FUNDS),
                  "source": forms.ChoiceField(label="Ödenek şekli", choices=[("", "Seçiniz"), *FUND_SOURCES.items()], required=False),
                  "drone": char("Dron envanter numarası", False),
                  "incident": forms.IntegerField(label="Kaza kırım kayıt numarası", min_value=1, required=False)},
        "equipment": {key: choice(label, PRESENCE) for key, label in EQUIPMENT.items()},
        "operator": {"name": char("Ad soyad"), "identifier": char("Kurum içi tanımlayıcı"),
                     "active": choice("Aktiflik", {"yes": "Aktif", "no": "Pasif"}),
                     "licenses": forms.MultipleChoiceField(label="Ehliyet sınıfları", choices=LICENSES, required=False,
                                                          widget=forms.CheckboxSelectMultiple)},
    }[section]

class RecordForm(forms.Form):
    def __init__(self, section, units, *args, category="drone", administrator=False, editing=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["unit"] = forms.ModelChoiceField(label="Sorumlu birim", queryset=units)
        self.fields.update(fields(section, category))
        if section == "equipment":
            for key in EQUIPMENT:
                self.initial.setdefault(key, "unknown")
        if section == "funds" and not editing:
            self.fields["source"].required = True
        if section == "tasks":
            self.fields["category"].choices = [(category, TASKS[category])]
            self.fields["category"].initial = category
        if editing:
            self.fields["version"] = forms.IntegerField(widget=forms.HiddenInput, min_value=1)
        if administrator and editing:
            self.fields["reason"] = char("İşlem gerekçesi")
