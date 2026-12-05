from django.conf import settings
from django.db import models

from apps.core.models import TenantScopedModel


class Activity(TenantScopedModel):
    DRAFT, SUBMITTED, CHANGES, REJECTED, APPROVED, PUBLISHED = (
        "draft", "submitted", "changes", "rejected", "approved", "published")
    STATUS_CHOICES = [(DRAFT, "Draft"), (SUBMITTED, "Pending review"), (CHANGES, "Changes requested"),
                      (REJECTED, "Rejected"), (APPROVED, "Approved"), (PUBLISHED, "Published")]
    EDITABLE = (DRAFT, CHANGES)

    school_class = models.ForeignKey("academics.SchoolClass", on_delete=models.PROTECT, related_name="activities")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    title = models.CharField(max_length=160)
    description = models.TextField(blank=True)
    activity_date = models.DateField()
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=DRAFT, db_index=True)
    review_note = models.CharField(max_length=300, blank=True)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="+")
    published_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-activity_date", "-created_at"]
        indexes = [models.Index(fields=["school_class", "status"])]

    def __str__(self):
        return self.title

    @property
    def is_editable(self):
        return self.status in self.EDITABLE


class ActivityMedia(TenantScopedModel):
    activity = models.ForeignKey(Activity, on_delete=models.CASCADE, related_name="media")
    file = models.OneToOneField("core.StoredFile", on_delete=models.CASCADE, related_name="activity_media")
    caption = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["created_at"]


class ActivityEvent(TenantScopedModel):
    activity = models.ForeignKey(Activity, on_delete=models.CASCADE, related_name="events")
    action = models.CharField(max_length=20)
    by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    note = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-created_at"]
