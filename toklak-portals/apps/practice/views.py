from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.academics.access import visible_classes
from apps.accounts.decorators import require_perm
from apps.cbt.models import QuestionBank
from apps.familylink import access as fam

from . import services
from .models import PracticeSession


def _is_staff(m):
    return m.has_perm("results.enter") or m.has_perm("academics.manage") or m.has_perm("students.view_all")


@require_perm("academics.view")
def home(request):
    m = request.membership
    student = services.student_for(request)
    if student is not None:
        banks = list(services.banks_for(request.school))
        groups = {}
        for b in banks:
            groups.setdefault(b.get_practice_exam_display() if b.practice_exam else "School practice", []).append(b)
        return render(request, "practice/student.html", {
            "student": student, "groups": groups, "counts": services.COUNTS,
            "recent": PracticeSession.objects.filter(student=student).select_related("bank__subject")[:10],
            "weak": services.weakness(student), "weak_banks": {b.subject_id: b for b in banks}})
    if _is_staff(m):
        classes = list(visible_classes(m).filter(is_active=True))
        cls = next((c for c in classes if str(c.pk) == request.GET.get("class", "")), classes[0] if classes else None)
        rows = services.class_overview(cls) if cls else []
        return render(request, "practice/staff.html", {
            "classes": classes, "cls": cls, "rows": rows,
            "weak": services.class_weak_topics([r["student"] for r in rows]) if rows else [],
            "open_banks": services.banks_for(request.school)})
    link, links = fam.resolve_active_child(request)
    if link is not None:
        if not fam.can_view(link, "results"):
            messages.info(request, "The school hasn't shared learning progress for this child with you.")
            return redirect("familylink:portal")
        child = link.student
        return render(request, "practice/parent.html", {
            "child": child, "links": links,
            "recent": PracticeSession.objects.filter(student=child, finished_at__isnull=False)
            .select_related("bank__subject")[:10], "weak": services.weakness(child)})
    raise PermissionDenied


@require_perm("academics.view")
@require_POST
def start(request):
    student = services.student_for(request)
    if student is None:
        raise PermissionDenied
    bank = get_object_or_404(QuestionBank, pk=request.POST.get("bank"), school=request.school)
    try:
        s = services.start(student=student, bank=bank, count=int(request.POST.get("count") or 20),
                           topic=request.POST.get("topic", ""), weak=request.POST.get("weak") == "1",
                           minutes=int(request.POST.get("minutes") or 0))
    except (services.PracticeError, ValueError) as exc:
        messages.error(request, str(exc) or "Check your choices.")
        return redirect("practice:home")
    return redirect("practice:take", pk=s.pk)


def _own_session(request, pk):
    student = services.student_for(request)
    if student is None:
        raise PermissionDenied
    return get_object_or_404(PracticeSession.objects.select_related("bank__subject"), pk=pk, student=student,
                             school=request.school)


@require_perm("academics.view")
def take(request, pk):
    s = _own_session(request, pk)
    if s.finished_at:
        return redirect("practice:result", pk=s.pk)
    if request.method == "POST":
        positions = {k[1:]: v for k, v in request.POST.items() if k.startswith("q") and k[1:].isdigit()}
        services.finish(session=s, positions=positions)
        return redirect("practice:result", pk=s.pk)
    left = max(0, int((s.deadline - timezone.now()).total_seconds())) if s.deadline else None
    return render(request, "practice/take.html", {"s": s, "paper": services.paper(s), "seconds_left": left})


@require_perm("academics.view")
def result(request, pk):
    student = services.student_for(request)
    s = get_object_or_404(PracticeSession.objects.select_related("bank__subject", "student"), pk=pk,
                          school=request.school)
    if student is None or s.student_id != student.pk:
        link = fam.link_for(request.user, request.school, s.student_id)
        staff_ok = _is_staff(request.membership) and visible_classes(request.membership).filter(
            pk=getattr(services.enrolled_class(s.student), "pk", None)).exists()
        if not (fam.can_view(link, "results") or staff_ok):
            raise PermissionDenied
    if not s.finished_at:
        return redirect("practice:take", pk=s.pk)
    return render(request, "practice/result.html", {"s": s, "review": services.review(s),
                                                    "topics": services.topic_breakdown(s),
                                                    "own": student is not None and s.student_id == student.pk})


@require_perm("academics.view")
@require_POST
def explain(request, pk, qid):
    s = _own_session(request, pk)
    try:
        services.explain(membership=request.membership, session=s, question_id=qid)
    except services.PracticeError as exc:
        messages.error(request, str(exc))
    from django.urls import reverse
    return redirect(reverse("practice:result", args=[s.pk]) + f"#q{qid}")


@require_perm("academics.view")
@require_POST
def bank_settings(request, pk):
    bank = get_object_or_404(QuestionBank, pk=pk, school=request.school)
    try:
        services.set_practice(membership=request.membership, bank=bank, open_=request.POST.get("open") == "1",
                              exam=request.POST.get("exam", ""), request=request)
        messages.success(request, "Exam practice " + ("switched on." if bank.practice_open else "switched off."))
    except services.PracticeError as exc:
        messages.error(request, str(exc))
    return redirect("cbt:bank", pk=pk)
