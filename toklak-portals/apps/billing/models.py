"""Subscription plans (school and individual), configurable in the Super Admin
Console. Seeded with the spec's proposed prices; nothing is hardcoded in code."""
from django.conf import settings
from django.db import models


class Plan(models.Model):
    SCHOOL, INDIVIDUAL = "school", "individual"
    code = models.SlugField(max_length=30, unique=True)
    name = models.CharField(max_length=60)
    scope = models.CharField(max_length=10, choices=[(SCHOOL, "School"), (INDIVIDUAL, "Individual")])
    price_monthly_kobo = models.BigIntegerField(default=0)
    price_annual_kobo = models.BigIntegerField(null=True, blank=True, help_text="Leave empty to offer monthly only")
    modules = models.JSONField(default=list, blank=True, help_text='Module slugs included, or ["*"] for all')
    ai_credits_monthly = models.PositiveIntegerField(default=0, help_text="AI requests included per month")
    description = models.CharField(max_length=200, blank=True)
    is_active = models.BooleanField(default=True)
    sort = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["scope", "sort"]

    def __str__(self):
        return self.name


class SchoolSubscription(models.Model):
    TRIAL, ACTIVE, CANCELLED = "trial", "active", "cancelled"
    school = models.OneToOneField("tenants.School", on_delete=models.CASCADE, related_name="subscription")
    plan = models.ForeignKey(Plan, on_delete=models.PROTECT, related_name="+")
    status = models.CharField(max_length=10, default=TRIAL)
    period_end = models.DateField()
    updated_at = models.DateTimeField(auto_now=True)


class IndividualSubscription(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="individual_plan")
    plan = models.ForeignKey(Plan, on_delete=models.PROTECT, related_name="+")
    period_end = models.DateField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)
