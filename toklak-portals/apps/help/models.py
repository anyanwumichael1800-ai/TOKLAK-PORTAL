"""Support tickets: a school member asks the TOKLAK platform team for help.

SupportTicket belongs to one school (TenantScopedModel); always query it with
`SupportTicket.objects.for_school(request.school)`. Replies hang off a ticket,
so they are reached only through a ticket that was already scoped.
"""
from django.conf import settings
from django.db import models

from apps.core.models import TenantScopedModel


class SupportTicket(TenantScopedModel):
    QUESTION, PROBLEM, BILLING, FEATURE = "question", "problem", "billing", "feature"
    CATEGORY_CHOICES = [(QUESTION, "Question"), (PROBLEM, "Problem"), (BILLING, "Billing"),
                        (FEATURE, "Feature request")]
    OPEN, ANSWERED, CLOSED = "open", "answered", "closed"
    STATUS_CHOICES = [(OPEN, "Open"), (ANSWERED, "Answered"), (CLOSED, "Closed")]

    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL,
                                   related_name="support_tickets")
    subject = models.CharField(max_length=160)
    message = models.TextField(max_length=5000)
    category = models.CharField(max_length=12, choices=CATEGORY_CHOICES, default=QUESTION)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=OPEN, db_index=True)

    class Meta:
        ordering = ["-updated_at"]
        indexes = [models.Index(fields=["school", "status"])]

    def __str__(self):
        return f"#{self.pk} {self.subject}"


class SupportReply(models.Model):
    ticket = models.ForeignKey(SupportTicket, on_delete=models.CASCADE, related_name="replies")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    body = models.TextField(max_length=5000)
    from_platform = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]

    def __str__(self):
        return f"Reply on #{self.ticket_id}"
