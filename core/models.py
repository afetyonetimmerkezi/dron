from django.conf import settings
from django.db import models

class Province(models.Model):
    code = models.CharField(max_length=2, primary_key=True)
    name = models.CharField(max_length=50, unique=True)
    order = models.PositiveSmallIntegerField()
    class Meta:
        ordering = ["order"]
    def __str__(self):
        return self.name

class Unit(models.Model):
    province = models.ForeignKey(Province, on_delete=models.PROTECT)
    name = models.CharField(max_length=120)
    class Meta:
        constraints = [models.UniqueConstraint(fields=["province", "name"], name="unique_unit")]
    def __str__(self):
        return f"{self.province} / {self.name}"

class Profile(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    requested_unit = models.CharField(max_length=150)
    units = models.ManyToManyField(Unit, blank=True)
    headquarters = models.BooleanField(default=False)

class Year(models.Model):
    value = models.PositiveSmallIntegerField(primary_key=True)
    def __str__(self):
        return str(self.value)

class Record(models.Model):
    unit = models.ForeignKey(Unit, on_delete=models.PROTECT)
    section = models.CharField(max_length=16)
    identity = models.CharField(max_length=220, null=True, blank=True)
    data = models.JSONField()
    related_drone = models.ForeignKey("self", null=True, on_delete=models.PROTECT, related_name="drone_links")
    related_incident = models.ForeignKey("self", null=True, on_delete=models.PROTECT, related_name="incident_links")
    version = models.PositiveIntegerField(default=1)
    archived = models.BooleanField(default=False)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=["section", "identity"], name="unique_record_identity")]
        indexes = [models.Index(fields=["unit", "section", "archived"])]

class Audit(models.Model):
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    unit = models.ForeignKey(Unit, null=True, on_delete=models.PROTECT)
    target = models.CharField(max_length=150)
    operation = models.CharField(max_length=30)
    previous = models.JSONField(null=True)
    current = models.JSONField(null=True)
    reason = models.CharField(max_length=250, blank=True)
    at = models.DateTimeField(auto_now_add=True)
    class Meta:
        ordering = ["-at", "-pk"]
