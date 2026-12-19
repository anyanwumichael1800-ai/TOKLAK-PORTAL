from django.conf import settings
from django.db import models

from apps.core.models import TenantScopedModel


class FollowUp(TenantScopedModel):
    """A staff note that a flagged student was followed up (call, meeting, extra lessons…)."""
    student = models.ForeignKey("students.Student", on_delete=models.CASCADE, related_name="warning_followups")
    note = models.CharField(max_length=500)
    parents_asked = models.BooleanField(default=False)
    by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-created_at"]
