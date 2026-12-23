from django.conf import settings
from django.db import models

from apps.core.models import TenantScopedModel


class Student(TenantScopedModel):
    APPLICANT, ACTIVE, GRADUATED, WITHDRAWN, TRANSFERRED = "applicant", "active", "graduated", "withdrawn", "transferred"
    STATUS_CHOICES = [
        (ACTIVE, "Active"), (GRADUATED, "Graduated"), (WITHDRAWN, "Withdrawn"), (TRANSFERRED, "Transferred out"),
    ]
    GENDER_CHOICES = [("female", "Female"), ("male", "Male")]

    admission_number = models.CharField(max_length=40)
    first_name = models.CharField(max_length=80)
    middle_name = models.CharField(max_length=80, blank=True)
    last_name = models.CharField(max_length=80)
    gender = models.CharField(max_length=10, choices=GENDER_CHOICES)
    date_of_birth = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=ACTIVE, db_index=True)
    admission_year = models.PositiveSmallIntegerField(null=True, blank=True, help_text="Year the student was admitted, e.g. 2024.")
    # Interim free-text class until Academics (Phase C) adds classes and enrollments.
    current_class = models.CharField("Class", max_length=60, blank=True)
    address = models.CharField(max_length=255, blank=True)
    state_of_origin = models.CharField(max_length=60, blank=True)
    previous_school = models.CharField(max_length=200, blank=True)
    photo = models.ForeignKey("core.StoredFile", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    family = models.ForeignKey("familylink.Family", null=True, blank=True, on_delete=models.SET_NULL,
                               related_name="students")
    # Student portal login (optional).
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                             related_name="student_records")

    class Meta:
        ordering = ["last_name", "first_name"]
        constraints = [
            models.UniqueConstraint(fields=["school", "admission_number"], name="uniq_admission_no_per_school"),
            models.UniqueConstraint(fields=["school", "user"], condition=models.Q(user__isnull=False),
                                    name="one_student_record_per_user_per_school"),
        ]
        indexes = [models.Index(fields=["school", "status"]), models.Index(fields=["school", "last_name"])]

    def __str__(self):
        return self.full_name

    @property
    def full_name(self):
        return " ".join(p for p in (self.first_name, self.middle_name, self.last_name) if p)


class Application(TenantScopedModel):
    """Admission application. Accepting it creates the Student (and links the
    guardian) in one transaction."""

    SUBMITTED, REVIEW, ACCEPTED, REJECTED = "submitted", "under_review", "accepted", "rejected"
    STATUS_CHOICES = [(SUBMITTED, "Submitted"), (REVIEW, "Under review"), (ACCEPTED, "Accepted"), (REJECTED, "Rejected")]

    first_name = models.CharField(max_length=80)
    middle_name = models.CharField(max_length=80, blank=True)
    last_name = models.CharField(max_length=80)
    gender = models.CharField(max_length=10, choices=Student.GENDER_CHOICES)
    date_of_birth = models.DateField(null=True, blank=True)
    class_applied_for = models.CharField(max_length=60)
    previous_school = models.CharField(max_length=200, blank=True)
    guardian_name = models.CharField(max_length=150)
    guardian_relationship = models.CharField(max_length=20, default="guardian")
    guardian_phone = models.CharField(max_length=30)
    guardian_email = models.EmailField(blank=True)
    notes = models.TextField(blank=True)

    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=SUBMITTED, db_index=True)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_note = models.CharField(max_length=255, blank=True)
    student = models.OneToOneField(Student, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="application")

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.first_name} {self.last_name} → {self.class_applied_for}"

    @property
    def is_open(self):
        return self.status in (self.SUBMITTED, self.REVIEW)

