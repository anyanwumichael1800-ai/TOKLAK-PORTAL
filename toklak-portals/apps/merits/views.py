import re

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.accounts.decorators import require_perm, school_required
from apps.familylink import access as fam
from apps.students.models import Student

from . import services
from .models import House, HouseMember, MeritAward


@school_required
def home(request):
    m, school = request.membership, request.school
    since = services.period_start(school)
    houses = services.house_table(school, since)
    student = fam.own_student_record(request.user, school)
    if student is not None:
        hm = HouseMember.objects.filter(student=student).select_related("house").first()
        return render(request, "merits/student.html", {"me": student, "house": hm.house if hm else None,
                                                       "summary": services.student_summary(student, since),
                                                       "houses": houses})
    if m.has_perm("merits.award"):
        if request.method == "POST":
            ids = [int(x) for x in request.POST.getlist("students") if x.isdigit()]
            students = list(Student.objects.filter(school=school, pk__in=ids))
            try:
                if not students:
                    raise services.MeritError("Tick at least one student.")
                services.award(membership=m, students=students, points=request.POST.get("points"),
                               category=request.POST.get("category", ""), note=request.POST.get("note", ""),
                               request=request)
                messages.success(request, f"Points given to {len(students)} student(s). Parents have been told.")
            except services.MeritError as exc:
                messages.error(request, str(exc))
            return redirect(request.get_full_path())
        enrolls = list(services.students_in_view(m))
        classes = sorted({(e.school_class.pk, e.school_class.name, e.school_class.level_order) for e in enrolls},
                         key=lambda c: (c[2], c[1]))
        cls = request.GET.get("class") or (str(classes[0][0]) if classes else "")
        roster = [e for e in enrolls if str(e.school_class_id) == cls]
        house_of = dict(HouseMember.objects.filter(student__in=[e.student for e in roster])
                        .values_list("student_id", "house__name"))
        totals = {}
        for a in MeritAward.objects.filter(student__in=[e.student for e in roster], voided_at__isnull=True,
                                           created_at__gte=since).values("student_id", "points"):
            totals[a["student_id"]] = totals.get(a["student_id"], 0) + a["points"]
        return render(request, "merits/staff.html", {
            "classes": classes, "cls": cls, "houses": houses, "categories": MeritAward.CATEGORIES,
            "rows": [{"s": e.student, "house": house_of.get(e.student_id, ""), "total": totals.get(e.student_id, 0)}
                     for e in roster],
            "can_demerit": m.has_perm("merits.manage"),
            "top": services.top_students(school, since, class_ids=[c[0] for c in classes]),
            "recent": MeritAward.objects.filter(school=school, given_by=request.user).select_related("student")[:10]
            if not m.has_perm("merits.manage") else
            MeritAward.objects.filter(school=school).select_related("student", "given_by")[:15]})
    link, links = fam.resolve_active_child(request)
    if link is not None:
        child = link.student
        hm = HouseMember.objects.filter(student=child).select_related("house").first()
        return render(request, "merits/parent.html", {"child": child, "house": hm.house if hm else None,
                                                      "summary": services.student_summary(child, since),
                                                      "houses": houses})
    raise PermissionDenied


@require_perm("merits.manage")
@require_POST
def void(request, pk):
    a = get_object_or_404(MeritAward, pk=pk, school=request.school, voided_at__isnull=True)
    services.void(membership=request.membership, award_obj=a, request=request)
    messages.success(request, "Points cancelled.")
    return redirect("merits:home")


@require_perm("merits.manage")
def houses(request):
    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action == "add":
                name = request.POST.get("name", "").strip()[:60]
                colour = request.POST.get("colour", "#C9A227")
                if not name:
                    raise services.MeritError("Give the house a name.")
                if not re.fullmatch(r"#[0-9A-Fa-f]{6}", colour):
                    colour = "#C9A227"
                House.objects.get_or_create(school=request.school, name=name,
                                            defaults={"colour": colour, "motto": request.POST.get("motto", "")[:120]})
                messages.success(request, f"House {name} added.")
            elif action == "share":
                n = services.share_out(membership=request.membership, request=request)
                messages.success(request, f"{n} student(s) put into houses.")
            elif action == "move":
                h = get_object_or_404(House, pk=request.POST.get("house"), school=request.school)
                s = get_object_or_404(Student, pk=request.POST.get("student"), school=request.school)
                services.assign_houses(membership=request.membership, house=h, students=[s], request=request)
                messages.success(request, f"{s.first_name} moved to {h.name}.")
        except services.MeritError as exc:
            messages.error(request, str(exc))
        return redirect("merits:houses")
    from django.db.models import Count
    hs = House.objects.filter(school=request.school).annotate(n=Count("members"))
    unassigned = services.students_in_view(request.membership).exclude(
        student__in=HouseMember.objects.filter(school=request.school).values("student")).count()
    return render(request, "merits/houses.html", {"houses": hs, "unassigned": unassigned})


@school_required
def board(request):
    """Big-screen leaderboard for assembly (no names of other classes beyond the top 10)."""
    school = request.school
    since = services.period_start(school)
    return render(request, "merits/board.html", {"houses": services.house_table(school, since),
                                                 "top": services.top_students(school, since, limit=10)})
