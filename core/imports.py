from collections import Counter
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from zipfile import BadZipFile, ZipFile
from secrets import token_urlsafe
from xml.etree.ElementTree import ParseError

from django import forms
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.shortcuts import redirect, render
from openpyxl import load_workbook
from openpyxl.utils import get_column_letter
from openpyxl.utils.exceptions import InvalidFileException

from .models import Province, Record, Unit, Year
from .schema import TASK_COLUMNS, TASKS
from .services import Conflict, audit, identity_for, key, save_record
from .views import admin_required

class Upload(forms.Form):
    workbook = forms.FileField(label="Görev takip dosyası (.xlsx)", widget=forms.ClearableFileInput(attrs={"accept": ".xlsx"}))

def cell_number(value, is_hours):
    if isinstance(value, bool):
        raise ValueError
    number = Decimal(str(value))
    if not number.is_finite() or not 0 <= number <= (1000000 if is_hours else 100000000):
        raise ValueError
    if is_hours:
        return int((number * 60).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    if number != number.to_integral_value():
        raise ValueError
    return int(number)

def inspect_workbook(upload):
    if upload.size > 5 * 1024 * 1024 or not upload.name.lower().endswith(".xlsx"):
        raise ValidationError("5 MB altındaki bir .xlsx dosyası yükleyin.")
    with ZipFile(upload) as archive:
        if sum(member.file_size for member in archive.infolist()) > 30 * 1024 * 1024:
            raise ValidationError("Açılmış çalışma kitabı boyutu sınırı aşıyor.")
    upload.seek(0)
    book = load_workbook(upload, read_only=True, data_only=False, keep_links=False)
    try:
        return parse_sheets(book)
    finally:
        book.close()

def parse_sheets(book):
    errors, warnings, pending = [], [], []
    allowed_years = set(Year.objects.values_list("pk", flat=True))
    provinces = {key(p.name): p for p in Province.objects.all()}
    if "afyonkarahisar" in provinces:
        provinces["afyon"] = provinces["afyonkarahisar"]
    units = {u.province_id: u for u in Unit.objects.filter(name="İl AFAD Müdürlüğü")}
    existing = {r.identity: r for r in Record.objects.filter(section="tasks").select_related("unit")}
    seen = set()
    for sheet in book:
        if not sheet.title.isdigit() or int(sheet.title) not in allowed_years:
            errors.append(f"{sheet.title} · A1: tanımlı görev yılı bulunamadı.")
            continue
        year = int(sheet.title)
        for i, row in enumerate(sheet.iter_rows(min_row=4, max_row=86, max_col=24, values_only=True), 4):
            if i == 86:
                if any(item not in ("", None) for item in row):
                    warnings.append(f"{year} · 86. satır: açıklamasız değerler aktarılmaz.")
                continue
            if i == 85:
                continue
            province = provinces.get(key(row[1])) if row[1] else None
            if not province or province.pk not in units:
                errors.append(f"{year} · B{i}: il veya varsayılan il müdürlüğü bulunamadı.")
                continue
            for category, (start, names) in TASK_COLUMNS.items():
                cells = row[start - 1:start - 1 + len(names)]
                if all(v is None or v == "" for v in cells):
                    continue
                unit = units[province.pk]
                data = {"year": year, "category": category}
                valid = True
                for col, name, value in zip(range(start, start + len(names)), names, cells):
                    address = f"{year} · {get_column_letter(col)}{i}"
                    if name == "agency":
                        if not isinstance(value, str) or not value.strip() or len(value.strip()) > 120 or value.startswith("="):
                            errors.append(f"{address}: kurum adı gerekli.")
                            valid = False
                        else:
                            data[name] = value.strip()
                    elif value in (None, ""):
                        data[name] = None
                    else:
                        try:
                            data[name] = cell_number(value, name == "minutes")
                        except (ValueError, InvalidOperation):
                            errors.append(f"{address}: geçerli bir negatif olmayan sayı girin.")
                            valid = False
                if not valid:
                    continue
                identity = identity_for("tasks", unit, data)
                if identity in seen:
                    errors.append(f"{year} · B{i}: mükerrer görev kaydı.")
                    continue
                seen.add(identity)
                old = existing.get(identity)
                # Retain existing reported values where the source workbook has blank cells.
                if old:
                    data = {name: old.data.get(name) if value is None else value for name, value in data.items()}
                    unit = old.unit
                status = "Yeni kayıt" if old is None else "Değişiklik yok" if old.data == data and not old.archived else "Güncelleme"
                pending.append({"unit": unit.pk, "province": province.name, "label": TASKS[category],
                                "year": year, "row": i, "data": data, "status": status,
                                "before": old.data if old else None,
                                "id": old.pk if old else None, "version": old.version if old else None})
    return errors, warnings, pending

@admin_required
def upload(request):
    form = Upload(request.POST or None, request.FILES or None)
    errors, warnings, pending = [], [], []
    token = ""
    confirm = forms.CharField(label="Aktarım gerekçesi", max_length=120)
    if request.method == "POST" and request.POST.get("confirm") == "yes":
        staged = request.session.get("afad_import")
        approval = forms.Form(request.POST)
        approval.fields["reason"] = confirm
        if staged and staged["token"] == request.POST.get("token") and approval.is_valid():
            request.session.pop("afad_import", None)
            staged = staged["rows"]
            try:
                with transaction.atomic():
                    for item in staged:
                        if item["status"] != "Değişiklik yok":
                            save_record(request.user, "tasks", Unit.objects.get(pk=item["unit"]),
                                        item["data"], item["id"], item["version"], approval.cleaned_data["reason"])
                    counts = Counter(item["status"] for item in staged)
                    audit(request.user, "Excel", "İçe aktarma", current=dict(counts),
                          reason=approval.cleaned_data["reason"])
            except (Conflict, IntegrityError, ValidationError):
                errors.append("Veriler önizlemeden sonra değişti. Dosyayı yeniden önizleyin.")
            else:
                messages.success(request, f"Excel aktarımı tamamlandı. {counts['Yeni kayıt']} yeni, "
                                 f"{counts['Güncelleme']} güncellenen, {counts['Değişiklik yok']} değişmeyen görev kaydı.")
                return redirect("upload")
        else:
            errors.append("Geçerli bir önizleme ve aktarım gerekçesi gerekli.")
    elif request.method == "POST" and form.is_valid():
        request.session.pop("afad_import", None)
        try:
            errors, warnings, pending = inspect_workbook(form.cleaned_data["workbook"])
        except (ValidationError, BadZipFile, InvalidFileException, OSError, ValueError, KeyError, ParseError) as exc:
            errors.append(exc.message if isinstance(exc, ValidationError) else "Excel dosyası okunamadı.")
        if pending and not errors:
            token = token_urlsafe(24)
            request.session["afad_import"] = {"token": token, "rows": pending}
    return render(request, "upload.html", {"form": form, "errors": errors, "warnings": warnings, "pending": pending, "token": token,
                  "new_count": sum(row["status"] == "Yeni kayıt" for row in pending),
                  "update_count": sum(row["status"] == "Güncelleme" for row in pending),
                  "unchanged_count": sum(row["status"] == "Değişiklik yok" for row in pending)})
