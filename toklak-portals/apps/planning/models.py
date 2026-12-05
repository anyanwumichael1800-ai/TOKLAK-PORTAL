"""Timetable and lesson notes."""
from django.conf import settings
from django.db import models

from apps.core.models import TenantScopedModel

DAYS = [(0, "Monday"), (1, "Tuesday"), (2, "Wednesday"), (3, "Thursday"), (4, "Friday"), (5, "Saturday")]


class Period(TenantScopedModel):
    """A slot in the school day, e.g. "Period 1, 8:00–8:40" or "Break"."""
    name = models.CharField(max_length=40)
    start_time = models.TimeField()
    end_time = models.TimeField()
    is_break = models.BooleanField(default=False)

    class Meta:
        ordering = ["start_time"]

    def __str__(self):
        return f"{self.name} ({self.start_time:%H:%M}–{self.end_time:%H:%M})"


class TimetableSlot(TenantScopedModel):
    school_class = models.ForeignKey("academics.SchoolClass", on_delete=models.CASCADE, related_name="timetable")
    day = models.PositiveSmallIntegerField(choices=DAYS)
    period = models.ForeignKey(Period, on_delete=models.CASCADE, related_name="slots")
    class_subject = models.ForeignKey("academics.ClassSubject", null=True, blank=True, on_delete=models.CASCADE,
                                      related_name="slots")
    label = models.CharField(max_length=60, blank=True, help_text="For non-subject slots, e.g. Assembly, Games")
    room = models.CharField(max_length=40, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["school_class", "day", "period"], name="one_slot_per_class_time")]


class LessonNote(TenantScopedModel):
    DRAFT, SUBMITTED, APPROVED, RETURNED = "draft", "submitted", "approved", "returned"
    STATUS = [(DRAFT, "Draft"), (SUBMITTED, "Submitted for vetting"), (APPROVED, "Approved"),
              (RETURNED, "Returned for changes")]
    teacher = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="lesson_notes")
    school_class = models.ForeignKey("academics.SchoolClass", on_delete=models.CASCADE, related_name="lesson_notes")
    subject = models.ForeignKey("academics.Subject", on_delete=models.CASCADE, related_name="lesson_notes")
    week_starting = models.DateField()
    topic = models.CharField(max_length=200)
    objectives = models.TextField("Learning objectives", help_text="By the end of the lesson, pupils should be able to…")
    materials = models.TextField("Instructional materials", blank=True)
    content = models.TextField("Content / presentation steps")
    activities = models.TextField("Pupils' activities", blank=True)
    evaluation = models.TextField("Evaluation", blank=True)
    assignment = models.TextField("Assignment", blank=True)
    status = models.CharField(max_length=10, choices=STATUS, default=DRAFT, db_index=True)
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name="+")
    review_note = models.TextField(blank=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    ai_assisted = models.BooleanField(default=False)

    class Meta:
        ordering = ["-week_starting", "school_class__name"]

    def __str__(self):
        return f"{self.subject} · {self.school_class} · {self.topic}"

    @property
    def editable(self):
        return self.status in (self.DRAFT, self.RETURNED)
