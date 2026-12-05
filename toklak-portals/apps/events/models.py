from django.conf import settings
from django.db import models

from apps.core.models import TenantScopedModel


class Event(TenantScopedModel):
    CATEGORY_CHOICES = [("academic", "Academic"), ("exam", "Examination"), ("holiday", "Holiday / break"),
                        ("meeting", "Meeting"), ("pta", "Parents' meeting / PTA"), ("sports", "Sports & activities"),
                        ("other", "Other")]
    EVERYONE, STAFF, PARENTS, STUDENTS, CLASSES = "everyone", "staff", "parents", "students", "classes"
    AUDIENCE_CHOICES = [(EVERYONE, "Everyone"), (STAFF, "Staff only"), (PARENTS, "Parents & guardians"),
                        (STUDENTS, "Students"), (CLASSES, "Specific classes")]

    title = models.CharField(max_length=160)
    description = models.TextField(blank=True)
    category = models.CharField(max_length=10, choices=CATEGORY_CHOICES, default="other")
    starts_on = models.DateField()
    ends_on = models.DateField(null=True, blank=True)
    start_time = models.TimeField(null=True, blank=True)
    end_time = models.TimeField(null=True, blank=True)
    location = models.CharField(max_length=160, blank=True)
    audience = models.CharField(max_length=10, choices=AUDIENCE_CHOICES, default=EVERYONE)
    classes = models.ManyToManyField("academics.SchoolClass", blank=True, related_name="events")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    cancelled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["starts_on", "start_time"]
        indexes = [models.Index(fields=["school", "starts_on"])]

    def __str__(self):
        return self.title

    @property
    def last_day(self):
        return self.ends_on or self.starts_on
