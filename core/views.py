from datetime import date
from decimal import Decimal
from io import BytesIO
from urllib.parse import urlencode
from functools import wraps

from django import forms
from django.contrib import messages
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import UserCreationForm
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from openpyxl import Workbook

from .models import Audit, Profile, Province, Unit, Year
from .schema import EQUIPMENT, METRICS, SECTIONS, TASKS, RecordForm, fields
from .services import Conflict, audit, records_for, save_record, summarize, units_for

User = get_user_model()
def admin_required(view):
    @login_required
    @wraps(view)
    def authorized(request, *args, **kwargs):
        if not (request.user.is_staff or request.user.is_superuser):
            raise PermissionDenied()
        return view(request, *args, **kwargs)
    return authorized

class Registration(UserCreationForm):
    name = forms.CharField(label="Ad soyad", max_length=150)
    email = forms.EmailField(label="Kurumsal e-posta", max_length=150)
    unit = forms.CharField(label="İl ve birim", max_length=150)
    class Meta:
        model = User
        fields = ()

    def clean_email(self):
        email = self.cleaned_data["email"].lower()
        if settings.REGISTRATION_DOMAINS and email.rsplit("@", 1)[-1] not in settings.REGISTRATION_DOMAINS:
            raise ValidationError("Kurumunuzun e-posta adresini kullanın.")
        if len(email) > 150 or User.objects.filter(username=email).exists():
            raise ValidationError("Bu adresle yeni bir kayıt açılamıyor.")
        return email

def register(request):
    form = Registration(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                user = form.save(commit=False)
                user.username = user.email = form.cleaned_data["email"]
                user.first_name = form.cleaned_data["name"]
                user.is_active = False
                user.save()
                Profile.objects.create(user=user, requested_unit=form.cleaned_data["unit"])
        except IntegrityError:
            form.add_error("email", "Bu adresle yeni bir kayıt açılamıyor.")
        else:
            messages.success(request, "Kayıt talebiniz yöneticiye iletildi.")
            return redirect("login")
    return render(request, "form.html", {"title": "Personel kayıt talebi", "form": form, "button": "Talep gönder"})

class AccessForm(forms.Form):
    role = forms.ChoiceField(label="Yetki", choices=[("user", "Kullanıcı"), ("admin", "Admin")], required=False)
    headquarters = forms.BooleanField(label="Başkanlık · tüm illeri görüntüleme ve veri girişi", required=False)
    units = forms.ModelMultipleChoiceField(label="Yetkili il ve birimler", queryset=Unit.objects.none(), required=False)
    active = forms.BooleanField(label="Hesap etkin", required=False)

@admin_required
def accounts(request, pk=None):
    profiles = Profile.objects.select_related("user").exclude(user__is_superuser=True)
    if not request.user.is_superuser:
        profiles = profiles.exclude(user__is_staff=True)
    if pk is None:
        return render(request, "accounts.html", {"profiles": profiles.order_by("user__first_name")})
    profile = get_object_or_404(profiles, user_id=pk)
    form = AccessForm(request.POST or None, initial={
        "units": profile.units.all(), "active": profile.user.is_active,
        "role": "admin" if profile.user.is_staff else "user", "headquarters": profile.headquarters,
    })
    if not request.user.is_superuser:
        form.fields["role"].choices = [("user", "Kullanıcı")]
    form.fields["units"].queryset = Unit.objects.order_by("province__order", "name")
    if request.method == "POST" and form.is_valid():
        active = form.cleaned_data["active"]
        administrator = form.cleaned_data["role"] == "admin"
        headquarters = form.cleaned_data["headquarters"]
        selected = list(form.cleaned_data["units"])
        if active and not (selected or administrator or headquarters):
            form.add_error("units", "Etkin kullanıcı için bir il birimi veya Başkanlık seçin.")
        else:
            with transaction.atomic():
                account = User.objects.select_for_update().get(pk=pk)
                if account.is_superuser or (account.is_staff and not request.user.is_superuser):
                    raise PermissionDenied()
                profile.refresh_from_db(fields=["headquarters"])
                before = {"etkin": account.is_active, "admin": account.is_staff, "başkanlık": profile.headquarters,
                          "birimler": list(profile.units.values_list("pk", flat=True))}
                account.is_active = active
                account.is_staff = administrator
                account.save(update_fields=["is_active", "is_staff"])
                profile.headquarters = headquarters
                profile.save(update_fields=["headquarters"])
                profile.units.set(selected)
                audit(request.user, f"kullanıcı/{pk}", "Yetki değişikliği", before,
                      {"etkin": active, "admin": administrator, "başkanlık": headquarters,
                       "birimler": [unit.pk for unit in selected]})
            return redirect("accounts")
    return render(request, "form.html", {"title": profile.user.get_full_name(), "form": form, "button": "Yetkiyi kaydet"})

@admin_required
def manage_units(request):
    form = forms.Form(request.POST or None)
    form.fields["province"] = forms.ModelChoiceField(queryset=Province.objects.all(), label="İl")
    form.fields["name"] = forms.CharField(label="Birim adı", max_length=120)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            unit, created = Unit.objects.get_or_create(province=form.cleaned_data["province"], name=form.cleaned_data["name"])
            if created:
                audit(request.user, f"birim/{unit.pk}", "Oluştur", current={"ad": unit.name}, unit=unit)
        messages.success(request, "Birim yetki atamak için kullanılabilir.")
        return redirect("units")
    return render(request, "form.html", {"title": "İl birimi ekle", "form": form, "button": "Birimi kaydet"})

@admin_required
def years(request):
    form = forms.Form(request.POST or None)
    form.fields["year"] = forms.IntegerField(label="Yeni görev yılı", min_value=1900, max_value=9999)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            year, created = Year.objects.get_or_create(value=form.cleaned_data["year"])
            if created:
                audit(request.user, f"yıl/{year.pk}", "Oluştur", current={"yıl": year.pk})
        messages.success(request, "Görev yılı kullanılabilir.")
        return redirect("years")
    return render(request, "form.html", {"title": "Görev yılları", "form": form, "button": "Yıl ekle",
                                        "summary": ", ".join(str(y) for y in Year.objects.order_by("value"))})

@admin_required
def history(request):
    page = Paginator(Audit.objects.select_related("actor", "unit"), 50).get_page(request.GET.get("page"))
    return render(request, "history.html", {"events": page, "page": page})

def default_task_year():
    current = timezone.localdate().year
    return str(Year.objects.filter(pk__lte=current).order_by("-pk").values_list("pk", flat=True).first() or "")


def display(section, data):
    definitions = fields(section, data.get("category"))
    result = []
    for name, field in definitions.items():
        if name in {"hours", "minutes_part"}:
            if name == "hours":
                minutes = data.get("minutes")
                result.append((METRICS["minutes"], "Bildirilmedi" if minutes is None else f"{minutes // 60} sa {minutes % 60} dk"))
            continue
        value = data.get(name)
        if isinstance(field, forms.ChoiceField):
            choices = dict(field.choices)
            if isinstance(value, list):
                value = ", ".join(choices.get(item, item) for item in value)
            elif not isinstance(field, forms.ModelChoiceField):
                value = choices.get(value, value)
        result.append((field.label, value if value is not None and value != "" else "Bildirilmedi"))
    return result

@login_required
@never_cache
def province_detail(request, code, section="tasks"):
    if section not in SECTIONS:
        raise Http404()
    units = units_for(request.user).filter(province_id=code)
    if not request.user.is_superuser and not units.exists():
        raise Http404()
    province = get_object_or_404(Province, pk=code)
    qs = records_for(request.user).filter(unit__province=province, section=section).order_by("-updated_at")
    filter_year = request.GET.get("year")
    if filter_year is None or (filter_year and filter_year not in {str(y.pk) for y in Year.objects.all()}):
        filter_year = default_task_year()
    if section == "tasks" and filter_year.isdigit():
        qs = qs.filter(data__year=int(filter_year))
    selected_unit = request.GET.get("unit", "")
    if selected_unit.isdigit():
        qs = qs.filter(unit_id=int(selected_unit))
    if request.GET.get("archive") != "1":
        qs = qs.filter(archived=False)
    if section == "tasks":
        for field in ("agency", "category"):
            if request.GET.get(field):
                qs = qs.filter(**{f"data__{field}": request.GET[field]})
    detail_filters = {"province": code}
    if selected_unit.isdigit():
        detail_filters["unit"] = selected_unit
    for field in ("year", "agency", "category"):
        value = filter_year if field == "year" else request.GET.get(field)
        if value:
            detail_filters[field] = value
    task_totals, _, breakdown, per_province, _, _ = summarize(request.user, detail_filters)
    summary_keys = {
        "drone": ["drone", "drone_hgys"], "camera": ["camera", "camera_hgys"],
        "incident": ["incidents", "damaged"], "operator": ["operators"], "funds": ["funds"],
    }
    relevant = [(HEADLINE[k], per_province.get(code, {}).get(k)) for k in summary_keys.get(section, [])]
    if section == "tasks":
        for name, label in METRICS.items():
            value = task_totals.get(name)
            if name == "minutes" and value is not None:
                value = f"{value // 60} sa {value % 60} dk"
            relevant.append((label, value))
    group_keys = {
        "drone": ["drone_hgys", "drone_model"], "camera": ["camera_hgys", "camera_model"],
        "incident": ["outcome"], "operator": ["licenses"], "funds": ["funds", "fund_sources"], "equipment": list(EQUIPMENT),
    }
    details_groups = [(GROUPS[k], breakdown[k].items()) for k in group_keys.get(section, []) if k in breakdown]
    entries = [(row, display(section, row.data)) for row in qs]
    return render(request, "province.html", {"province": province, "section": section, "sections": SECTIONS.items(),
                  "task_types": TASKS.items(), "years": Year.objects.order_by("-value"), "year": filter_year,
                  "units": units, "selected_unit": selected_unit, "entries": entries, "latest": qs.first(),
                  "summary_cards": relevant, "detail_groups": details_groups})

@login_required
@never_cache
def edit(request, code, section, pk=None):
    if section not in SECTIONS:
        raise Http404()
    units = units_for(request.user).filter(province_id=code)
    if not units.exists():
        raise Http404()
    province = get_object_or_404(Province, pk=code)
    record = get_object_or_404(records_for(request.user), pk=pk, unit__in=units, section=section) if pk else None
    category = (record.data["category"] if record else request.GET.get("category", "drone")) if section == "tasks" else None
    if section == "tasks" and category not in TASKS:
        raise Http404()
    initial = {}
    if section == "tasks" and not record:
        selected_year = request.GET.get("year")
        initial["year"] = default_task_year() if selected_year is None else selected_year
        if request.GET.get("unit"):
            initial["unit"] = request.GET["unit"]
        if request.GET.get("agency"):
            initial["agency"] = request.GET["agency"]
    if record:
        initial = {**record.data, "unit": record.unit_id, "version": record.version}
        minutes = record.data.get("minutes")
        if minutes is not None:
            initial["hours"], initial["minutes_part"] = divmod(minutes, 60)
    form = RecordForm(section, units, request.POST or None, category=category, initial=initial,
                      administrator=request.user.is_staff or request.user.is_superuser, editing=bool(record))
    current = attempted = None
    status = 200
    if request.method == "POST" and form.is_valid():
        data = dict(form.cleaned_data)
        unit, version, reason = data.pop("unit"), data.pop("version", None), data.pop("reason", "")
        archive = request.POST.get("action") == "archive"
        if section == "tasks":
            hours, part = data.pop("hours"), data.pop("minutes_part")
            data["minutes"] = None if hours is None and part is None else (hours or 0) * 60 + (part or 0)
            data["year"] = data["year"].pk
        data = {name: value.isoformat() if isinstance(value, date) else str(value) if isinstance(value, Decimal)
                else value for name, value in data.items()}
        try:
            save_record(request.user, section, unit, data, pk, version, reason, archive)
        except Conflict as conflict:
            current = display(section, conflict.current)
            attempted = display(section, data)
            form.add_error(None, "Kayıt değişti. Değerleri karşılaştırıp güncel kaydı yeniden açın.")
            status = 409
        except IntegrityError:
            form.add_error(None, "Aynı kimlikte bir kayıt zaten bulunuyor. Arşivi de kontrol edin.")
        except ValidationError as error:
            form.add_error(None, error)
        else:
            messages.success(request, "Kayıt arşivlendi." if archive else "Kayıt güncellendi.")
            target = reverse("province", args=[code, section])
            if section == "tasks":
                target += "?" + urlencode({"year": data["year"]})
            return redirect(target)
    return render(request, "form.html", {"title": f"{province} · {SECTIONS[section]}" + (f" · {record.data['year']}" if record and section == "tasks" else ""), "form": form,
                  "button": "Kaydet", "record": record, "current": current, "attempted": attempted,
                  "reload_url": request.path,
                  "summary": "Dron olarak sınıflandırılan bir görevi İHA başlığına tekrar eklemeyin." if section == "tasks" else ""}, status=status)

HEADLINE = {"drone": "Aktif dron", "camera": "Aktif kask kamerası",
            "drone_hgys": "HGYS’ye bağlı dron", "camera_hgys": "HGYS’ye bağlı kamera",
            "incidents": "Kaza kırım olayı", "damaged": "Kaza kırıma uğrayan dron", "operators": "Aktif operatör", "funds": "Gönderilen ödenek (TL)"}
GROUPS = {"drone_model": "Dron marka ve model", "camera_model": "Kask kamerası marka ve model",
          "outcome": "Kaza kırım sonucu", "funds": "Mali yıl ve ödenek türü",
          "fund_sources": "Ödenek şekli", **EQUIPMENT, "licenses": "Ehliyet sınıfı",
          "drone_hgys": "Dron bağlantı durumu", "camera_hgys": "Kamera bağlantı durumu"}
MAP_METRICS = ("drone", "camera", "drone_hgys", "camera_hgys")
REPORT_COLUMNS = {**{f"task_{name}": label for name, label in METRICS.items()}, **HEADLINE}
REPORT_COLUMNS["task_minutes"] = "Uçuş süresi (dakika)"

def report_form(request, provinces, units):
    query = request.GET.copy()
    if "year" not in query:
        query["year"] = default_task_year()
    if query.get("metric") in {"ready", "hgys"}:
        query["metric"] = "drone"
    form = forms.Form(query)
    form.fields["province"] = forms.ChoiceField(label="İl", required=False, choices=[("", "Tümü"), *[(p.pk, p.name) for p in provinces]])
    form.fields["unit"] = forms.ChoiceField(label="Birim", required=False, choices=[("", "Tümü"), *[(str(u.pk), str(u)) for u in units]])
    form.fields["year"] = forms.ChoiceField(label="Görev yılı", required=False, choices=[("", "Tüm yıllar"), *[(str(y.pk), y.pk) for y in Year.objects.order_by("-value")]])
    agencies = sorted({row.data["agency"] for row in records_for(request.user).filter(section="tasks", archived=False)})
    form.fields["agency"] = forms.ChoiceField(label="Kurum", required=False, choices=[("", "Tümü"), *[(a, a) for a in agencies]])
    form.fields["category"] = forms.ChoiceField(label="Görev türü", required=False, choices=[("", "Tümü"), *TASKS.items()])
    form.fields["fiscal"] = forms.IntegerField(label="Mali yıl", required=False, min_value=1900, max_value=9999)
    form.fields["metric"] = forms.ChoiceField(label="Harita göstergesi", required=False, choices=[(k, HEADLINE[k]) for k in MAP_METRICS])
    return form

def write_row(sheet, values):
    sheet.append(list(values))
    for cell in sheet[sheet.max_row]:
        if isinstance(cell.value, str):
            cell.data_type = "s"

def export_workbook(province_rows, task_totals, totals, groups):
    book = Workbook()
    sheet = book.active
    sheet.title = "İl icmali"
    write_row(sheet, ["İl kodu", "İl", *REPORT_COLUMNS.values()])
    for province, metrics in province_rows:
        write_row(sheet, [province.pk, province.name, *[metrics.get(k) for k in REPORT_COLUMNS]])
    summary = book.create_sheet("Genel icmal")
    write_row(summary, ["Gösterge", "Değer"])
    for k, label in REPORT_COLUMNS.items():
        value = task_totals.get(k[5:]) if k.startswith("task_") else totals.get(k, 0)
        write_row(summary, [label, value])
    details = book.create_sheet("Dağılımlar")
    write_row(details, ["Grup", "Açıklama", "Değer"])
    for name, values in groups.items():
        for label, value in values.items():
            write_row(details, [GROUPS[name], label, value])
    for page in book:
        page.freeze_panes = "A2"
        page.auto_filter.ref = page.dimensions
    buffer = BytesIO()
    book.save(buffer)
    return HttpResponse(buffer.getvalue(), content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": 'attachment; filename="afad-icmal.xlsx"'})

@login_required
@never_cache
def dashboard(request):
    units = units_for(request.user).order_by("province__order", "name").select_related("province")
    provinces = list(Province.objects.all() if request.user.is_superuser else Province.objects.filter(pk__in=units.values("province_id")))
    form = report_form(request, provinces, units)
    valid = form.is_valid()
    filters = {k: str(v) for k, v in form.cleaned_data.items() if v not in (None, "")} if valid else {}
    tasks, totals, groups, per_province, reporting, latest = summarize(request.user, filters)
    selected = [p for p in provinces if (not filters.get("province") or p.pk == filters["province"])
                and (not filters.get("unit") or any(str(u.pk) == filters["unit"] and u.province_id == p.pk for u in units))]
    rows = [(p, per_province.get(p.pk, {})) for p in selected]
    if request.GET.get("export") == "1":
        if not (request.user.is_staff or request.user.is_superuser):
            raise PermissionDenied()
        if not valid:
            return HttpResponse("Geçersiz rapor filtresi", status=400)
        return export_workbook(rows, tasks, totals, groups)
    metric = filters.get("metric", "drone")
    selected_year = form.cleaned_data["year"] if valid else default_task_year()
    detail_filters = urlencode({"year": selected_year, **{
        k: filters[k] for k in ("unit", "agency", "category") if k in filters
    }})
    map_data = {p.pk: {"name": p.name, "value": data.get(metric),
                       "url": reverse("province", args=[p.pk, "tasks"]) + ("?" + detail_filters if detail_filters else "")}
                for p, data in rows}
    editable_provinces = {unit.province_id for unit in units}
    summary_rows = [
        (p, [data.get(key) for key in REPORT_COLUMNS], map_data[p.pk]["url"], p.pk in editable_provinces)
        for p, data in rows
    ]
    task_cards = [(label, tasks.get(name)) for name, label in METRICS.items()]
    minutes = tasks.get("minutes")
    task_cards[1] = (METRICS["minutes"], None if minutes is None else f"{minutes // 60} sa {minutes % 60} dk")
    task_cards[0] = ("Toplam hava operasyonu · dört görev türünün toplamı", tasks.get("count"))
    cards = [(label, totals.get(k, 0)) for k, label in HEADLINE.items()]
    return render(request, "dashboard.html", {"filter": form, "map_data": map_data, "map_rows": map_data.values(),
                  "metric": HEADLINE[metric], "selected_year": selected_year, "task_cards": task_cards, "cards": cards, "reporting": reporting,
                  "latest": latest, "groups": [(GROUPS[k], v.items()) for k, v in groups.items()],
                  "export_query": request.GET.urlencode(), "summary_rows": summary_rows,
                  "columns": REPORT_COLUMNS.values()})
