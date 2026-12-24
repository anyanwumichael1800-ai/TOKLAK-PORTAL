from django.conf import settings
from django.db import models

from apps.core.models import TenantScopedModel


class AIWorkspace(TenantScopedModel):
    """A saved workspace: a named place for related chats, with notes Omega keeps in mind (e.g. "I teach SS2
    Chemistry; keep answers short"). The notes are the user's preferences, never rules that override safety."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="ai_workspaces")
    name = models.CharField(max_length=80)
    notes = models.TextField(blank=True, max_length=1000)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class AIConversation(TenantScopedModel):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="ai_conversations")
    title = models.CharField(max_length=120, default="New chat")
    workspace = models.ForeignKey(AIWorkspace, null=True, blank=True, on_delete=models.SET_NULL,
                                  related_name="conversations")

    class Meta:
        ordering = ["-updated_at"]


class AIMessage(TenantScopedModel):
    conversation = models.ForeignKey(AIConversation, on_delete=models.CASCADE, related_name="messages")
    role = models.CharField(max_length=10)  # user / assistant / tool
    content = models.TextField()
    tool_name = models.CharField(max_length=60, blank=True)

    class Meta:
        ordering = ["created_at"]


class AIAction(TenantScopedModel):
    """A consequential operation the AI proposed. Nothing happens until the user
    confirms; permissions are re-checked at execution; executed at most once."""

    PROPOSED, EXECUTED, REJECTED, FAILED = "proposed", "executed", "rejected", "failed"
    conversation = models.ForeignKey(AIConversation, on_delete=models.CASCADE, related_name="actions")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    tool = models.CharField(max_length=60)
    args = models.JSONField(default=dict)
    summary = models.TextField()
    steps = models.JSONField(default=list, blank=True)  # on-screen walk-through shown before Confirm
    status = models.CharField(max_length=10, default=PROPOSED)
    result = models.JSONField(default=dict, blank=True)
    executed_at = models.DateTimeField(null=True, blank=True)
    auto = models.BooleanField(default=False)            # ran without asking (a trusted routine task)
    undo = models.JSONField(default=dict, blank=True)    # how to reverse it, if it can be reversed
    undo_until = models.DateTimeField(null=True, blank=True)
    undone_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    @property
    def can_undo(self):
        from django.utils import timezone
        return (self.status == self.EXECUTED and bool(self.undo) and self.undone_at is None
                and self.undo_until is not None and timezone.now() < self.undo_until)


class AIUsage(models.Model):
    school = models.ForeignKey("tenants.School", on_delete=models.CASCADE, related_name="+")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    model = models.CharField(max_length=60)
    prompt_tokens = models.PositiveIntegerField(default=0)
    completion_tokens = models.PositiveIntegerField(default=0)
    charged_to = models.CharField(max_length=10)  # school / personal
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)


class ImportJob(TenantScopedModel):
    """Spreadsheet import following the spec's workflow: upload → map → preview →
    duplicates/errors → approve → execute → audit → results."""

    UPLOADED, PREVIEWED, EXECUTED, CANCELLED = "uploaded", "previewed", "executed", "cancelled"
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    kind = models.CharField(max_length=20, default="students")
    filename = models.CharField(max_length=150)
    headers = models.JSONField(default=list)
    rows = models.JSONField(default=list)  # raw cell values (strings)
    mapping = models.JSONField(default=dict, blank=True)
    preview = models.JSONField(default=dict, blank=True)
    status = models.CharField(max_length=10, default=UPLOADED)
    results = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-created_at"]


class VoiceUsage(models.Model):
    """Seconds of speech Omega heard (transcription) or spoke (text-to-speech), for the cost meter."""
    HEARD, SPOKEN = "heard", "spoken"
    school = models.ForeignKey("tenants.School", on_delete=models.CASCADE, related_name="+")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    kind = models.CharField(max_length=6, choices=[(HEARD, "Heard"), (SPOKEN, "Spoken")])
    seconds = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)


class VoiceProfile(models.Model):
    """A person's Omega voice: a preset voice, or (adults only, with consent) a copy of their OWN voice
    that is used only when Omega speaks to them."""
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="omega_voice")
    preset = models.CharField(max_length=20, default="marin")
    own_voice_id = models.CharField(max_length=80, blank=True)   # ElevenLabs voice id
    own_voice_created_at = models.DateTimeField(null=True, blank=True)
    consent_text = models.TextField(blank=True)                   # what they said aloud when creating it
    use_own = models.BooleanField(default=False)
    updated_at = models.DateTimeField(auto_now=True)


class AITaskList(TenantScopedModel):
    """Task planner: a checklist made from one of Omega's plans (or typed in)."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    title = models.CharField(max_length=160)
    conversation = models.ForeignKey(AIConversation, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-created_at"]


class AITask(TenantScopedModel):
    task_list = models.ForeignKey(AITaskList, on_delete=models.CASCADE, related_name="tasks")
    text = models.CharField(max_length=300)
    due_on = models.DateField(null=True, blank=True)
    done_at = models.DateTimeField(null=True, blank=True)
    position = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["position", "pk"]


class OmegaSettings(models.Model):
    """How Omega works in one school (set by the Head Admin / school settings)."""
    school = models.OneToOneField("tenants.School", on_delete=models.CASCADE, related_name="omega_settings")
    instructions = models.TextField(blank=True, max_length=3000,
                                    help_text="Standing rules Omega follows in every chat in this school.")
    trusted_tools = models.JSONField(default=list, blank=True)  # routine tasks Omega may do without asking
    briefing_on = models.BooleanField(default=True)
    briefing_hour = models.PositiveSmallIntegerField(default=7)
    briefing_email = models.BooleanField(default=False)
    warnings_on = models.BooleanField(default=True)      # weekly early-warning notes to class teachers
    whatsapp_staff = models.BooleanField(default=False)  # staff may use Omega on WhatsApp
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    updated_at = models.DateTimeField(auto_now=True)

    @classmethod
    def for_school(cls, school):
        obj = cls.objects.filter(school=school).first()
        return obj or cls(school=school)


class OmegaLesson(TenantScopedModel):
    """Something Omega learned for this school, usually from a correction ("that's DEC, not AEC")."""
    text = models.CharField(max_length=300)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["-created_at"]


class BatchJob(TenantScopedModel):
    """Many admission forms read at once, then reviewed in one table and registered together."""
    READING, REVIEW, DONE = "reading", "review", "done"
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    class_id = models.PositiveIntegerField(null=True, blank=True)
    admission_year = models.PositiveSmallIntegerField(null=True, blank=True)
    files = models.JSONField(default=list)     # [{"file_id", "name"}] one entry per form
    rows = models.JSONField(default=list)      # one dict per form once read
    status = models.CharField(max_length=10, default=READING)
    results = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-created_at"]


class OnboardingState(TenantScopedModel):
    """What one person has already seen in one school: the welcome, the tour, tips, 'New in TOKLAK'."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    welcomed_at = models.DateTimeField(null=True, blank=True)
    tour_done_at = models.DateTimeField(null=True, blank=True)
    tips_hidden = models.BooleanField(default=False)
    seen_release = models.CharField(max_length=40, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["school", "user"], name="uniq_onboarding_per_member")]
