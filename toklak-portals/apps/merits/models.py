from django.conf import settings
from django.db import models

from apps.core.models import TenantScopedModel


class House(TenantScopedModel):
    """A sports/merit house (Red, Blue…). Separate from boarding houses."""
    name = models.CharField(max_length=60)
    colour = models.CharField(max_length=7, default="#C9A227")
    motto = models.CharField(max_length=120, blank=True)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["school", "name"], name="uniq_merit_house_name")]

    def __str__(self):
        return self.name


class HouseMember(TenantScopedModel):
    student = models.OneToOneField("students.Student", on_delete=models.CASCADE, related_name="merit_house")
    house = models.ForeignKey(House, on_delete=models.CASCADE, related_name="members")


class MeritAward(TenantScopedModel):
    CATEGORIES = [("academic", "Academic work"), ("behaviour", "Good behaviour"), ("effort", "Effort"),
                  ("helping", "Helping others"), ("leadership", "Leadership"), ("sports", "Sports & activities"),
                  ("conduct", "Conduct (demerit)"), ("other", "Other")]
    student = models.ForeignKey("students.Student", on_delete=models.CASCADE, related_name="merit_awards")
    house = models.ForeignKey(House, null=True, blank=True, on_delete=models.SET_NULL, related_name="awards")
    points = models.SmallIntegerField()
    category = models.CharField(max_length=12, choices=CATEGORIES)
    note = models.CharField(max_length=200, blank=True)
    given_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    voided_at = models.DateTimeField(null=True, blank=True)
    voided_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                  related_name="+")

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["school", "created_at"])]
