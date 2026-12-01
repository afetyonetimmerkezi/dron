from collections import Counter, defaultdict
from decimal import Decimal
import unicodedata
from hashlib import sha256
from django.core.exceptions import ValidationError
from django.db import transaction
from .models import Audit, Province, Record, Unit
from .schema import FUNDS, HGYS, METRICS, OUTCOMES, PRESENCE, WORK

def key(value):
    value = str(value).strip().replace("ı", "i").casefold()
    return "".join(c for c in unicodedata.normalize("NFKD", value) if not unicodedata.combining(c))

def units_for(user):
    if user.is_superuser:
        return Unit.objects.all()
    return Unit.objects.filter(profile__user=user)

def records_for(user):
    return Record.objects.filter(unit__in=units_for(user)).select_related("unit__province", "updated_by")

def snapshot(record):
    return {"birim": record.unit_id, "sürüm": record.version, "arşiv": record.archived, **record.data}

def audit(actor, target, operation, previous=None, current=None, unit=None, reason=""):
    Audit.objects.create(actor=actor, target=target, operation=operation, previous=previous,
                         current=current, unit=unit, reason=reason)

class Conflict(Exception):
    def __init__(self, current):
        self.current = current

def identity_for(section, unit, data):
    if section == "tasks":
        agency = sha256(key(data["agency"]).encode()).hexdigest()
        return f"{unit.province_id}:{data['year']}:{data['category']}:{agency}"
    if section in {"drone", "camera"}:
        return key(data["number"])
    if section == "operator":
        return key(data["identifier"])
    if section == "declaration":
        return f"{unit.pk}:{data['device']}"
    if section == "equipment":
        return str(unit.pk)
    return None

@transaction.atomic
def save_record(actor, section, unit, data, record_id=None, version=None, reason="", archive=False):
    allowed = units_for(actor)
    if not allowed.filter(pk=unit.pk).exists():
        raise ValidationError("Bu birimde kayıt yetkiniz bulunmuyor.")
    if record_id:
        record = Record.objects.select_for_update().filter(pk=record_id, section=section, unit__in=allowed).first()
        if record is None:
            raise ValidationError("Kayıt artık bu yetki kapsamında bulunmuyor.")
        if version != record.version:
            raise Conflict(snapshot(record))
        previous = snapshot(record)
        record.version += 1
    else:
        previous = None
        record = Record(section=section, created_by=actor)
    drone = incident = None
    if data.get("drone"):
        drone = Record.objects.select_for_update().filter(section="drone", unit=unit,
                                                          identity=key(data["drone"])).first()
        if not drone:
            raise ValidationError("Belirtilen dron bu birimde bulunamadı.")
    if data.get("incident"):
        incident = Record.objects.filter(pk=data["incident"], section="incident", unit=unit, archived=False).first()
        if not incident or (drone and incident.related_drone_id != drone.pk):
            raise ValidationError("Kaza kırım kaydı ve dron eşleşmiyor.")
        drone = incident.related_drone
        data["drone"] = drone.data["number"]
    if previous and (record.unit_id != unit.pk or record.identity != identity_for(section, unit, data)):
        if record.drone_links.exists() or record.incident_links.exists():
            raise ValidationError("Bağlı kayıt bulunan cihaz veya olayın kimliği ve birimi değiştirilemez.")
    record.unit, record.data, record.updated_by = unit, data, actor
    record.identity = identity_for(section, unit, data)
    record.related_drone, record.related_incident = drone, incident
    record.archived = archive
    record.save()
    audit(actor, f"{section}/{record.pk}", "Arşivle" if archive else ("Güncelle" if previous else "Oluştur"),
          previous, snapshot(record), unit, reason)
    return record

def summarize(user, filters):
    rows = records_for(user).filter(archived=False)
    if filters.get("province"):
        rows = rows.filter(unit__province_id=filters["province"])
    if filters.get("unit"):
        rows = rows.filter(unit_id=filters["unit"])
    entries = list(rows)
    scrapped = {r.related_drone_id for r in Record.objects.filter(
        section="incident", archived=False, related_drone__unit__in=units_for(user), data__outcome="scrap")}
    provinces = {}
    task_totals = Counter()
    totals = Counter()
    breakdown = defaultdict(Counter)
    airports = set()
    damaged = set()
    damage_by_province = defaultdict(set)
    latest = None
    for row in entries:
        if row.section == "declaration" and row.data["status"] == "reported":
            province = provinces.setdefault(row.unit.province_id, Counter())
            device = row.data["device"]
            for metric in ([device, f"{device}_hgys", "hgys", "ready"] if device == "drone" else [device, f"{device}_hgys", "hgys"]):
                province.setdefault(metric, 0)
    for row in entries:
        section, data = row.section, row.data
        province = provinces.setdefault(row.unit.province_id, Counter())
        if section == "tasks":
            if any(filters.get(f) and str(data.get(k)) != filters[f]
                   for f, k in [("year", "year"), ("agency", "agency"), ("category", "category")]):
                continue
            if any(data.get(metric) is not None for metric in METRICS):
                airports.add(row.unit.province_id)
            for metric in METRICS:
                if data.get(metric) is not None:
                    task_totals[metric] += data[metric]
                    province[f"task_{metric}"] += data[metric]
        elif section in {"drone", "camera"}:
            province.setdefault(section, 0)
            if section == "drone":
                province.setdefault("ready", 0)
            province.setdefault(f"{section}_hgys", 0)
            province.setdefault("hgys", 0)
            if data["active"] == "yes" and row.pk not in scrapped:
                totals[section] += 1
                province[section] += 1
                breakdown[f"{section}_model"][f"{data['brand']} {data['model']}"] += 1
                breakdown[f"{section}_hgys"][HGYS[data["hgys"]]] += 1
                if data["hgys"] == "yes":
                    totals[f"{section}_hgys"] += 1
                    province[f"{section}_hgys"] += 1
                    province["hgys"] += 1
                if section == "drone":
                    breakdown["work"][WORK[data["work"]]] += 1
                    if data["work"] == "ready":
                        totals["ready"] += 1
                        province["ready"] += 1
        elif section == "incident":
            totals["incidents"] += 1
            province["incidents"] += 1
            breakdown["outcome"][OUTCOMES[data["outcome"]]] += 1
            damaged.add(row.related_drone_id)
            damage_by_province[row.unit.province_id].add(row.related_drone_id)
        elif section == "funds":
            if filters.get("fiscal") and str(data["year"]) != filters["fiscal"]:
                continue
            amount = Decimal(data["amount"])
            totals["funds"] += amount
            province["funds"] += amount
            breakdown["funds"][f"{data['year']} · {FUNDS[data['kind']]}"] += amount
        elif section == "equipment":
            for field in ("bag", "computer"):
                breakdown[field][PRESENCE[data[field]]] += 1
        elif section == "operator" and data["active"] == "yes":
            totals["operators"] += 1
            province["operators"] += 1
            for license_class in data["licenses"]:
                breakdown["licenses"][f"İHA {license_class}"] += 1
        latest = max(latest, row.updated_at) if latest else row.updated_at
    totals["damaged"] = len(damaged)
    totals["hgys"] = totals["drone_hgys"] + totals["camera_hgys"]
    for code, unique in damage_by_province.items():
        provinces[code]["damaged"] = len(unique)
    return task_totals, totals, dict(breakdown), provinces, len(airports), latest
