from datetime import datetime

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.academics.models import SchoolClass, Subject
from apps.accounts.decorators import require_perm
from apps.core.files import FileRejected, store_upload
from apps.familylink import access as fam

from . import services
from .models import Homework, Submission


def _staff(m):
    return m.has_perm("homework.set") or m.has_perm("academics.manage")


@require_perm("academics.view")
def home(request):
    m = request.membership
    student = fam.own_student_record(request.user, request.school)
    if student is not None:
        subs = {s.homework_id: s for s in Submission.objects.filter(student=student)}
        now = timezone.now()
        rows = [{"hw": h, "sub": subs.get(h.pk), "overdue": h.due_at < now and h.pk not in subs}
                for h in services.for_student(student)[:60]]
        return render(request, "homework/student.html", {"rows": rows, "now": now})
    if _staff(m):
        if request.method == "POST":
            return _create(request)
        pairs = services.teaching(m)
        hws = list(services.visible_homework(m)[:80])
        counts = {}
        for hw_id in Submission.objects.filter(homework__in=hws).values_list("homework_id", flat=True):
            counts[hw_id] = counts.get(hw_id, 0) + 1
        return render(request, "homework/staff.html", {
            "pairs": pairs, "rows": [{"hw": h, "handed": counts.get(h.pk, 0)} for h in hws],
            "default_due": (timezone.localtime() + timezone.timedelta(days=3)).replace(hour=8, minute=0)})
    link, links = fam.resolve_active_child(request)
    if link is not None:
        child = link.student
        subs = {s.homework_id: s for s in Submission.objects.filter(student=child)}
        now = timezone.now()
        rows = [{"hw": h, "sub": subs.get(h.pk), "overdue": h.due_at < now and h.pk not in subs}
                for h in services.for_student(child)[:40]]
        return render(request, "homework/parent.html", {"child": child, "rows": rows,
                                                        "show_scores": fam.can_view(link, "results")})
    raise PermissionDenied


def _create(request):
    m = request.membership
    try:
        cls = get_object_or_404(SchoolClass, pk=request.POST.get("school_class"), school=request.school)
        subj = get_object_or_404(Subject, pk=request.POST.get("subject"), school=request.school)
        due = timezone.make_aware(datetime.strptime(request.POST.get("due_at", ""), "%Y-%m-%dT%H:%M"))
        max_score = int(request.POST["max_score"]) if request.POST.get("max_score") else None
        att = None
        if request.FILES.get("attachment"):
            att = store_upload(request.FILES["attachment"], school=request.school, owner=request.user,
                               purpose="homework", allowed_kinds=("image", "pdf"))
        hw = services.create(membership=m, school_class=cls, subject=subj, title=request.POST.get("title", ""),
                             instructions=request.POST.get("instructions", ""), due_at=due, max_score=max_score,
                             allow_late=request.POST.get("allow_late") == "1", attachment=att,
                             tell_parents=request.POST.get("tell_parents") == "1", request=request)
    except (services.HomeworkError, FileRejected, ValueError) as exc:
        messages.error(request, str(exc) if not isinstance(exc, ValueError) else "Check the due date and score.")
        return redirect("homework:home")
    messages.success(request, f"Homework set for {cls.name}. Students have been told.")
    return redirect("homework:detail", pk=hw.pk)


def _staff_hw(request, pk):
    hw = get_object_or_404(Homework.objects.select_related("school_class", "subject"), pk=pk, school=request.school)
    if not services.can_set(request.membership, hw.school_class, hw.subject):
        raise PermissionDenied
    return hw


@require_perm("academics.view")
def detail(request, pk):
    hw = _staff_hw(request, pk)
    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action == "mark":
                sub = get_object_or_404(Submission, pk=request.POST.get("submission"), homework=hw)
                score = int(request.POST["score"]) if request.POST.get("score") else None
                services.mark(membership=request.membership, submission=sub, score=score,
                              feedback=request.POST.get("feedback", ""), request=request)
                messages.success(request, f"Marked {sub.student.first_name}'s work.")
            elif action == "remind":
                n = services.remind(membership=request.membership, homework=hw, request=request)
                messages.success(request, f"Reminded {n} student(s) and their parents.")
            elif action == "cancel":
                hw.cancelled_at = timezone.now()
                hw.save(update_fields=["cancelled_at", "updated_at"])
                messages.success(request, "Homework cancelled. Students no longer see it.")
        except (services.HomeworkError, ValueError) as exc:
            messages.error(request, str(exc) if not isinstance(exc, ValueError) else "Enter a whole-number score.")
        return redirect("homework:detail", pk=pk)
    subs = {s.student_id: s for s in hw.submissions.select_related("file")}
    rows = [{"student": st, "sub": subs.get(st.pk)} for st in services.roster(hw.school_class)]
    return render(request, "homework/detail.html", {"hw": hw, "rows": rows,
                                                    "handed": sum(1 for r in rows if r["sub"]),
                                                    "past_due": hw.due_at < timezone.now()})


@require_perm("academics.view")
def student_detail(request, pk):
    student = fam.own_student_record(request.user, request.school)
    if student is None:
        if _staff(request.membership):
            return redirect("homework:detail", pk=pk)
        raise PermissionDenied
    hw = get_object_or_404(services.for_student(student), pk=pk)
    sub = Submission.objects.filter(homework=hw, student=student).first()
    if request.method == "POST":
        try:
            f = None
            if request.FILES.get("file"):
                f = store_upload(request.FILES["file"], school=request.school, owner=request.user,
                                 purpose="homework", allowed_kinds=("image", "pdf"))
            services.submit(student=student, homework=hw, text=request.POST.get("text", ""), file=f)
            messages.success(request, "Handed in. You can change it until your teacher marks it.")
        except (services.HomeworkError, FileRejected) as exc:
            messages.error(request, str(exc))
        return redirect("homework:student_detail", pk=pk)
    return render(request, "homework/student_detail.html", {"hw": hw, "sub": sub, "now": timezone.now()})
