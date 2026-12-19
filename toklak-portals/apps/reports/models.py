from django.conf import settings
from django.db import models

from apps.core.models import TenantScopedModel


class SavedReport(TenantScopedModel):
    """A custom report: datasets the owner chose, shown together and exported as one file."""
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    name = models.CharField(max_length=120)
    keys = models.JSONField(default=list)
    period = models.CharField(max_length=6, blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class ReportSchedule(TenantScopedModel):
    WEEKLY, MONTHLY = "weekly", "monthly"
    report = models.OneToOneField(SavedReport, on_delete=models.CASCADE, related_name="schedule")
    frequency = models.CharField(max_length=8, choices=[(WEEKLY, "Every Monday"), (MONTHLY, "1st of each month")])
    recipients = models.ManyToManyField(settings.AUTH_USER_MODEL, blank=True, related_name="+")
    last_sent_on = models.DateField(null=True, blank=True)
    active = models.BooleanField(default=True)
