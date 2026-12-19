"""Self-paced exam practice on CBT question banks a teacher has opened for practice."""
from django.conf import settings
from django.db import models

from apps.core.models import TenantScopedModel


class PracticeSession(TenantScopedModel):
    student = models.ForeignKey("students.Student", on_delete=models.CASCADE, related_name="practice_sessions")
    bank = models.ForeignKey("cbt.QuestionBank", on_delete=models.CASCADE, related_name="practice_sessions")
    topic = models.CharField(max_length=300, blank=True)  # "" = all topics; "weak" sessions list their topics
    question_ids = models.JSONField(default=list)
    option_orders = models.JSONField(default=dict)  # qid → shuffled original indexes
    answers = models.JSONField(default=dict)        # qid → original index chosen
    started_at = models.DateTimeField()
    deadline = models.DateTimeField(null=True, blank=True)  # None = untimed
    finished_at = models.DateTimeField(null=True, blank=True)
    score = models.PositiveIntegerField(default=0)
    max_score = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["-started_at"]

    @property
    def percent(self):
        return round(100 * self.score / self.max_score) if self.max_score else 0


class PracticeItem(TenantScopedModel):
    """One question answered in a finished session; used for topic strengths and weaknesses."""
    session = models.ForeignKey(PracticeSession, on_delete=models.CASCADE, related_name="items")
    student = models.ForeignKey("students.Student", on_delete=models.CASCADE, related_name="+")
    question = models.ForeignKey("cbt.Question", on_delete=models.CASCADE, related_name="+")
    subject = models.ForeignKey("academics.Subject", on_delete=models.CASCADE, related_name="+")
    topic = models.CharField(max_length=120, blank=True)
    correct = models.BooleanField()

    class Meta:
        indexes = [models.Index(fields=["student", "subject", "topic"])]


class OmegaExplanation(TenantScopedModel):
    """Omega's explanation of a question, made once and shared by every student who asks."""
    question = models.OneToOneField("cbt.Question", on_delete=models.CASCADE, related_name="omega_explanation")
    text = models.TextField()
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
