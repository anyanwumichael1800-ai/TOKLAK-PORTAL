from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from apps.academics import services as academic_services
from apps.academics.access import (active_enrollment, current_term, current_year, sees_all_students,
                                   visible_students)
from apps.academics.models import SchoolClass
from apps.attendance.services import student_summary
from apps.accounts import services as account_services
from apps.accounts.decorators import require_perm, school_required
from apps.accounts.models import Role
from apps.core import audit
from apps.core.models import AuditLog
from apps.familylink import services as family_services
from apps.familylink.access import own_student_record
from apps.familylink.forms import LinkGuardianForm
from apps.familylink.models import Family

from . import services
from apps.core import photos
from apps.core.files import FileRejected

from .forms import (AcceptForm, ApplicationForm, PortalInviteForm, RegisterStudentForm, RejectForm, StatusForm,
                    StudentForm)
from .models import Application, Student


def _student(request, pk):
    return get_object_or_404(Student.objects.select_related("family"), pk=pk, school=request.school)


def _send_invite(request, inv, what):
    from apps.accounts.invites import deliver_invitation
    deliver_invitation(request, inv, f"use the {what}")


# ------------------------------------------------------------------ directory

@require_perm("students.view")
def student_list(request):
    # Teachers see only students in their classes (current year); admins see all.
    qs = visible_students(request.membership)
    q = request.GET.get("q", "").strip()
    status = request.GET.get("status", Student.ACTIVE)
    if status:
        qs = qs.filter(status=status)
    if q:
        qs = qs.filter(Q(first_name__icontains=q) | Q(last_name__icontains=q) | Q(middle_name__icontains=q)
                       | Q(admission_number__icontains=q) | Q(current_class__icontains=q))
    page = Paginator(qs, 30).get_page(request.GET.get("page"))
    return render(request, "students/list.html", {
        "page": page, "q": q, "status": status, "statuses": Student.STATUS_CHOICES,
        "can_manage": request.membership.has_perm("students.manage"),
        "scoped": not sees_all_students(request.membership),
    })


@require_perm("students.manage")
def student_create(request):
    family = None
    fam_id = request.GET.get("family") or request.POST.get("family")
    if fam_id:
        family = get_object_or_404(Family, pk=fam_id, school=request.school)
    form = RegisterStudentForm(request.POST or None, request.FILES or None, school=request.school)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        try:
            with transaction.atomic():
                student = services.register_student(school=request.school, data=d, request=request, family=family,
                                                    admission_number=d.get("admission_number"))
                if d.get("picture"):
                    photos.set_photo(student, d["picture"], purpose="student_photo", school=request.school,
                                     by=request.user, request=request)
                if d.get("school_class"):
                    year = current_year(request.school)
                    if year is None:
                        raise services.StudentError("Set the current academic year (Academics → Setup) before "
                                                    "choosing a class, or leave Class empty for now.")
                    academic_services.enroll(student=student, school_class=d["school_class"], year=year,
                                             request=request, reason="Initial enrolment")
                if d.get("guardian_name"):
                    guardian, created = services.add_first_guardian(
                        student=student, name=d["guardian_name"], phone=d.get("guardian_phone", ""),
                        phone_2=d.get("guardian_phone_2", ""), email=d.get("guardian_email", ""),
                        relationship=d.get("guardian_relationship") or "guardian", request=request)
                    if not created:
                        messages.info(request, f"{guardian.full_name} was already on record, so {student.first_name} "
                                               f"was linked to them and added to {guardian.family or 'their family'}.")
        except (services.StudentError, family_services.FamilyError, academic_services.AcademicsError,
                FileRejected) as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, f"{student.full_name} registered as {student.admission_number}.")
            return redirect("students:detail", pk=student.pk)
    return render(request, "students/create.html", {"form": form, "family": family})


@require_perm("students.view")
def student_detail(request, pk):
    """Student 360."""
    student = get_object_or_404(visible_students(request.membership).select_related("family"), pk=pk)
    m = request.membership
    can_manage = m.has_perm("students.manage")
    can_family = m.has_perm("familylink.manage")
    ctx = {"s": student, "can_manage": can_manage, "can_family": can_family}
    # Guardian contact details and family are staff-admin information.
    if can_manage or can_family:
        ctx["links"] = (student.guardian_links.select_related("guardian")
                        .order_by("status", "-is_primary"))
        ctx["siblings"] = (Student.objects.filter(school=request.school, family_id=student.family_id)
                           .exclude(pk=student.pk) if student.family_id else [])
        ctx["timeline"] = AuditLog.objects.filter(school=request.school, target_type="Student",
                                                  target_id=str(student.pk))[:20]
    if can_manage:
        ctx["status_form"] = StatusForm(initial={"status": student.status})
        ctx["invite_form"] = PortalInviteForm()
        ctx["pending_invite"] = student.invitations.filter(accepted_at__isnull=True, revoked_at__isnull=True).first()
    if can_family:
        ctx["link_form"] = LinkGuardianForm(school=request.school)
    # Class & attendance
    year, term = current_year(request.school), current_term(request.school)
    ctx["year"], ctx["term"] = year, term
    ctx["enrollment"] = active_enrollment(student, year) if year else None
    ctx["enrollment_history"] = student.enrollments.select_related("school_class", "academic_year")[:10]
    if m.has_perm("academics.manage") and year and student.status == Student.ACTIVE:
        ctx["class_choices"] = SchoolClass.objects.filter(school=request.school, is_active=True)
    if m.has_perm("attendance.view"):
        ctx["attendance"] = student_summary(student, term) if term else student_summary(student)
        ctx["recent_marks"] = student.attendance.select_related("school_class")[:10]
    return render(request, "students/detail.html", ctx)


@require_perm("academics.manage")
@require_POST
def student_change_class(request, pk):
    student = _student(request, pk)
    year = current_year(request.school)
    cls = SchoolClass.objects.filter(school=request.school, pk=request.POST.get("school_class") or 0).first()
    if year is None or cls is None:
        messages.error(request, "Choose a class (and make sure a current academic year is set).")
        return redirect("students:detail", pk=pk)
    try:
        academic_services.enroll(student=student, school_class=cls, year=year, request=request,
                                 reason=request.POST.get("reason", "")[:120] or "Class change")
        messages.success(request, f"{student.full_name} is now in {cls.name}.")
    except academic_services.AcademicsError as exc:
        messages.error(request, str(exc))
    return redirect("students:detail", pk=pk)


@require_perm("students.manage")
def student_edit(request, pk):
    student = _student(request, pk)
    form = StudentForm(request.POST or None, request.FILES or None, instance=student)
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                services.update_student(student=student, data=form.cleaned_data,
                                        changed=[c for c in form.changed_data if c != "picture"], request=request)
                if form.cleaned_data.get("picture"):
                    photos.set_photo(student, form.cleaned_data["picture"], purpose="student_photo",
                                     school=request.school, by=request.user, request=request)
        except FileRejected as exc:
            form.add_error("picture", str(exc))
        else:
            messages.success(request, "Student record saved.")
            return redirect("students:detail", pk=student.pk)
    return render(request, "students/edit.html", {"form": form, "s": student})


@require_perm("students.manage")
@require_POST
def student_photo(request, pk):
    student = _student(request, pk)
    try:
        if request.POST.get("remove"):
            photos.remove_photo(student, purpose="student_photo", school=request.school, request=request)
            messages.success(request, "Photo removed.")
        else:
            photos.set_photo(student, request.FILES.get("photo"), purpose="student_photo", school=request.school,
                             by=request.user, request=request)
            messages.success(request, f"Photo updated for {student.first_name}.")
    except FileRejected as exc:
        messages.error(request, str(exc))
    return redirect("students:detail", pk=pk)


@require_perm("students.manage")
@require_POST
def student_status(request, pk):
    student = _student(request, pk)
    form = StatusForm(request.POST)
    if form.is_valid():
        services.set_status(student=student, status=form.cleaned_data["status"], request=request)
        messages.success(request, f"{student.full_name} is now {student.get_status_display().lower()}.")
    return redirect("students:detail", pk=pk)


@require_perm("familylink.manage")
@require_POST
def student_link_guardian(request, pk):
    student = _student(request, pk)
    form = LinkGuardianForm(request.POST, school=request.school)
    if not form.is_valid():
        for errs in form.errors.values():
            messages.error(request, " ".join(errs))
        return redirect("students:detail", pk=pk)
    d = form.cleaned_data
    try:
        with transaction.atomic():
            guardian = d["existing"]
            if guardian is None:
                guardian, created = family_services.find_or_create_guardian(
                    school=request.school, full_name=d["full_name"], phone=d["phone"], email=d["email"],
                    request=request)
                if not created:
                    messages.info(request, f"Matched existing guardian {guardian.full_name} by phone/email.")
            family_services.link_guardian(student=student, guardian=guardian, relationship=d["relationship"],
                                          is_primary=d["is_primary"], request=request)
    except family_services.FamilyError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, f"{guardian.full_name} linked to {student.full_name}.")
    return redirect("students:detail", pk=pk)


@require_perm("students.manage")
@require_POST
def student_invite(request, pk):
    student = _student(request, pk)
    form = PortalInviteForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Enter a valid email address.")
        return redirect("students:detail", pk=pk)
    try:
        inv = account_services.create_invitation(
            actor_membership=request.membership, email=form.cleaned_data["email"],
            role=Role.objects.get(school=request.school, key="student"), student=student,
            required_perm="students.manage", request=request)
    except account_services.MembershipError as exc:
        messages.error(request, str(exc))
    else:
        _send_invite(request, inv, "student portal")
    return redirect("students:detail", pk=pk)


# ------------------------------------------------------------------ student portal

@school_required
def my_record(request):
    student = own_student_record(request.user, request.school)
    if student is None:
        raise PermissionDenied
    return render(request, "students/my_record.html", {"s": student})


# ------------------------------------------------------------------ admissions

@require_perm("students.manage")
def admissions(request):
    status = request.GET.get("status", "open")
    qs = Application.objects.for_school(request.school)
    if status == "open":
        qs = qs.filter(status__in=[Application.SUBMITTED, Application.REVIEW])
    elif status:
        qs = qs.filter(status=status)
    page = Paginator(qs, 30).get_page(request.GET.get("page"))
    return render(request, "students/admissions.html", {"page": page, "status": status,
                                                         "statuses": Application.STATUS_CHOICES})


@require_perm("students.manage")
def application_create(request):
    form = ApplicationForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        app = form.save(commit=False)
        app.school = request.school
        app.save()
        audit.record("admission.submitted", request=request, target=app,
                     summary=f"Application for {app.first_name} {app.last_name} ({app.class_applied_for})")
        messages.success(request, "Application recorded.")
        return redirect("students:application", pk=app.pk)
    return render(request, "students/application_form.html", {"form": form})


@require_perm("students.manage")
def application_detail(request, pk):
    app = get_object_or_404(Application, pk=pk, school=request.school)
    match = family_services.find_matching_guardian(school=request.school, phone=app.guardian_phone,
                                                   email=app.guardian_email) if app.is_open else None
    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action == "review":
                services.mark_under_review(application=app, request=request)
                messages.success(request, "Marked as under review.")
            elif action == "accept":
                form = AcceptForm(request.POST)
                form.is_valid()
                student, guardian, created = services.accept_application(
                    application=app, request=request, admission_number=form.cleaned_data.get("admission_number", ""))
                messages.success(request, f"{student.full_name} admitted as {student.admission_number}.")
                return redirect("students:detail", pk=student.pk)
            elif action == "reject":
                form = RejectForm(request.POST)
                if not form.is_valid():
                    messages.error(request, "Give a reason for rejecting.")
                else:
                    services.reject_application(application=app, note=form.cleaned_data["note"], request=request)
                    messages.success(request, "Application rejected.")
        except services.StudentError as exc:
            messages.error(request, str(exc))
        return redirect("students:application", pk=pk)
    return render(request, "students/application_detail.html", {
        "app": app, "match": match, "accept_form": AcceptForm(), "reject_form": RejectForm(),
    })



@require_perm("students.manage")
def remove_test_students(request):
    """Head Admin: remove test students who have no real records yet."""
    from django.core.exceptions import PermissionDenied

    from . import cleanup
    if not request.membership.is_head:
        raise PermissionDenied
    when = request.GET.get("since") or request.POST.get("since") or "7days"
    if request.method == "POST":
        try:
            removed, kept = cleanup.remove(membership=request.membership, student_ids=request.POST.getlist("ids"),
                                           typed_count=request.POST.get("confirm", ""), request=request)
        except cleanup.CleanupError as exc:
            messages.error(request, str(exc))
        else:
            if removed:
                messages.success(request, f"Removed {len(removed)} test student(s).")
            for k in kept[:10]:
                messages.warning(request, f"Kept {k}.")
        return redirect(f"{reverse('students:remove_test')}?since={when}")
    rows = cleanup.candidates(request.school, cleanup.since_for(when))
    return render(request, "students/remove_test.html", {
        "rows": rows, "since": when, "removable": sum(1 for r in rows if not r["history"])})


@require_perm("students.manage")
def remove_duplicates(request):
    """Head Admin: students registered twice. Keep the first record, remove the copies."""
    from django.core.exceptions import PermissionDenied

    from . import cleanup
    if not request.membership.is_head:
        raise PermissionDenied
    if request.method == "POST":
        try:
            removed, kept = cleanup.remove_duplicates(membership=request.membership,
                                                      student_ids=request.POST.getlist("ids"),
                                                      typed_count=request.POST.get("confirm", ""), request=request)
        except cleanup.CleanupError as exc:
            messages.error(request, str(exc))
        else:
            if removed:
                messages.success(request, f"Removed {len(removed)} duplicate(s). The first record of each student "
                                          "was kept, with anything missing copied over.")
            for k in kept[:10]:
                messages.warning(request, f"Kept {k}.")
        return redirect("students:remove_duplicates")
    groups = cleanup.duplicate_groups(request.school)
    return render(request, "students/remove_duplicates.html", {
        "groups": groups, "removable": sum(1 for g in groups for c in g["copies"] if not c["history"])})
