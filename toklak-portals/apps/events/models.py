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
    remind_days_before = models.PositiveSmallIntegerField(
        "Send a reminder", default=0, choices=[(0, "No reminder"), (1, "1 day before"), (2, "2 days before"),
                                               (3, "3 days before"), (7, "1 week before")])
    reminded_at = models.DateTimeField(null=True, blank=True, editable=False)
    registration = models.BooleanField("Ask people to register (RSVP)", default=False)
    capacity = models.PositiveIntegerField("Places (leave empty for no limit)", null=True, blank=True)
    rsvp_by = models.DateField("Register by", null=True, blank=True)

    class Meta:
        ordering = ["starts_on", "start_time"]
        indexes = [models.Index(fields=["school", "starts_on"])]

    def __str__(self):
        return self.title

    @property
    def last_day(self):
        return self.ends_on or self.starts_on


class EventRSVP(TenantScopedModel):
    GOING, MAYBE, NO = "going", "maybe", "no"
    RESPONSES = [(GOING, "Going"), (MAYBE, "Maybe"), (NO, "Not going")]
    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name="rsvps")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    response = models.CharField(max_length=6, choices=RESPONSES)
    guests = models.PositiveSmallIntegerField("Extra people coming with you", default=0)
    note = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-updated_at"]
        constraints = [models.UniqueConstraint(fields=["event", "user"], name="one_rsvp_per_person")]


class CalendarFeed(TenantScopedModel):
    """A private link a person adds to their phone calendar (Google, Apple, Outlook)."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    token = models.CharField(max_length=40, unique=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["school", "user"], name="one_feed_per_member")]
