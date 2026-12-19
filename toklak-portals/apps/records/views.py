import datetime

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db.models import Count
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from apps.accounts.decorators import school_required
from apps.accounts.models import Membership, User
from apps.core.files import FileRejected
from apps.familylink import access as fam

from . import services
from .models import BehaviourNote, Department, DisciplineCase, StaffDocument, StudentDocument


@school_required
def student(request, pk):
    m = request.membership
    s = services.student_for(m, pk)
    if s is None:
        raise Http404
    can_docs, can_beh, can_disc = (m.has_perm("students.manage"), m.has_perm("students.behaviour"),
                                   m.has_perm("students.discipline"))
    if request.method == "POST":
        a = request.POST.get("action")
        try:
            if a == "document":
                services.add_document(membership=m, student=s, kind=request.POST.get("kind", "other"),
                                      title=request.POST.get("title", ""), upload=request.FILES.get("file"),
                                      request=request)
                messages.success(request, "Document uploaded.")
            elif a == "behaviour":
                services.add_behaviour(membership=m, student=s, kind=request.POST.get("kind", ""),
                                       category=request.POST.get("category", ""), note=request.POST.get("note", ""),
                                       share=request.POST.get("share") == "1", request=request)
                messages.success(request, "Behaviour note saved.")
            elif a == "discipline":
                services.add_discipline(
                    membership=m, student=s, happened_on=datetime.date.fromisoformat(request.POST.get("happened_on")),
                    what=request.POST.get("what", ""), action=request.POST.get("disc_action", ""),
                    days=request.POST.get("days") or 0, parents_informed=request.POST.get("informed") == "1",
                    request=request)
                messages.success(request, "Discipline case recorded.")
            elif a == "close" and can_disc:
                c = get_object_or_404(DisciplineCase, pk=request.POST.get("case"), student=s)
                c.outcome, c.closed_at = request.POST.get("outcome", "")[:2000], timezone.now()
                c.save(update_fields=["outcome", "closed_at", "updated_at"])
                messages.success(request, "Case closed.")
        except (services.RecordsError, FileRejected, ValueError, TypeError) as exc:
            messages.error(request, str(exc) or "Check the form.")
        return redirect("records:student", pk=pk)
    ctx = {"s": s, "can_docs": can_docs, "can_beh": can_beh, "can_disc": can_disc,
           "doc_kinds": StudentDocument.KINDS, "categories": BehaviourNote.CATEGORIES, "actions": DisciplineCase.ACTIONS,
           "notes": s.behaviour_notes.select_related("recorded_by")[:50],
           "cases": s.discipline_cases.select_related("recorded_by")[:30]
           if (can_disc or m.has_perm("students.behaviour")) else [],
           "documents": s.documents.select_related("file")[:50] if can_docs else [],
           "today": timezone.localdate()}
    if m.has_perm("health.manage"):
        from apps.ops.models import WelfareCase
        ctx["welfare"] = WelfareCase.objects.filter(student=s).exclude(status="closed")
    if s.status == "graduated":
        from apps.ops.models import AlumniProfile
        ctx["alumni"] = AlumniProfile.objects.filter(student=s).first()
    return render(request, "records/student.html", ctx)


@school_required
def child(request):
    link, links = fam.resolve_active_child(request)
    if link is None:
        raise PermissionDenied
    c = link.student
    return render(request, "records/child.html", {
        "child": c, "notes": BehaviourNote.objects.filter(student=c, shared_with_parents=True)[:50]})


def _staff_user(request, user_id):
    m = request.membership
    if not (m.has_perm("hr.manage") or user_id == request.user.pk):
        raise PermissionDenied
    get_object_or_404(Membership, school=request.school, user_id=user_id, status="active")
    return get_object_or_404(User, pk=user_id)


@school_required
def staff(request, user_id):
    u = _staff_user(request, user_id)
    m = request.membership
    if request.method == "POST":
        try:
            services.add_staff_document(membership=m, staff_user=u, kind=request.POST.get("kind", "other"),
                                        title=request.POST.get("title", ""), upload=request.FILES.get("file"),
                                        request=request)
            messages.success(request, "Document uploaded.")
        except (services.RecordsError, FileRejected) as exc:
            messages.error(request, str(exc))
        return redirect("records:staff", user_id=user_id)
    from apps.ops.models import Contract, LeaveRequest, PerformanceReview, Training
    return render(request, "records/staff.html", {
        "u": u, "kinds": StaffDocument.KINDS, "hr": m.has_perm("hr.manage"),
        "documents": StaffDocument.objects.filter(school=request.school, staff=u).select_related("file"),
        "contracts": Contract.objects.filter(school=request.school, staff=u),
        "reviews": PerformanceReview.objects.filter(school=request.school, staff=u),
        "training": Training.objects.filter(school=request.school, staff=u),
        "leave": LeaveRequest.objects.filter(school=request.school, user=u)[:10]})


@school_required
def departments(request):
    m = request.membership
    manage = m.has_perm("hr.manage") or m.has_perm("users.manage")
    if not (manage or m.has_perm("teachers_staff.view")):
        raise PermissionDenied
    if request.method == "POST":
        if not manage:
            raise PermissionDenied
        name = request.POST.get("name", "").strip()[:80]
        head = Membership.objects.filter(school=request.school, user_id=request.POST.get("head") or 0,
                                         status="active").first()
        if name:
            d, _ = Department.objects.get_or_create(school=request.school, name=name)
            d.head = head.user if head else d.head
            d.description = request.POST.get("description", d.description)[:200]
            d.save()
            messages.success(request, f"Department {name} saved.")
        return redirect("records:departments")
    from apps.staff.models import StaffProfile
    counts = dict(StaffProfile.objects.filter(school=request.school, is_active=True).exclude(department="")
                  .values_list("department").annotate(n=Count("id")).values_list("department", "n"))
    lower = {k.lower(): v for k, v in counts.items()}
    deps = list(Department.objects.filter(school=request.school).select_related("head"))
    for d in deps:
        d.n = lower.get(d.name.lower(), 0)
        d.staff = StaffProfile.objects.filter(school=request.school, is_active=True, department__iexact=d.name) \
            .select_related("user")
    known = {d.name.lower() for d in deps}
    unlisted = sorted(k for k in counts if k.lower() not in known)
    staff_users = User.objects.filter(memberships__school=request.school, memberships__status="active") \
        .exclude(memberships__role__key__in=("parent", "student")).distinct().order_by("full_name")
    return render(request, "records/departments.html", {"deps": deps, "manage": manage, "unlisted": unlisted,
                                                        "staff_users": staff_users})
