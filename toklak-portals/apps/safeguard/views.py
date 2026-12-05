from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from apps.accounts.decorators import require_perm, school_required
from apps.students.models import Student

from . import services
from .models import Consent, DataRequest, PickupLog, PickupPerson


@school_required
def parent(request):
    links = list(services.parent_links(request.user, request.school))
    if not links:
        raise PermissionDenied
    kids = {l.student_id: l.student for l in links}
    if request.method == "POST":
        s = kids.get(int(request.POST.get("student") or 0))
        a = request.POST.get("action")
        try:
            if s is None:
                raise services.SafeguardError("Choose your child.")
            if a == "person":
                services.request_pickup_person(user=request.user, school=request.school, student=s,
                                               full_name=request.POST.get("full_name", ""),
                                               relationship=request.POST.get("relationship", ""),
                                               phone=request.POST.get("phone", ""), photo=request.FILES.get("photo"),
                                               request=request)
                messages.success(request, "Sent to the school for approval.")
            elif a == "code":
                c = services.make_code(user=request.user, school=request.school, student=s,
                                       for_name=request.POST.get("for_name", ""), request=request)
                messages.success(request, f"Today's pickup code for {s.first_name}: {c.code} (for {c.for_name}). "
                                          "Give it only to that person. It works once, today only.")
            elif a == "consent":
                for kind, _ in Consent.KINDS:
                    current = services.consents_for(s).get(kind)
                    want = request.POST.get(kind) == "on"
                    if current is None or current.granted != want:
                        services.set_consent(user=request.user, school=request.school, student=s, kind=kind,
                                             granted=want, request=request)
                messages.success(request, f"Choices saved for {s.first_name}.")
        except services.SafeguardError as exc:
            messages.error(request, str(exc))
        return redirect("safeguard:parent")
    children = [{"s": s, "link": next(l for l in links if l.student_id == s.pk),
                 "people": PickupPerson.objects.filter(student=s).exclude(status=PickupPerson.REVOKED),
                 "consents": services.consents_for(s), "pickups": PickupLog.objects.filter(student=s)[:5]}
                for s in kids.values()]
    return render(request, "safeguard/parent.html", {"children": children, "kinds": Consent.KINDS})


@require_perm("familylink.manage")
def approvals(request):
    if request.method == "POST":
        p = get_object_or_404(PickupPerson, pk=request.POST.get("person"), school=request.school)
        try:
            services.decide_person(membership=request.membership, person=p, approve=request.POST.get("action") == "approve",
                                   note=request.POST.get("note", ""), request=request)
            messages.success(request, "Saved.")
        except services.SafeguardError as exc:
            messages.error(request, str(exc))
        return redirect("safeguard:approvals")
    pending = PickupPerson.objects.filter(school=request.school, status=PickupPerson.PENDING).select_related("student",
                                                                                                           "requested_by")
    granted = [sid for sid, g in services.latest_choices(request.school, "photos").items() if g]
    no_photo_consent = Student.objects.filter(school=request.school, status=Student.ACTIVE).exclude(pk__in=granted)
    return render(request, "safeguard/approvals.html", {"pending": pending, "no_photo": no_photo_consent[:200],
                                                        "no_photo_count": no_photo_consent.count()})


@school_required
def gate(request):
    m = request.membership
    if not services.is_gate_staff(m):
        raise PermissionDenied
    student, code, view = None, None, None
    if request.method == "POST":
        a = request.POST.get("action")
        try:
            if a == "code":
                code = services.check_code(membership=m, code=request.POST.get("code", ""))
                student = code.student
            else:
                student = get_object_or_404(Student, pk=request.POST.get("student"), school=request.school)
                kw = {}
                if a == "code_release":
                    kw["code"] = services.check_code(membership=m, code=request.POST.get("code", ""))
                elif a == "list":
                    kw["person"] = get_object_or_404(PickupPerson, pk=request.POST.get("person"), student=student)
                elif a == "guardian":
                    from apps.familylink.models import GuardianRelationship
                    kw["guardian_link"] = get_object_or_404(GuardianRelationship, pk=request.POST.get("link"),
                                                            student=student)
                services.release(membership=m, student=student, collected_by="", note=request.POST.get("note", ""),
                                 method="code" if a == "code_release" else a, request=request, **kw)
                messages.success(request, f"{student.full_name} released. Their guardians have been notified.")
                return redirect("safeguard:gate")
        except services.SafeguardError as exc:
            messages.error(request, str(exc))
    q = request.GET.get("q", "").strip()
    results = []
    if q:
        results = Student.objects.filter(school=request.school, status=Student.ACTIVE).filter(
            Q(first_name__icontains=q) | Q(last_name__icontains=q) | Q(admission_number__iexact=q))[:20]
    if request.GET.get("s"):
        student = get_object_or_404(Student, pk=request.GET["s"], school=request.school)
    if student:
        view = services.gate_view(student)
    return render(request, "safeguard/gate.html", {"q": q, "results": results, "student": student, "code": code,
                                                   "view": view,
                                                   "today": PickupLog.objects.filter(
                                                       school=request.school,
                                                       created_at__date=timezone.localdate())[:30]})


@login_required
def my_data(request):
    if request.method == "POST":
        if request.POST.get("action") == "download":
            from django.core.cache import cache
            key = f"export:{request.user.pk}"
            if cache.get(key):
                messages.error(request, "You downloaded your data a moment ago. Try again in a minute.")
                return redirect("safeguard:my_data")
            cache.set(key, 1, 60)
            resp = HttpResponse(services.export_my_data(request.user), content_type="application/json; charset=utf-8")
            resp["Content-Disposition"] = 'attachment; filename="my-toklak-data.json"'
            from apps.core import audit
            audit.record("dsr.self_export", request=request, school=getattr(request, "school", None),
                         summary=f"{request.user.email} downloaded their data")
            return resp
        if getattr(request, "school", None) is None:
            messages.error(request, "Join a school first.")
            return redirect("safeguard:my_data")
        try:
            services.file_request(user=request.user, school=request.school, kind=request.POST.get("kind", ""),
                                  details=request.POST.get("details", ""), request=request)
            messages.success(request, "Request sent to the school's administrators.")
        except services.SafeguardError as exc:
            messages.error(request, str(exc))
        return redirect("safeguard:my_data")
    return render(request, "safeguard/my_data.html", {
        "kinds": DataRequest.KINDS,
        "mine": DataRequest.objects.filter(user=request.user).select_related("school")[:20]})


@require_perm("users.manage")
def requests_view(request):
    if request.method == "POST":
        r = get_object_or_404(DataRequest, pk=request.POST.get("req"), school=request.school)
        try:
            services.answer_request(membership=request.membership, req=r, done=request.POST.get("action") == "done",
                                    response=request.POST.get("response", ""), request=request)
            messages.success(request, "Answered.")
        except services.SafeguardError as exc:
            messages.error(request, str(exc))
        return redirect("safeguard:requests")
    return render(request, "safeguard/requests.html", {
        "items": DataRequest.objects.filter(school=request.school).select_related("user", "handled_by")[:100]})


def privacy(request):
    return render(request, "safeguard/privacy.html")
