from django.conf import settings
from django.db import models

from apps.core.models import TenantScopedModel


class AttendanceRecord(TenantScopedModel):
    """One mark per student per school day (the daily class register)."""

    PRESENT, ABSENT, LATE, EXCUSED, LEFT_EARLY = "present", "absent", "late", "excused", "left_early"
    STATUS_CHOICES = [(PRESENT, "Present"), (LATE, "Late"), (LEFT_EARLY, "Left early"), (ABSENT, "Absent"),
                      (EXCUSED, "Excused absence")]
    ATTENDED = (PRESENT, LATE, LEFT_EARLY)

    student = models.ForeignKey("students.Student", on_delete=models.CASCADE, related_name="attendance")
    school_class = models.ForeignKey("academics.SchoolClass", on_delete=models.PROTECT, related_name="attendance")
    term = models.ForeignKey("academics.Term", null=True, blank=True, on_delete=models.SET_NULL,
                             related_name="attendance")
    date = models.DateField(db_index=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES)
    note = models.CharField(max_length=200, blank=True, help_text="Absence reason or comment")
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-date"]
        constraints = [models.UniqueConstraint(fields=["student", "date"], name="one_mark_per_student_per_day")]
        indexes = [models.Index(fields=["school_class", "date"]), models.Index(fields=["student", "term"])]

    def __str__(self):
        return f"{self.student} {self.date} {self.status}"


class AttendanceSettings(models.Model):
    """How this school takes attendance."""
    REGISTER, GATE_FILLS = "register", "gate_fills"
    METHODS = [(REGISTER, "Class register only (gate scans are only checked against it)"),
               (GATE_FILLS, "Gate scans fill the register; teachers confirm or correct it")]
    school = models.OneToOneField("tenants.School", on_delete=models.CASCADE, related_name="attendance_settings")
    method = models.CharField(max_length=12, choices=METHODS, default=REGISTER)
    reason_required = models.BooleanField("An absence reason is required when marking a student absent",
                                          default=False)
