from django.conf import settings
from django.db import models

from apps.core.models import TenantScopedModel

CATEGORIES = [
    ("attendance", "Attendance"),
    ("results", "Results"),
    ("announcements", "Announcements"),
    ("messages", "Messages"),
    ("activities", "Classroom activities"),
    ("events", "Events"),
    ("transport", "School bus"),
    ("gate", "Gate arrivals"),
    ("account", "Account & security"),
]
CHANNELS = [("in_app", "In-app"), ("email", "Email"), ("sms", "SMS"), ("whatsapp", "WhatsApp"), ("push", "Push")]


class Notification(TenantScopedModel):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notifications")
    category = models.CharField(max_length=20, choices=CATEGORIES)
    title = models.CharField(max_length=160)
    body = models.TextField(blank=True)
    url = models.CharField(max_length=300, blank=True)  # internal path only
    read_at = models.DateTimeField(null=True, blank=True)
    # Same event never notifies the same person twice (e.g. a register re-saved).
    dedupe_key = models.CharField(max_length=120, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["user", "school", "read_at"])]
        constraints = [models.UniqueConstraint(fields=["user", "dedupe_key"], condition=~models.Q(dedupe_key=""),
                                               name="one_notification_per_event_per_user")]


class Delivery(TenantScopedModel):
    """What happened on each non-in-app channel."""

    SENT, FAILED, SKIPPED = "sent", "failed", "skipped"
    notification = models.ForeignKey(Notification, on_delete=models.CASCADE, related_name="deliveries")
    channel = models.CharField(max_length=10, choices=CHANNELS)
    status = models.CharField(max_length=10)
    detail = models.CharField(max_length=200, blank=True)


class Preference(models.Model):
    """Per user, per category: whether to also send email. In-app is always on."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notification_prefs")
    category = models.CharField(max_length=20, choices=CATEGORIES)
    email = models.BooleanField(default=True)
    sms = models.BooleanField(null=True)       # None = the category's default
    whatsapp = models.BooleanField(null=True)  # None = the category's default
    push = models.BooleanField(null=True)      # None = the category's default (on)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "category"], name="one_pref_per_category")]


class DeviceToken(models.Model):
    """A browser/phone that agreed to receive push notifications (Firebase)."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="push_devices")
    token = models.CharField(max_length=512, unique=True)
    label = models.CharField(max_length=120, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_used_at = models.DateTimeField(null=True, blank=True)
