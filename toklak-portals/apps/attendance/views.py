import datetime

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from apps.academics.access import current_term, current_year, visible_classes
from apps.academics.models import SchoolClass, Term
from apps.accounts.decorators import require_perm
from apps.familylink.access import guardian_record, own_student_record

from . import services
from .models import AttendanceRecord


def _parse_date(value):
    try:
        return datetime.date.fromisoformat(value) if value else timezone.localdate()
    except ValueError as exc:
        raise Http404 from exc


@require_perm("attendance.view")
def home(request):
    m = request.membership
    if not (m.has_perm("attendance.take") or m.has_perm("attendance.manage")):
        # Parents and students view attendance through their own portals.
        if own_student_record(request.user, request.school):
            return redirect("attendance:mine")
        if guardian_record(request.user, request.school) or m.has_perm("familylink.view"):
            return redirect("familylink:portal")
        raise PermissionDenied
    day = _parse_date(request.GET.get("date"))
    year = current_year(request.school)
    classes = [c for c in visible_classes(m).filter(is_active=True).select_related("class_teacher")
               if services.can_take_register(m, c)]
    taken = dict(AttendanceRecord.objects.filter(school=request.school, date=day, school_class__in=classes)
                 .values_list("school_class_id").annotate(n=Count("id")).values_list("school_class_id", "n"))
    rows = []
    for c in classes:
        size = len(services.roster(c, year)) if year else 0
        rows.append({"cls": c, "size": size, "marked": taken.get(c.pk, 0)})
    day_summary = None
    if m.has_perm("attendance.manage"):
        day_summary = services.summary(AttendanceRecord.objects.filter(school=request.school, date=day))
    return render(request, "attendance/home.html", {
        "day": day, "rows": rows, "year": year, "term": current_term(request.school), "day_summary": day_summary,
        "today": timezone.localdate(),
    })


@require_perm("attendance.view")
def register(request, pk):
    m = request.membership
    cls = get_object_or_404(SchoolClass, pk=pk, school=request.school)
    if not services.can_take_register(m, cls):
        raise PermissionDenied
    day = _parse_date(request.GET.get("date") or request.POST.get("date"))
    try:
        year = services.check_date(request.school, day)
    except services.AttendanceError as exc:
        messages.error(request, str(exc))
        return redirect("attendance:home")
    students = services.roster(cls, year)
    if request.method == "POST":
        from apps.core.offline import is_offline_send, reply
        marks = {}
        for s in students:
            status = request.POST.get(f"s{s.pk}")
            if status:
                marks[s.pk] = (status, request.POST.get(f"n{s.pk}", ""))
        if len(marks) < len(students):
            messages.error(request, "Mark every student before saving.")
            if is_offline_send(request):
                return reply(False, f"{cls.name} {day:%a %d %b}: mark every student before saving.")
        else:
            try:
                saved, changed = services.save_register(membership=m, school_class=cls, day=day, marks=marks,
                                                        request=request)
            except services.AttendanceError as exc:
                messages.error(request, str(exc))
                if is_offline_send(request):
                    return reply(False, str(exc))
            else:
                messages.success(request, f"Register saved for {cls.name}, {day:%a %d %b}"
                                          + (f" ({changed} change{'s' if changed != 1 else ''})." if changed else "."))
                url = f"{request.path}?date={day.isoformat()}"
                if is_offline_send(request):
                    return reply(True, "Saved", url)
                return redirect(url)
    existing = {r.student_id: r for r in AttendanceRecord.objects.filter(student__in=students, date=day)}
    rows = [{"s": s, "rec": existing.get(s.pk),
             "status": request.POST.get(f"s{s.pk}") or (existing[s.pk].status if s.pk in existing else ""),
             "note": request.POST.get(f"n{s.pk}") or (existing[s.pk].note if s.pk in existing else "")}
            for s in students]
    return render(request, "attendance/register.html", {
        "cls": cls, "day": day, "rows": rows, "statuses": AttendanceRecord.STATUS_CHOICES,
        "already": bool(existing), "prev": day - datetime.timedelta(days=1),
        "locked": not services.within_edit_window(m, day),
        "next": day + datetime.timedelta(days=1) if day < timezone.localdate() else None,
    })


@require_perm("attendance.view")
def class_report(request, pk):
    m = request.membership
    cls = get_object_or_404(SchoolClass, pk=pk, school=request.school)
    if not services.can_take_register(m, cls):
        raise PermissionDenied
    year = current_year(request.school)
    terms = Term.objects.filter(school=request.school, academic_year=year) if year else Term.objects.none()
    term = terms.filter(pk=request.GET.get("term") or 0).first() or current_term(request.school)
    students = services.roster(cls, year) if year else []
    qs = AttendanceRecord.objects.filter(student__in=students)
    if term:
        qs = qs.filter(term=term)
    per = {row["student_id"]: row for row in qs.values("student_id").annotate(
        present=Count("id", filter=Q(status__in=[AttendanceRecord.PRESENT, AttendanceRecord.LEFT_EARLY])),
        late=Count("id", filter=Q(status=AttendanceRecord.LATE)),
        absent=Count("id", filter=Q(status=AttendanceRecord.ABSENT)),
        excused=Count("id", filter=Q(status=AttendanceRecord.EXCUSED)),
        total=Count("id"))}
    rows = []
    for s in students:
        r = per.get(s.pk, {"present": 0, "late": 0, "absent": 0, "excused": 0, "total": 0})
        rate = round(100 * (r["present"] + r["late"]) / r["total"]) if r["total"] else None
        rows.append({"s": s, **r, "rate": rate})
    return render(request, "attendance/class_report.html", {"cls": cls, "term": term, "terms": terms, "rows": rows})


@require_perm("attendance.view")
def mine(request):
    student = own_student_record(request.user, request.school)
    if student is None:
        raise PermissionDenied
    term = current_term(request.school)
    return render(request, "attendance/mine.html", {
        "s": student, "term": term,
        "summary": services.student_summary(student, term) if term else services.student_summary(student),
        "recent": student.attendance.all()[:20],
    })




@require_perm("attendance.manage")
def analytics(request):
    from apps.reports import charts
    days = int(request.GET.get("days") or 30) if str(request.GET.get("days", "30")).isdigit() else 30
    data = services.analytics(request.school, visible_classes(request.membership), days)
    chart = charts.line([d.strftime("%d %b") for d, _ in data["daily"]], [("Attendance %", [v for _, v in data["daily"]])],
                        kind="pct", title=f"Daily attendance, last {days} days", domain=(0, 100)) if data["daily"] else ""
    wchart = charts.bar([k for k, _ in data["weekday"]], [v for _, v in data["weekday"]], kind="pct",
                        title="By weekday (this term)") if data["weekday"] else ""
    return render(request, "attendance/analytics.html", {"d": data, "chart": chart, "wchart": wchart, "days": days})


@require_perm("attendance.manage")
def attendance_settings(request):
    from .models import AttendanceSettings
    st = services.settings_for(request.school)
    if request.method == "POST":
        method = request.POST.get("method")
        st.method = method if method in dict(AttendanceSettings.METHODS) else st.method
        st.reason_required = request.POST.get("reason_required") == "1"
        st.save()
        from apps.core import audit
        audit.record("attendance.settings", request=request, school=request.school,
                     summary=f"Attendance method: {st.get_method_display()}; reason required: {st.reason_required}")
        messages.success(request, "Attendance settings saved.")
        return redirect("attendance:settings")
    return render(request, "attendance/settings.html", {"st": st, "methods": AttendanceSettings.METHODS})
