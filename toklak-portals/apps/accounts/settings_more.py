"""Settings: academic settings, data export (whole-school ZIP of CSVs) and backup status."""
import csv
import datetime
import io
import os
import zipfile

import requests

from apps.core.files import supabase_headers
from django.contrib import messages
from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone

from apps.core import audit

from .decorators import require_perm


@require_perm("school.settings")
def academic_settings(request):
    from apps.academics.access import current_term, current_year
    from apps.attendance.services import settings_for as att_settings
    school = request.school
    if request.method == "POST":
        try:
            days = int(request.POST.get("attendance_edit_days", school.attendance_edit_days))
        except ValueError:
            days = school.attendance_edit_days
        school.attendance_edit_days = max(0, min(days, 60))
        school.admission_number_prefix = request.POST.get("admission_number_prefix", "").strip()[:20]
        school.save(update_fields=["attendance_edit_days", "admission_number_prefix"])
        audit.record("settings.academic", request=request, school=school, summary="Academic settings changed")
        messages.success(request, "Academic settings saved.")
        return redirect("accounts:academic_settings")
    from apps.results.models import GradingScheme
    return render(request, "accounts/academic_settings.html", {
        "year": current_year(school), "term": current_term(school), "att": att_settings(school),
        "schemes": GradingScheme.objects.filter(school=school)[:5]})


def backup_status():
    """Latest encrypted database backup in Supabase Storage (from .github/workflows/backup.yml). Cached 1 hour."""
    hit = cache.get("backup-status")
    if hit is not None:
        return hit
    base, key = os.environ.get("SUPABASE_URL", "").rstrip("/"), os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "")
    out = {"configured": bool(base and key), "latest": None, "count": 0, "error": ""}
    if out["configured"]:
        try:
            r = requests.post(f"{base}/storage/v1/object/list/{os.environ.get('BACKUP_BUCKET', 'toklak-backups')}",
                              headers=supabase_headers(key),
                              json={"prefix": "daily/", "limit": 100, "sortBy": {"column": "name", "order": "desc"}},
                              timeout=10)
            items = r.json() if r.status_code < 300 else []
            names = sorted([i.get("name", "") for i in items if str(i.get("name", "")).startswith("toklak-")],
                           reverse=True)
            out["count"] = len(names)
            if names:
                out["latest"] = datetime.date.fromisoformat(names[0][7:17])
            elif r.status_code >= 300:
                out["error"] = f"Storage answered HTTP {r.status_code}"
        except (requests.RequestException, ValueError) as exc:
            out["error"] = f"Couldn't reach storage ({exc.__class__.__name__})"
    cache.set("backup-status", out, 3600)
    return out


@require_perm("school.settings")
def data_management(request):
    from . import erasure
    ran = erasure.run_if_due(request.school)
    if ran == "closed":
        from django.contrib.auth import logout
        logout(request)
        return redirect("/")
    if ran == "cleared":
        messages.success(request, "Start over is done: the school's data was cleared. Your school, staff, settings "
                                  "and plan are kept.")
    st = backup_status()
    age = (timezone.localdate() - st["latest"]).days if st["latest"] else None
    return render(request, "accounts/data_management.html", {
        "backup": st, "age": age, "can_export": request.membership.is_head,
        "has_2fa": request.user.has_2fa, "erasure": erasure.pending_for(request.school),
        "exported": erasure.exported_recently(request.school, request.user),
        "can_cancel": request.membership.is_head or request.membership.has_perm("school.settings")})


@require_perm("school.settings")
def erasure_request(request):
    from . import erasure
    if request.method == "POST":
        try:
            e = erasure.request(membership=request.membership, kind=request.POST.get("kind", ""),
                                typed_name=request.POST.get("typed_name", ""), request=request)
        except erasure.ErasureError as exc:
            messages.error(request, str(exc))
        else:
            messages.warning(request, f"Scheduled for {timezone.localtime(e.run_after):%d %b %Y at %H:%M}. Until then "
                                      "any admin can cancel it on this page.")
    return redirect("accounts:data_management")


@require_perm("school.settings")
def erasure_cancel(request):
    from . import erasure
    if request.method == "POST":
        e = erasure.pending_for(request.school)
        if e:
            try:
                erasure.cancel(erasure=e, user=request.user, membership=request.membership, request=request)
                messages.success(request, "Cancelled. Nothing was deleted.")
            except erasure.ErasureError as exc:
                messages.error(request, str(exc))
    return redirect("accounts:data_management")


def _write(zf, name, header, rows):
    buf = io.StringIO()
    buf.write("\ufeff")
    w = csv.writer(buf)
    w.writerow(header)
    n = 0
    for r in rows:
        w.writerow(["" if v is None else v for v in r])
        n += 1
    zf.writestr(name, buf.getvalue())
    return n


@require_perm("school.settings")
def export_data(request):
    """Whole-school export for the Head Admin (needs two-step sign-in). Audited."""
    m = request.membership
    if request.method != "POST" or not m.is_head:
        raise PermissionDenied
    if not request.user.has_2fa:
        messages.error(request, "Turn on two-step sign-in first: this file contains everyone's personal data.")
        return redirect("accounts:data_management")
    from apps.academics.models import Enrollment, SchoolClass, Subject
    from apps.accounts.models import Membership
    from apps.attendance.models import AttendanceRecord
    from apps.familylink.models import Guardian, GuardianRelationship
    from apps.finance.models import Expense, Invoice, Payment
    from apps.results.models import Score
    from apps.students.models import Student
    s = request.school
    mem = io.BytesIO()
    counts = {}
    with zipfile.ZipFile(mem, "w", zipfile.ZIP_DEFLATED) as zf:
        counts["students"] = _write(zf, "students.csv", ["Admission no.", "First name", "Middle name", "Last name",
                                                          "Gender", "Date of birth", "Status", "Current class"],
                                    Student.objects.filter(school=s).values_list(
                                        "admission_number", "first_name", "middle_name", "last_name", "gender",
                                        "date_of_birth", "status", "current_class").iterator())
        counts["guardians"] = _write(zf, "guardians.csv", ["Name", "Phone", "Email", "Occupation", "Verified"],
                                     Guardian.objects.filter(school=s).values_list(
                                         "full_name", "phone", "email", "occupation", "verified_at").iterator())
        counts["guardian_links"] = _write(zf, "guardian_links.csv", ["Guardian", "Student admission no.", "Relationship",
                                                                      "Status"],
                                          GuardianRelationship.objects.filter(school=s).values_list(
                                              "guardian__full_name", "student__admission_number", "relationship",
                                              "status").iterator())
        counts["staff"] = _write(zf, "members.csv", ["Name", "Email", "Role", "Status", "Joined"],
                                 Membership.objects.filter(school=s).values_list(
                                     "user__full_name", "user__email", "role__name", "status", "created_at").iterator())
        counts["classes"] = _write(zf, "classes.csv", ["Class", "Level order", "Active"],
                                   SchoolClass.objects.filter(school=s).values_list("name", "level_order",
                                                                                    "is_active").iterator())
        counts["subjects"] = _write(zf, "subjects.csv", ["Subject", "Code"],
                                    Subject.objects.filter(school=s).values_list("name", "code").iterator())
        counts["enrollments"] = _write(zf, "enrollments.csv", ["Student admission no.", "Class", "Academic year", "Status"],
                                       Enrollment.objects.filter(school=s).values_list(
                                           "student__admission_number", "school_class__name", "academic_year__name",
                                           "status").iterator())
        counts["attendance"] = _write(zf, "attendance.csv", ["Date", "Student admission no.", "Class", "Status", "Note"],
                                      AttendanceRecord.objects.filter(school=s).order_by("date").values_list(
                                          "date", "student__admission_number", "school_class__name", "status",
                                          "note").iterator())
        counts["scores"] = _write(zf, "scores.csv", ["Term", "Class", "Subject", "Student admission no.", "Component",
                                                     "Score", "Sheet status"],
                                  Score.objects.filter(sheet__school=s).values_list(
                                      "sheet__term__name", "sheet__school_class__name", "sheet__subject__name",
                                      "student__admission_number", "component__name", "value",
                                      "sheet__status").iterator())
        counts["invoices"] = _write(zf, "invoices.csv", ["Invoice", "Student admission no.", "Term", "Total (kobo)",
                                                         "Paid (kobo)", "Status"],
                                    Invoice.objects.filter(school=s).values_list(
                                        "number", "student__admission_number", "term__name", "total_kobo", "paid_kobo",
                                        "status").iterator())
        counts["payments"] = _write(zf, "payments.csv", ["Receipt", "Invoice", "Amount (kobo)", "Method", "Reference",
                                                         "Status", "Date"],
                                    Payment.objects.filter(school=s).values_list(
                                        "receipt_number", "invoice__number", "amount_kobo", "method", "reference",
                                        "status", "created_at").iterator())
        counts["expenses"] = _write(zf, "expenses.csv", ["Date", "Category", "Description", "Amount (kobo)",
                                                         "Reference", "Reversed"],
                                    Expense.objects.filter(school=s).values_list(
                                        "spent_on", "category", "description", "amount_kobo", "reference",
                                        "reversed_at").iterator())
        zf.writestr("README.txt", f"TOKLAK PORTALS data export for {s.name}, {timezone.now():%Y-%m-%d %H:%M}.\n"
                                  "Money is in kobo (divide by 100 for naira). This file contains personal data: keep it "
                                  "safe and delete it when you no longer need it.\n")
    audit.record("settings.data_exported", request=request, school=s,
                 summary="Whole-school data export downloaded: " + ", ".join(f"{k} {v}" for k, v in counts.items()))
    resp = HttpResponse(mem.getvalue(), content_type="application/zip")
    resp["Content-Disposition"] = f'attachment; filename="{s.slug}-export-{timezone.localdate():%Y%m%d}.zip"'
    return resp
