"""Student documents, behaviour and discipline; staff documents and departments."""
from django.conf import settings
from django.db import models

from apps.core.models import TenantScopedModel

USER = settings.AUTH_USER_MODEL


class StudentDocument(TenantScopedModel):
    KINDS = [("birth", "Birth certificate"), ("transfer", "Transfer letter / testimonial"),
             ("report", "Previous report card"), ("medical", "Medical / immunisation"), ("id", "ID / passport"),
             ("letter", "Letter"), ("other", "Other")]
    student = models.ForeignKey("students.Student", on_delete=models.CASCADE, related_name="documents")
    kind = models.CharField(max_length=10, choices=KINDS)
    title = models.CharField(max_length=160)
    file = models.ForeignKey("core.StoredFile", on_delete=models.PROTECT, related_name="+")
    uploaded_by = models.ForeignKey(USER, null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-created_at"]


class BehaviourNote(TenantScopedModel):
    POSITIVE, CONCERN = "positive", "concern"
    CATEGORIES = [("conduct", "Conduct"), ("effort", "Effort"), ("punctuality", "Punctuality"),
                  ("uniform", "Uniform / appearance"), ("respect", "Respect / kindness"),
                  ("participation", "Class participation"), ("other", "Other")]
    student = models.ForeignKey("students.Student", on_delete=models.CASCADE, related_name="behaviour_notes")
    kind = models.CharField(max_length=8, choices=[(POSITIVE, "Positive"), (CONCERN, "Concern")])
    category = models.CharField(max_length=14, choices=CATEGORIES)
    note = models.CharField(max_length=500)
    shared_with_parents = models.BooleanField(default=False)
    recorded_by = models.ForeignKey(USER, null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-created_at"]


class DisciplineCase(TenantScopedModel):
    ACTIONS = [("warning", "Warning"), ("detention", "Detention"), ("community", "Community service"),
               ("parents", "Parents invited"), ("suspension", "Suspension"), ("other", "Other")]
    student = models.ForeignKey("students.Student", on_delete=models.CASCADE, related_name="discipline_cases")
    happened_on = models.DateField()
    what_happened = models.TextField()
    action = models.CharField(max_length=10, choices=ACTIONS)
    days = models.PositiveSmallIntegerField(default=0, help_text="Days of suspension, if any")
    parents_informed = models.BooleanField(default=False)
    outcome = models.TextField(blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    recorded_by = models.ForeignKey(USER, null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-happened_on"]


class StaffDocument(TenantScopedModel):
    KINDS = [("cv", "CV"), ("certificate", "Certificate / degree"), ("id", "ID"), ("contract", "Signed contract"),
             ("letter", "Appointment / other letter"), ("other", "Other")]
    staff = models.ForeignKey(USER, on_delete=models.CASCADE, related_name="+")
    kind = models.CharField(max_length=12, choices=KINDS)
    title = models.CharField(max_length=160)
    file = models.ForeignKey("core.StoredFile", on_delete=models.PROTECT, related_name="+")
    uploaded_by = models.ForeignKey(USER, null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-created_at"]


class Department(TenantScopedModel):
    name = models.CharField(max_length=80)
    head = models.ForeignKey(USER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    description = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["school", "name"], name="uniq_department_name")]

    def __str__(self):
        return self.name
