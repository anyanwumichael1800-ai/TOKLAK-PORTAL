"""Gate clocking: staff clock in/out by scanning the gate kiosk's rotating QR code,
and the gate scans students' ID cards as they arrive and leave.

See apps/clocking/services.py for the rules."""
import datetime
import secrets

from django.conf import settings
from django.db import models

from apps.core.models import TenantScopedModel

USER = settings.AUTH_USER_MODEL
def _today():
    from django.utils import timezone
    return timezone.localdate()


WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


class ClockingSettings(TenantScopedModel):
    """One per school. Times are the school's local time."""
    resumption_time = models.TimeField("Staff resumption time", default=datetime.time(7, 30))
    closing_time = models.TimeField("Staff closing time", default=datetime.time(15, 30))
    grace_minutes = models.PositiveSmallIntegerField("Grace minutes", default=10,
                                                     help_text="Clocking in up to this many minutes after "
                                                               "resumption is not counted as late.")
    working_days = models.CharField(max_length=7, default="01234", help_text="Weekday numbers, Monday = 0")
    student_start_time = models.TimeField("Students are late after", default=datetime.time(7, 45))
    register_cutoff = models.TimeField("Register check time", default=datetime.time(10, 0),
                                       help_text="After this time, a student who came through the gate but is not "
                                                 "marked present in the class register is flagged.")
    # {"part_time": ["09:00", "13:00"], ...}: optional times per staff employment type
    category_times = models.JSONField(default=dict, blank=True)
    # Role keys whose members are not expected to clock in (never counted absent)
    exempt_roles = models.JSONField(default=list, blank=True)
    tracking_from = models.DateField("Count absences from", default=_today)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["school"], name="one_clocking_settings_per_school")]

    def days(self):
        return {int(c) for c in self.working_days if c.isdigit() and int(c) < 7}

    def days_label(self):
        d = sorted(self.days())
        if d == [0, 1, 2, 3, 4]:
            return "Monday to Friday"
        return ", ".join(WEEKDAYS[i] for i in d) or "No working days set"


class Gate(TenantScopedModel):
    name = models.CharField(max_length=60)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["school", "name"], name="uniq_gate_name_per_school")]

    def __str__(self):
        return self.name


METHODS = [("scan", "Scanned the gate QR code"), ("code", "Typed the gate code"), ("correction", "Approved correction"),
           ("manual", "Entered by an administrator")]


class StaffClock(TenantScopedModel):
    """One row per staff member per day: when they clocked in and out."""
    user = models.ForeignKey(USER, on_delete=models.CASCADE, related_name="+")
    date = models.DateField(db_index=True)
    in_at = models.DateTimeField(null=True, blank=True)
    out_at = models.DateTimeField(null=True, blank=True)
    in_gate = models.ForeignKey(Gate, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    out_gate = models.ForeignKey(Gate, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    in_method = models.CharField(max_length=10, choices=METHODS, blank=True)
    out_method = models.CharField(max_length=10, choices=METHODS, blank=True)
    in_device = models.CharField(max_length=200, blank=True)
    out_device = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-date", "in_at"]
        constraints = [models.UniqueConstraint(fields=["school", "user", "date"], name="one_clock_per_staff_per_day")]

    def __str__(self):
        return f"{self.user} {self.date}"


class StaffDuty(TenantScopedModel):
    """Staff member working away from school that day (training, exam supervision...):
    never counted absent or late."""
    user = models.ForeignKey(USER, on_delete=models.CASCADE, related_name="+")
    date = models.DateField()
    reason = models.CharField(max_length=160)
    created_by = models.ForeignKey(USER, null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-date"]
        constraints = [models.UniqueConstraint(fields=["school", "user", "date"], name="one_duty_per_staff_per_day")]


class ClockCorrection(TenantScopedModel):
    PENDING, APPROVED, REJECTED = "pending", "approved", "rejected"
    STATUSES = [(PENDING, "Waiting"), (APPROVED, "Approved"), (REJECTED, "Declined")]
    KINDS = [("out", "I forgot to clock out"), ("in", "I forgot to clock in")]
    user = models.ForeignKey(USER, on_delete=models.CASCADE, related_name="+")
    date = models.DateField()
    kind = models.CharField(max_length=3, choices=KINDS, default="out")
    time = models.TimeField()
    reason = models.CharField(max_length=300)
    status = models.CharField(max_length=10, choices=STATUSES, default=PENDING)
    decided_by = models.ForeignKey(USER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    decided_at = models.DateTimeField(null=True, blank=True)
    note = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-created_at"]


def _card_token():
    return secrets.token_urlsafe(24)


class StudentCard(TenantScopedModel):
    """A student's gate ID card QR. Replacing it changes the token, so the old card stops working."""
    student = models.ForeignKey("students.Student", on_delete=models.CASCADE, related_name="+")
    token = models.CharField(max_length=64, unique=True, default=_card_token, editable=False)
    active = models.BooleanField(default=True)
    replaced_at = models.DateTimeField(null=True, blank=True)
    times_replaced = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["student"], name="one_card_per_student")]


STUDENT_METHODS = [("card", "ID card scanned"), ("admission", "Admission number typed")]


class StudentGateLog(TenantScopedModel):
    """One row per student per day: first gate scan = arrived, later scan = left."""
    student = models.ForeignKey("students.Student", on_delete=models.CASCADE, related_name="+")
    date = models.DateField(db_index=True)
    arrived_at = models.DateTimeField()
    left_at = models.DateTimeField(null=True, blank=True)
    in_gate = models.ForeignKey(Gate, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    out_gate = models.ForeignKey(Gate, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    in_method = models.CharField(max_length=10, choices=STUDENT_METHODS)
    out_method = models.CharField(max_length=10, choices=STUDENT_METHODS, blank=True)
    in_by = models.ForeignKey(USER, null=True, on_delete=models.SET_NULL, related_name="+")
    out_by = models.ForeignKey(USER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-date", "arrived_at"]
        constraints = [models.UniqueConstraint(fields=["student", "date"], name="one_gate_log_per_student_per_day")]
