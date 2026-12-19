"""Computer-based tests: question banks, tests, attempts. Correct answers never
leave the server; option order is shuffled per attempt; timing is enforced on
the server."""
from django.conf import settings
from django.db import models

from apps.core.models import TenantScopedModel

LETTERS = "ABCDE"


class QuestionBank(TenantScopedModel):
    subject = models.ForeignKey("academics.Subject", on_delete=models.CASCADE, related_name="question_banks")
    name = models.CharField(max_length=120, help_text='e.g. "JSS 1 Mathematics" or "WAEC Biology practice"')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    # Exam practice: students may practise on this bank any time, with corrections.
    EXAMS = [("", "School practice"), ("waec", "WAEC (SSCE)"), ("neco", "NECO"), ("bece", "BECE (Junior WAEC)"),
             ("jamb", "JAMB (UTME)")]
    practice_open = models.BooleanField(default=False)
    practice_exam = models.CharField(max_length=6, choices=EXAMS, blank=True)

    class Meta:
        ordering = ["subject__name", "name"]

    def __str__(self):
        return self.name


class Question(TenantScopedModel):
    bank = models.ForeignKey(QuestionBank, on_delete=models.CASCADE, related_name="questions")
    text = models.TextField()
    options = models.JSONField(help_text="2–5 option texts, in order A–E")
    correct = models.PositiveSmallIntegerField(help_text="Index of the correct option (0 = A)")
    marks = models.PositiveSmallIntegerField(default=1)
    topic = models.CharField(max_length=120, blank=True)
    explanation = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    ai_generated = models.BooleanField(default=False)

    class Meta:
        ordering = ["pk"]

    def __str__(self):
        return self.text[:60]


class Test(TenantScopedModel):
    PRACTICE, CA, EXAM, MOCK = "practice", "ca", "exam", "mock"
    KINDS = [(PRACTICE, "Practice"), (CA, "Continuous assessment"), (EXAM, "Examination"),
             (MOCK, "Mock (WAEC / NECO / JAMB style)")]
    DRAFT, PUBLISHED, CLOSED = "draft", "published", "closed"
    SHOW = [("immediately", "Immediately, with corrections"), ("after_close", "After the test closes"),
            ("never", "Not shown to students")]
    title = models.CharField(max_length=160)
    kind = models.CharField(max_length=10, choices=KINDS, default=PRACTICE)
    bank = models.ForeignKey(QuestionBank, on_delete=models.PROTECT, related_name="tests")
    school_class = models.ForeignKey("academics.SchoolClass", on_delete=models.CASCADE, related_name="cbt_tests")
    number_of_questions = models.PositiveSmallIntegerField(default=20)
    duration_minutes = models.PositiveSmallIntegerField(default=30)
    opens_at = models.DateTimeField()
    closes_at = models.DateTimeField()
    attempts_allowed = models.PositiveSmallIntegerField(default=1)
    show_results = models.CharField(max_length=12, choices=SHOW, default="after_close")
    component = models.ForeignKey("results.AssessmentComponent", null=True, blank=True, on_delete=models.SET_NULL,
                                  related_name="+", help_text="Optional: the CA/exam column these scores go into")
    status = models.CharField(max_length=10, default=DRAFT)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-opens_at"]

    def __str__(self):
        return self.title


class Attempt(TenantScopedModel):
    IN_PROGRESS, SUBMITTED = "in_progress", "submitted"
    test = models.ForeignKey(Test, on_delete=models.CASCADE, related_name="attempts")
    student = models.ForeignKey("students.Student", on_delete=models.CASCADE, related_name="cbt_attempts")
    started_at = models.DateTimeField()
    deadline = models.DateTimeField()
    submitted_at = models.DateTimeField(null=True, blank=True)
    question_ids = models.JSONField(default=list)
    option_orders = models.JSONField(default=dict)  # qid → shuffled list of original option indexes
    answers = models.JSONField(default=dict)        # qid → original option index chosen
    score = models.PositiveIntegerField(default=0)
    max_score = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=12, default=IN_PROGRESS)
    focus_lost = models.PositiveIntegerField(default=0, help_text="Times the student left the test page")
    auto_submitted = models.BooleanField(default=False)

    class Meta:
        ordering = ["-started_at"]
