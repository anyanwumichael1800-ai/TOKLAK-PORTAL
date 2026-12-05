"""Academic structure. Nothing is hardcoded: each school defines its own years,
terms (or semesters), class names, levels and subjects."""
from django.conf import settings
from django.db import models

from apps.core.models import TenantScopedModel


class AcademicYear(TenantScopedModel):
    name = models.CharField(max_length=40, help_text='e.g. "2026/2027"')
    start_date = models.DateField()
    end_date = models.DateField()
    is_current = models.BooleanField(default=False)

    class Meta:
        ordering = ["-start_date"]
        constraints = [
            models.UniqueConstraint(fields=["school", "name"], name="uniq_year_name_per_school"),
            models.UniqueConstraint(fields=["school"], condition=models.Q(is_current=True),
                                    name="one_current_year_per_school"),
            models.CheckConstraint(condition=models.Q(end_date__gt=models.F("start_date")), name="year_end_after_start"),
        ]

    def __str__(self):
        return self.name

    def contains(self, day):
        return self.start_date <= day <= self.end_date


class Term(TenantScopedModel):
    """A term, semester or any period the school uses inside a year."""

    academic_year = models.ForeignKey(AcademicYear, on_delete=models.CASCADE, related_name="terms")
    name = models.CharField(max_length=40, help_text='e.g. "First Term"')
    order = models.PositiveSmallIntegerField(default=1)
    start_date = models.DateField()
    end_date = models.DateField()
    is_current = models.BooleanField(default=False)

    class Meta:
        ordering = ["academic_year__start_date", "order"]
        constraints = [
            models.UniqueConstraint(fields=["academic_year", "name"], name="uniq_term_name_per_year"),
            models.UniqueConstraint(fields=["school"], condition=models.Q(is_current=True),
                                    name="one_current_term_per_school"),
            models.CheckConstraint(condition=models.Q(end_date__gt=models.F("start_date")), name="term_end_after_start"),
        ]

    def __str__(self):
        return f"{self.name} {self.academic_year.name}"


class SchoolClass(TenantScopedModel):
    """A class/arm such as "JSS 1A". Persists across years; who is in it each
    year is recorded by Enrollment."""

    name = models.CharField(max_length=60)
    level = models.CharField(max_length=40, blank=True, help_text='Grouping such as "JSS 1" or "Primary 4"')
    level_order = models.PositiveSmallIntegerField(default=0, help_text="Sort order; lower comes first")
    class_teacher = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                      related_name="classes_led")
    capacity = models.PositiveSmallIntegerField(null=True, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["level_order", "name"]
        verbose_name = "class"
        verbose_name_plural = "classes"
        constraints = [models.UniqueConstraint(fields=["school", "name"], name="uniq_class_name_per_school")]

    def __str__(self):
        return self.name


class Subject(TenantScopedModel):
    name = models.CharField(max_length=80)
    code = models.CharField(max_length=12, blank=True)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["school", "name"], name="uniq_subject_per_school")]

    def __str__(self):
        return self.name


class ClassSubject(TenantScopedModel):
    """Subject taught in a class, and by whom."""

    school_class = models.ForeignKey(SchoolClass, on_delete=models.CASCADE, related_name="class_subjects")
    subject = models.ForeignKey(Subject, on_delete=models.PROTECT, related_name="class_subjects")
    teacher = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="subjects_taught")

    class Meta:
        ordering = ["subject__name"]
        constraints = [models.UniqueConstraint(fields=["school_class", "subject"], name="uniq_subject_per_class")]

    def __str__(self):
        return f"{self.subject} — {self.school_class}"


class Enrollment(TenantScopedModel):
    """A student's place in a class for an academic year. Class changes end the
    old enrollment and start a new one, so history is never overwritten."""

    ACTIVE, ENDED = "active", "ended"

    student = models.ForeignKey("students.Student", on_delete=models.CASCADE, related_name="enrollments")
    school_class = models.ForeignKey(SchoolClass, on_delete=models.PROTECT, related_name="enrollments")
    academic_year = models.ForeignKey(AcademicYear, on_delete=models.PROTECT, related_name="enrollments")
    status = models.CharField(max_length=10, choices=[(ACTIVE, "Active"), (ENDED, "Ended")], default=ACTIVE,
                              db_index=True)
    started_on = models.DateField()
    ended_on = models.DateField(null=True, blank=True)
    end_reason = models.CharField(max_length=120, blank=True)

    class Meta:
        ordering = ["-started_on"]
        constraints = [
            models.UniqueConstraint(fields=["student", "academic_year"], condition=models.Q(status="active"),
                                    name="one_active_enrollment_per_student_year"),
        ]
        indexes = [models.Index(fields=["school_class", "academic_year", "status"])]

    def __str__(self):
        return f"{self.student} in {self.school_class} ({self.academic_year})"
