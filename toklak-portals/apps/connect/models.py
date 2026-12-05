from django.conf import settings
from django.db import models

from apps.core.models import TenantScopedModel


class Announcement(TenantScopedModel):
    EVERYONE, STAFF, PARENTS, STUDENTS, CLASSES = "everyone", "staff", "parents", "students", "classes"
    AUDIENCE_CHOICES = [(EVERYONE, "Everyone in the school"), (STAFF, "All staff"), (PARENTS, "All parents & guardians"),
                        (STUDENTS, "All students"), (CLASSES, "Specific classes (parents, students & their teachers)")]

    title = models.CharField(max_length=160)
    body = models.TextField()
    audience = models.CharField(max_length=10, choices=AUDIENCE_CHOICES)
    classes = models.ManyToManyField("academics.SchoolClass", blank=True, related_name="announcements")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    sent_at = models.DateTimeField(null=True, blank=True)
    # Frozen at sending: exactly who received it.
    recipients = models.ManyToManyField(settings.AUTH_USER_MODEL, blank=True, related_name="announcements_received")

    class Meta:
        ordering = ["-sent_at", "-created_at"]

    def __str__(self):
        return self.title


class Conversation(TenantScopedModel):
    DIRECT, CLASS_GROUP = "direct", "class_group"
    kind = models.CharField(max_length=12, default=DIRECT, choices=[(DIRECT, "Direct"), (CLASS_GROUP, "Class group")])
    # Class groups: members are worked out live (teachers of the class + verified
    # guardians of its current students), never copied, so they're always right.
    school_class = models.OneToOneField("academics.SchoolClass", null=True, blank=True, on_delete=models.CASCADE,
                                        related_name="group")
    parents_can_post = models.BooleanField(default=False)
    subject = models.CharField(max_length=160, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    last_message_at = models.DateTimeField(null=True, blank=True, db_index=True)

    class Meta:
        ordering = ["-last_message_at"]


class Participant(TenantScopedModel):
    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name="participants")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="conversations")
    last_read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["conversation", "user"], name="one_participant_row")]


class Message(TenantScopedModel):
    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name="messages")
    sender = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    body = models.TextField(max_length=4000)
    hidden_at = models.DateTimeField(null=True, blank=True)
    hidden_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                  related_name="+")
    hidden_reason = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["created_at"]


class MessageReport(TenantScopedModel):
    OPEN, HIDDEN, DISMISSED = "open", "hidden", "dismissed"
    message = models.ForeignKey(Message, on_delete=models.CASCADE, related_name="reports")
    reporter = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    reason = models.CharField(max_length=300)
    status = models.CharField(max_length=10, default=OPEN, db_index=True)
    resolved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="+")
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["message", "reporter"], name="one_report_per_person")]


class MessageAttachment(TenantScopedModel):
    message = models.ForeignKey(Message, on_delete=models.CASCADE, related_name="attachments")
    file = models.OneToOneField("core.StoredFile", on_delete=models.CASCADE, related_name="message_attachment")


class CallRoom(TenantScopedModel):
    """A short-lived private Daily video room for one direct conversation."""
    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name="calls")
    name = models.CharField(max_length=80, unique=True)
    url = models.URLField()
    expires_at = models.DateTimeField()
    started_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-created_at"]
