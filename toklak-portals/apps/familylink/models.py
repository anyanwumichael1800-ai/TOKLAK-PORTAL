from django.conf import settings
from django.db import models

from apps.core.models import TenantScopedModel


class Family(TenantScopedModel):
    name = models.CharField(max_length=150, help_text='e.g. "Okafor family"')
    address = models.CharField(max_length=255, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "families"

    def __str__(self):
        return self.name


class Guardian(TenantScopedModel):
    """A parent or guardian known to the school. May or may not have a login
    (`user`). Sees nothing until the school verifies them."""

    UNVERIFIED, VERIFIED = "unverified", "verified"
    VERIFICATION_CHOICES = [(UNVERIFIED, "Not verified"), (VERIFIED, "Verified")]
    METHOD_CHOICES = [
        ("in_person_id", "Checked ID in person"),
        ("admission_documents", "Matched admission documents"),
        ("phone_call", "Confirmed by phone with known contact"),
        ("other", "Other (see note)"),
    ]

    full_name = models.CharField(max_length=150)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=30, blank=True)
    phone_2 = models.CharField("Other phone", max_length=30, blank=True)
    occupation = models.CharField(max_length=100, blank=True)
    address = models.CharField(max_length=255, blank=True)
    family = models.ForeignKey(Family, null=True, blank=True, on_delete=models.SET_NULL, related_name="guardians")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                             related_name="guardian_records")

    verification_status = models.CharField(max_length=20, choices=VERIFICATION_CHOICES, default=UNVERIFIED,
                                           db_index=True)
    verification_method = models.CharField(max_length=30, choices=METHOD_CHOICES, blank=True)
    verification_note = models.CharField(max_length=255, blank=True)
    verified_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="+")
    verified_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["full_name"]
        constraints = [
            models.UniqueConstraint(fields=["school", "user"], condition=models.Q(user__isnull=False),
                                    name="one_guardian_record_per_user_per_school"),
        ]

    def __str__(self):
        return self.full_name

    @property
    def is_verified(self):
        return self.verification_status == self.VERIFIED


class GuardianRelationship(TenantScopedModel):
    """Guardian ↔ student link with per-link access controls. Ended links are
    kept (status=ended) as relationship history."""

    RELATIONSHIP_CHOICES = [
        ("mother", "Mother"), ("father", "Father"), ("guardian", "Guardian"), ("grandparent", "Grandparent"),
        ("sibling", "Older sibling"), ("sponsor", "Sponsor"), ("other", "Other"),
    ]
    ACTIVE, ENDED = "active", "ended"

    guardian = models.ForeignKey(Guardian, on_delete=models.CASCADE, related_name="relationships")
    student = models.ForeignKey("students.Student", on_delete=models.CASCADE, related_name="guardian_links")
    relationship = models.CharField(max_length=20, choices=RELATIONSHIP_CHOICES)
    is_primary = models.BooleanField(default=False)
    is_emergency_contact = models.BooleanField(default=True)
    can_pick_up = models.BooleanField(default=True)
    can_view_results = models.BooleanField(default=True)
    can_view_fees = models.BooleanField(default=True)
    can_view_attendance = models.BooleanField(default=True)
    # A court order or school decision: blocks ALL portal access to this child
    # through this link, whatever the other flags say.
    custody_restricted = models.BooleanField(default=False)
    restriction_note = models.CharField(max_length=255, blank=True)
    status = models.CharField(max_length=10, choices=[(ACTIVE, "Active"), (ENDED, "Ended")], default=ACTIVE,
                              db_index=True)
    ended_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-is_primary", "guardian__full_name"]
        constraints = [
            models.UniqueConstraint(fields=["guardian", "student"], condition=models.Q(status="active"),
                                    name="one_active_link_per_guardian_student"),
        ]

    def __str__(self):
        return f"{self.guardian} → {self.student} ({self.get_relationship_display()})"
