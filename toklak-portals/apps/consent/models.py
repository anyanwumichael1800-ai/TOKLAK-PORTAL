"""Forms and consent slips that parents sign on their phones."""
from django.conf import settings
from django.db import models

from apps.core.models import TenantScopedModel


class ConsentForm(TenantScopedModel):
    CONSENT, ACK = "consent", "ack"
    KINDS = [(CONSENT, "Consent (parents choose Yes or No)"), (ACK, "Acknowledgement (parents confirm they've read it)")]
    DRAFT, SENT, CLOSED = "draft", "sent", "closed"

    title = models.CharField(max_length=160)
    body = models.TextField(help_text="What parents are agreeing to: dates, costs, what will happen")
    kind = models.CharField(max_length=8, choices=KINDS, default=CONSENT)
    questions = models.JSONField(default=list, blank=True)  # [{"label": str, "required": bool}]
    classes = models.ManyToManyField("academics.SchoolClass", blank=True, related_name="+")  # empty = whole school
    due_on = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=8, default=DRAFT)
    sent_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.title


class ConsentResponse(TenantScopedModel):
    YES, NO, ACK = "yes", "no", "ack"
    form = models.ForeignKey(ConsentForm, on_delete=models.CASCADE, related_name="responses")
    student = models.ForeignKey("students.Student", on_delete=models.CASCADE, related_name="consent_responses")
    guardian_user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    decision = models.CharField(max_length=3)
    answers = models.JSONField(default=list, blank=True)  # [{"label", "answer"}]
    signed_name = models.CharField(max_length=120)
    signature = models.TextField(help_text="PNG data URL drawn on the phone")
    signed_at = models.DateTimeField()
    receipt = models.CharField(max_length=16, help_text="Short code proving what was signed")
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=200, blank=True)

    LABELS = {YES: "Yes, I agree", NO: "No, I don't agree", ACK: "Read and acknowledged"}

    def get_decision_label(self):
        return self.LABELS.get(self.decision, self.decision)

    class Meta:
        ordering = ["-signed_at"]
        constraints = [models.UniqueConstraint(fields=["form", "student"], name="one_response_per_child")]
