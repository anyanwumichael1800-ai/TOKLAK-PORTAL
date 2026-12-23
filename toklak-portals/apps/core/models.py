import uuid

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import models


class TimeStampedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class TenantScopedQuerySet(models.QuerySet):
    def for_school(self, school):
        if school is None:
            return self.none()
        return self.filter(school=school)


class TenantScopedModel(TimeStampedModel):
    """Base for every record that belongs to one school.

    Always query through `Model.objects.for_school(request.school)`; the school
    comes from TenantMiddleware (server-verified), never from request params.
    """

    school = models.ForeignKey("tenants.School", on_delete=models.CASCADE, related_name="+")

    objects = TenantScopedQuerySet.as_manager()

    class Meta:
        abstract = True


class AuditLog(models.Model):
    """Append-only record of important actions. Rows cannot be edited or deleted
    through the ORM."""

    school = models.ForeignKey(
        "tenants.School", null=True, blank=True, on_delete=models.SET_NULL, related_name="audit_logs"
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="audit_actions"
    )
    actor_email = models.EmailField(blank=True)  # preserved even if the user is deleted
    action = models.CharField(max_length=100, db_index=True)
    target_type = models.CharField(max_length=100, blank=True)
    target_id = models.CharField(max_length=64, blank=True)
    summary = models.CharField(max_length=255, blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["school", "-created_at"])]

    def __str__(self):
        return f"{self.created_at:%Y-%m-%d %H:%M} {self.action}"

    def save(self, *args, **kwargs):
        if self.pk is not None:
            raise PermissionDenied("Audit log entries are immutable.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionDenied("Audit log entries cannot be deleted.")


class EmailLog(models.Model):
    """One row per email the platform tried to send (for the owner's usage meter)."""

    to_domain = models.CharField(max_length=120, blank=True)  # domain only: no personal addresses in logs
    subject = models.CharField(max_length=200)
    sent = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)


class StoredFile(models.Model):
    """A private uploaded file. Access is decided by what it's attached to."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    school = models.ForeignKey("tenants.School", on_delete=models.CASCADE, related_name="files")
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    purpose = models.CharField(max_length=20)  # "message", "activity", ...
    original_name = models.CharField(max_length=150)
    content_type = models.CharField(max_length=120)  # Office types are ~75 chars
    kind = models.CharField(max_length=10)  # image / pdf / video
    size = models.PositiveIntegerField()
    storage_key = models.CharField(max_length=200, unique=True)
    sha256 = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["school", "purpose"])]


class IntegrationEvent(models.Model):
    """Integration log: connection checks and incoming webhooks. Never holds secrets or personal data."""
    CHECK, WEBHOOK = "check", "webhook"
    provider = models.CharField(max_length=30, db_index=True)
    kind = models.CharField(max_length=8, choices=[(CHECK, "Connection check"), (WEBHOOK, "Webhook received")])
    ok = models.BooleanField()
    detail = models.CharField(max_length=200, blank=True)
    by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
