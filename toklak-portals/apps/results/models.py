"""Assessments, results and report cards. Grading rules are data each school
defines; nothing about grades or score splits is hardcoded."""
from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from apps.core.models import TenantScopedModel


class GradingScheme(TenantScopedModel):
    name = models.CharField(max_length=60)
    is_default = models.BooleanField(default=False)
    show_positions = models.BooleanField(default=False,
                                         help_text="Show subject and class positions on report cards")

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["school", "name"], name="uniq_scheme_name_per_school"),
            models.UniqueConstraint(fields=["school"], condition=models.Q(is_default=True),
                                    name="one_default_scheme_per_school"),
        ]

    def __str__(self):
        return self.name

    def grade_for(self, percent):
        """Highest band whose minimum the percentage reaches."""
        if percent is None:
            return None
        for band in self.bands.order_by("-min_score"):
            if percent >= band.min_score:
                return band
        return None


class GradeBand(TenantScopedModel):
    scheme = models.ForeignKey(GradingScheme, on_delete=models.CASCADE, related_name="bands")
    grade = models.CharField(max_length=6)
    min_score = models.DecimalField(max_digits=5, decimal_places=2,
                                    validators=[MinValueValidator(0), MaxValueValidator(100)],
                                    help_text="Lowest percentage that earns this grade")
    remark = models.CharField(max_length=40, blank=True)

    class Meta:
        ordering = ["-min_score"]
        constraints = [
            models.UniqueConstraint(fields=["scheme", "grade"], name="uniq_grade_per_scheme"),
            models.UniqueConstraint(fields=["scheme", "min_score"], name="uniq_min_per_scheme"),
        ]

    def __str__(self):
        return f"{self.grade} (≥{self.min_score}%)"


class AssessmentComponent(TenantScopedModel):
    """One scored part of a term's result, e.g. "1st CA" out of 20, "Exam" out of 60."""

    term = models.ForeignKey("academics.Term", on_delete=models.CASCADE, related_name="components")
    name = models.CharField(max_length=40)
    max_score = models.DecimalField(max_digits=6, decimal_places=2, validators=[MinValueValidator(1)])
    order = models.PositiveSmallIntegerField(default=1)

    class Meta:
        ordering = ["order", "id"]
        constraints = [models.UniqueConstraint(fields=["term", "name"], name="uniq_component_per_term")]

    def __str__(self):
        return f"{self.name} /{self.max_score:g}"


class ResultSheet(TenantScopedModel):
    """Scores for one subject in one class for one term, and its approval state."""

    DRAFT, SUBMITTED, APPROVED, PUBLISHED, RETURNED = "draft", "submitted", "approved", "published", "returned"
    STATUS_CHOICES = [(DRAFT, "Draft"), (SUBMITTED, "Submitted for approval"), (RETURNED, "Returned for changes"),
                      (APPROVED, "Approved"), (PUBLISHED, "Published")]
    EDITABLE = (DRAFT, RETURNED)

    school_class = models.ForeignKey("academics.SchoolClass", on_delete=models.PROTECT, related_name="result_sheets")
    subject = models.ForeignKey("academics.Subject", on_delete=models.PROTECT, related_name="result_sheets")
    term = models.ForeignKey("academics.Term", on_delete=models.PROTECT, related_name="result_sheets")
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default=DRAFT, db_index=True)

    class Meta:
        ordering = ["subject__name"]
        constraints = [models.UniqueConstraint(fields=["school_class", "subject", "term"],
                                               name="one_sheet_per_class_subject_term")]

    def __str__(self):
        return f"{self.subject} · {self.school_class} · {self.term}"

    @property
    def is_editable(self):
        return self.status in self.EDITABLE


class ResultSheetEvent(TenantScopedModel):
    """Approval and publication history of a sheet (never edited)."""

    sheet = models.ForeignKey(ResultSheet, on_delete=models.CASCADE, related_name="events")
    action = models.CharField(max_length=20)
    by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    note = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["-created_at"]


class Score(TenantScopedModel):
    sheet = models.ForeignKey(ResultSheet, on_delete=models.CASCADE, related_name="scores")
    student = models.ForeignKey("students.Student", on_delete=models.CASCADE, related_name="scores")
    component = models.ForeignKey(AssessmentComponent, on_delete=models.PROTECT, related_name="scores")
    value = models.DecimalField(max_digits=6, decimal_places=2, validators=[MinValueValidator(0)])

    class Meta:
        constraints = [models.UniqueConstraint(fields=["sheet", "student", "component"],
                                               name="one_score_per_student_component")]


class ReportComment(TenantScopedModel):
    student = models.ForeignKey("students.Student", on_delete=models.CASCADE, related_name="report_comments")
    term = models.ForeignKey("academics.Term", on_delete=models.CASCADE, related_name="report_comments")
    class_teacher_comment = models.CharField(max_length=300, blank=True)
    principal_comment = models.CharField(max_length=300, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["student", "term"], name="one_comment_per_student_term")]


class RatingItem(TenantScopedModel):
    """A trait rated on report cards, e.g. Punctuality (affective) or Handwriting (psychomotor)."""

    AFFECTIVE, PSYCHOMOTOR = "affective", "psychomotor"
    CATEGORY_CHOICES = [(AFFECTIVE, "Affective (behaviour)"), (PSYCHOMOTOR, "Psychomotor (skills)")]

    name = models.CharField(max_length=60)
    category = models.CharField(max_length=12, choices=CATEGORY_CHOICES, default=AFFECTIVE)
    order = models.PositiveSmallIntegerField(default=1)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["category", "order", "name"]
        constraints = [models.UniqueConstraint(fields=["school", "name"], name="uniq_rating_item_per_school")]

    def __str__(self):
        return self.name


class Rating(TenantScopedModel):
    SCALE = [(5, "5 · Excellent"), (4, "4 · Very good"), (3, "3 · Good"), (2, "2 · Fair"), (1, "1 · Poor")]

    student = models.ForeignKey("students.Student", on_delete=models.CASCADE, related_name="ratings")
    term = models.ForeignKey("academics.Term", on_delete=models.CASCADE, related_name="ratings")
    item = models.ForeignKey(RatingItem, on_delete=models.CASCADE, related_name="ratings")
    value = models.PositiveSmallIntegerField(choices=SCALE, validators=[MinValueValidator(1), MaxValueValidator(5)])

    class Meta:
        constraints = [models.UniqueConstraint(fields=["student", "term", "item"], name="one_rating_per_item")]
