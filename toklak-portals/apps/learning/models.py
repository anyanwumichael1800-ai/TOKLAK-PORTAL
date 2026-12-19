from django.conf import settings
from django.db import models

from apps.core.models import TenantScopedModel

USER = settings.AUTH_USER_MODEL


class SchemeWeek(TenantScopedModel):
    """One week of a class subject's scheme of work (curriculum) for a term."""
    school_class = models.ForeignKey("academics.SchoolClass", on_delete=models.CASCADE, related_name="+")
    subject = models.ForeignKey("academics.Subject", on_delete=models.CASCADE, related_name="+")
    term = models.ForeignKey("academics.Term", on_delete=models.CASCADE, related_name="+")
    week = models.PositiveSmallIntegerField()
    topic = models.CharField(max_length=200)
    objectives = models.TextField(blank=True)
    resources = models.CharField(max_length=300, blank=True)
    covered_on = models.DateField(null=True, blank=True)
    covered_by = models.ForeignKey(USER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["week"]
        constraints = [models.UniqueConstraint(fields=["school_class", "subject", "term", "week"],
                                               name="one_scheme_row_per_week")]


class Material(TenantScopedModel):
    KINDS = [("note", "Notes"), ("slides", "Slides"), ("worksheet", "Worksheet"), ("video", "Video"),
             ("past", "Past questions"), ("link", "Website / link"), ("other", "Other")]
    school_class = models.ForeignKey("academics.SchoolClass", on_delete=models.CASCADE, related_name="+")
    subject = models.ForeignKey("academics.Subject", on_delete=models.CASCADE, related_name="+")
    title = models.CharField(max_length=200)
    kind = models.CharField(max_length=10, choices=KINDS, default="note")
    description = models.CharField(max_length=300, blank=True)
    file = models.ForeignKey("core.StoredFile", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    link = models.URLField(max_length=500, blank=True)
    shared_by = models.ForeignKey(USER, null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-created_at"]


class OnlineLesson(TenantScopedModel):
    school_class = models.ForeignKey("academics.SchoolClass", on_delete=models.CASCADE, related_name="+")
    subject = models.ForeignKey("academics.Subject", on_delete=models.CASCADE, related_name="+")
    title = models.CharField(max_length=200)
    starts_at = models.DateTimeField()
    minutes = models.PositiveSmallIntegerField(default=40)
    join_link = models.URLField(max_length=500, help_text="Google Meet, Zoom, Teams or YouTube Live link")
    recording_link = models.URLField(max_length=500, blank=True)
    notes = models.CharField(max_length=300, blank=True)
    teacher = models.ForeignKey(USER, null=True, on_delete=models.SET_NULL, related_name="+")
    cancelled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["starts_at"]
