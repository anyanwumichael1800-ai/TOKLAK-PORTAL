import json

from django import forms
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db.models import Count, Q
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.academics.models import ClassSubject, SchoolClass, Subject
from apps.accounts.decorators import require_perm
from apps.familylink.access import own_student_record

from . import services
from .models import LETTERS, Attempt, Question, QuestionBank, Test

DT = forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M")


def _subjects(m):
    if m.has_perm("academics.manage"):
        return Subject.objects.filter(school=m.school)
    return Subject.objects.filter(pk__in=ClassSubject.objects.filter(school=m.school, teacher=m.user).values("subject"))


def _bank(request, pk):
    b = get_object_or_404(QuestionBank.objects.select_related("subject"), pk=pk, school=request.school)
    if not services.can_manage_subject(request.membership, b.subject):
        raise Http404
    return b


def _test(request, pk):
    t = get_object_or_404(Test.objects.select_related("bank__subject", "school_class"), pk=pk, school=request.school)
    if not services.can_manage_subject(request.membership, t.bank.subject, t.school_class):
        raise Http404
    return t


@require_perm("academics.view")
def home(request):
    m = request.membership
    if own_student_record(request.user, request.school) and not _subjects(m).exists():
        return redirect("cbt:student_home")
    subjects = _subjects(m)
    if request.method == "POST":
        subj = get_object_or_404(subjects, pk=request.POST.get("subject"))
        try:
            b = services.create_bank(membership=m, subject=subj, name=request.POST.get("name", ""), request=request)
        except services.CBTError as exc:
            messages.error(request, str(exc))
            return redirect("cbt:home")
        return redirect("cbt:bank", pk=b.pk)
    banks = QuestionBank.objects.filter(school=request.school, subject__in=subjects).select_related("subject") \
        .annotate(n=Count("questions", filter=Q(questions__is_active=True)))
    tests = Test.objects.filter(school=request.school, bank__in=banks).select_related("school_class", "bank__subject")
    return render(request, "cbt/home.html", {"banks": banks, "tests": tests[:100], "subjects": subjects,
                                             "now": timezone.now()})


@require_perm("academics.view")
def bank(request, pk):
    b = _bank(request, pk)
    if request.method == "POST":
        a = request.POST.get("action")
        try:
            if a == "import":
                added, errors = services.import_questions(membership=request.membership, bank=b,
                                                          upload=request.FILES["file"], request=request)
                messages.success(request, f"Imported {added} question(s).")
                for e in errors[:10]:
                    messages.warning(request, e)
            elif a == "remove":
                Question.objects.filter(bank=b, pk=request.POST.get("question")).update(is_active=False)
                messages.success(request, "Question removed from future tests.")
            else:
                opts = [request.POST.get(f"opt{L}", "") for L in LETTERS]
                services.add_question(membership=request.membership, bank=b, text=request.POST.get("text", ""),
                                      options=opts, correct=LETTERS.find(request.POST.get("correct", "")),
                                      marks=int(request.POST.get("marks") or 1), topic=request.POST.get("topic", ""),
                                      explanation=request.POST.get("explanation", ""))
                messages.success(request, "Question added.")
        except (services.CBTError, ValueError, KeyError) as exc:
            messages.error(request, str(exc) or "Choose a file.")
        return redirect("cbt:bank", pk=pk)
    return render(request, "cbt/bank.html", {"b": b, "questions": b.questions.filter(is_active=True),
                                             "letters": LETTERS})


class TestForm(forms.ModelForm):
    class Meta:
        model = Test
        fields = ["title", "kind", "bank", "school_class", "number_of_questions", "duration_minutes", "opens_at",
                  "closes_at", "attempts_allowed", "show_results", "component"]
        widgets = {"opens_at": DT, "closes_at": DT}
        labels = {"school_class": "Class", "component": "Send scores to (optional)"}

    def __init__(self, *args, membership, **kwargs):
        super().__init__(*args, **kwargs)
        from apps.academics.access import current_term
        from apps.results.models import AssessmentComponent
        subjects = _subjects(membership)
        self.fields["bank"].queryset = QuestionBank.objects.filter(school=membership.school, subject__in=subjects)
        if membership.has_perm("academics.manage"):
            self.fields["school_class"].queryset = SchoolClass.objects.filter(school=membership.school, is_active=True)
        else:
            self.fields["school_class"].queryset = SchoolClass.objects.filter(
                pk__in=ClassSubject.objects.filter(school=membership.school, teacher=membership.user)
                .values("school_class"))
        term = current_term(membership.school)
        self.fields["component"].queryset = AssessmentComponent.objects.filter(term=term) if term else \
            AssessmentComponent.objects.none()
        for f in ("opens_at", "closes_at"):
            self.fields[f].input_formats = ["%Y-%m-%dT%H:%M"]


@require_perm("academics.view")
def test_edit(request, pk=None):
    t = _test(request, pk) if pk else None
    now = timezone.localtime().replace(second=0, microsecond=0)
    form = TestForm(request.POST or None, instance=t, membership=request.membership,
                    initial=None if t else {"opens_at": now, "closes_at": now + timezone.timedelta(days=7)})
    if request.method == "POST" and form.is_valid():
        try:
            t = services.save_test(membership=request.membership, data=form.cleaned_data, instance=t, request=request)
        except services.CBTError as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, "Test saved. Publish it when you're ready.")
            return redirect("cbt:test", pk=t.pk)
    return render(request, "cbt/test_form.html", {"form": form, "t": t})


@require_perm("academics.view")
def test_detail(request, pk):
    t = _test(request, pk)
    if request.method == "POST":
        a = request.POST.get("action")
        try:
            if a in (Test.DRAFT, Test.PUBLISHED, Test.CLOSED):
                services.set_status(membership=request.membership, test=t, status=a, request=request)
                messages.success(request, f"Test {a}.")
            elif a == "send":
                n = services.send_to_results(membership=request.membership, test=t, request=request)
                messages.success(request, f"{n} score(s) sent to {t.component.name}.")
        except services.CBTError as exc:
            messages.error(request, str(exc))
        return redirect("cbt:test", pk=pk)
    return render(request, "cbt/test.html", {"t": t, "best": services.best_attempts(t),
                                             "items": services.item_analysis(t)[:30], "open": services.is_open(t)})


# ------------------------------------------------------------------ students

def _student(request):
    s = own_student_record(request.user, request.school)
    if s is None:
        raise PermissionDenied
    return s


@require_perm("academics.view")
def student_home(request):
    s = _student(request)
    now = timezone.now()
    rows = []
    for t in services.tests_for_student(s):
        attempts = list(Attempt.objects.filter(test=t, student=s))
        for a in attempts:
            services.finish_if_expired(a)
        rows.append({"t": t, "attempts": attempts, "open": services.is_open(t, now),
                     "can_start": services.is_open(t, now) and (len(attempts) < t.attempts_allowed or any(
                         a.status == Attempt.IN_PROGRESS for a in attempts)),
                     "upcoming": t.status == Test.PUBLISHED and now < t.opens_at})
    return render(request, "cbt/student_home.html", {"rows": rows})


@require_perm("academics.view")
def take(request, pk):
    s = _student(request)
    t = get_object_or_404(Test, pk=pk, school=request.school)
    try:
        a = services.start(student=s, test=t)
    except services.CBTError as exc:
        messages.error(request, str(exc))
        return redirect("cbt:student_home")
    if a.status == Attempt.SUBMITTED:
        return redirect("cbt:result", pk=a.pk)
    return render(request, "cbt/take.html", {"t": t, "a": a, "paper": services.paper(a),
                                             "seconds_left": max(0, int((a.deadline - timezone.now()).total_seconds()))})


@require_perm("academics.view")
@require_POST
def save_answer(request, pk):
    s = _student(request)
    a = get_object_or_404(Attempt, pk=pk, student=s, school=request.school)
    try:
        body = json.loads(request.body or b"{}")
        services.answer(attempt=a, question_id=int(body["q"]), position=int(body["pos"]),
                        focus_lost=body.get("focus_lost"))
    except services.CBTError as exc:
        return JsonResponse({"ok": False, "error": str(exc), "done": True})
    except (ValueError, KeyError, TypeError):
        return JsonResponse({"ok": False, "error": "Bad request."}, status=400)
    return JsonResponse({"ok": True})


@require_perm("academics.view")
@require_POST
def submit(request, pk):
    s = _student(request)
    a = get_object_or_404(Attempt, pk=pk, student=s, school=request.school)
    # Answers posted with the form are saved first (covers a failed autosave).
    for key, val in request.POST.items():
        if key.startswith("q") and key[1:].isdigit():
            try:
                services.answer(attempt=a, question_id=int(key[1:]), position=int(val))
            except (services.CBTError, ValueError):
                break
    services.submit(attempt=a)
    messages.success(request, "Submitted. Well done!")
    return redirect("cbt:result", pk=a.pk)


@require_perm("academics.view")
def result(request, pk):
    s = own_student_record(request.user, request.school)
    a = get_object_or_404(Attempt.objects.select_related("test", "student"), pk=pk, school=request.school)
    staff = services.can_manage_subject(request.membership, a.test.bank.subject, a.test.school_class)
    if not staff and (s is None or a.student_id != s.pk):
        raise Http404
    a = services.finish_if_expired(a)
    visible = staff or services.results_visible(a)
    return render(request, "cbt/result.html", {"a": a, "visible": visible, "staff": staff,
                                               "review": services.review(a) if visible and (
                                                   staff or a.test.show_results == "immediately"
                                                   or a.test.status == Test.CLOSED) else [],
                                               "letters": LETTERS})
