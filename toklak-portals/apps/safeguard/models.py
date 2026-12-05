"""Child pickup security, consent records and data-protection (NDPA) requests."""
from django.conf import settings
from django.db import models

from apps.core.models import TenantScopedModel

USER = settings.AUTH_USER_MODEL


class PickupPerson(TenantScopedModel):
    """Someone other than a linked guardian who may collect a child (driver, aunt…)."""
    PENDING, APPROVED, REVOKED = "pending", "approved", "revoked"
    student = models.ForeignKey("students.Student", on_delete=models.CASCADE, related_name="pickup_people")
    full_name = models.CharField(max_length=120)
    relationship = models.CharField(max_length=60)
    phone = models.CharField(max_length=30, blank=True)
    photo = models.ForeignKey("core.StoredFile", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    status = models.CharField(max_length=10, default=PENDING)
    requested_by = models.ForeignKey(USER, null=True, on_delete=models.SET_NULL, related_name="+")
    decided_by = models.ForeignKey(USER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    note = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["status", "full_name"]


class PickupCode(TenantScopedModel):
    """One-time code a parent creates for today, e.g. for a relative not on the list."""
    student = models.ForeignKey("students.Student", on_delete=models.CASCADE, related_name="+")
    code = models.CharField(max_length=6)
    for_name = models.CharField(max_length=120)
    valid_on = models.DateField()
    created_by = models.ForeignKey(USER, null=True, on_delete=models.SET_NULL, related_name="+")
    used_at = models.DateTimeField(null=True, blank=True)


class PickupLog(TenantScopedModel):
    student = models.ForeignKey("students.Student", on_delete=models.CASCADE, related_name="pickups")
    collected_by = models.CharField(max_length=120)
    method = models.CharField(max_length=10, choices=[("guardian", "Linked guardian"), ("list", "Approved person"),
                                                      ("code", "One-time code")])
    verified_by = models.ForeignKey(USER, null=True, on_delete=models.SET_NULL, related_name="+")
    note = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-created_at"]


class Consent(TenantScopedModel):
    """Append-only: the latest record for (student, kind) is the current choice."""
    KINDS = [("photos", "Photos/videos of my child shared with families in the app"),
             ("publicity", "Photos of my child on the school's website or social media"),
             ("ai", "Omega (AI) may use my child's school records to answer staff questions")]
    student = models.ForeignKey("students.Student", on_delete=models.CASCADE, related_name="consents")
    kind = models.CharField(max_length=12, choices=KINDS)
    granted = models.BooleanField()
    recorded_by = models.ForeignKey(USER, null=True, on_delete=models.SET_NULL, related_name="+")
    method = models.CharField(max_length=20, default="portal")  # portal / paper form / in person
    note = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-created_at"]


class DataRequest(TenantScopedModel):
    KINDS = [("access", "A copy of my data"), ("correction", "Correct my data"), ("deletion", "Delete my data"),
             ("objection", "Stop a use of my data")]
    OPEN, DONE, REFUSED = "open", "done", "refused"
    user = models.ForeignKey(USER, null=True, on_delete=models.SET_NULL, related_name="+")
    kind = models.CharField(max_length=12, choices=KINDS)
    details = models.TextField()
    status = models.CharField(max_length=10, default=OPEN)
    response = models.TextField(blank=True)
    handled_by = models.ForeignKey(USER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    handled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["status", "-created_at"]
