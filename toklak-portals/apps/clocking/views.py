"""Gate clocking pages: the gate kiosk, staff clock in/out, the Today board, history,
monthly summaries, corrections, settings and student ID cards."""
import csv
import datetime
from urllib.parse import parse_qs, urlencode, urlsplit

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from apps.accounts.decorators import require_perm, school_required

from . import services as S
from . import tokens
from .models import WEEKDAYS, ClockCorrection, Gate, StaffClock, StaffDuty, StudentGateLog

PENDING_KEY = "clocking_pending"


def _module():
    from apps.navigation.registry import MODULES_BY_SLUG
    return MODULES_BY_SLUG["clocking"]


def _date(text, default=None):
    try:
        return datetime.date.fromisoformat(str(text or ""))
    except ValueError:
        return default


def _month(text):
    try:
        return datetime.date.fromisoformat(f"{text}-01") if len(str(text or "")) == 7 else None
    except ValueError:
        return None


def _csv(name, header, rows, request, what):
    from apps.core import audit
    audit.record("clocking.exported", request=request, summary=f"Downloaded {what} (CSV)")
    resp = HttpResponse(content_type="text/csv; charset=utf-8")
    resp["Content-Disposition"] = f'attachment; filename="{name}.csv"'
    resp.write("﻿")
    w = csv.writer(resp)
    w.writerow(header)
    for r in rows:
        w.writerow(r)
    return resp


def _person(u):
    return u.full_name or u.email


# ================================================================ staff: clock in / out

def _need_staff(request):
    if not S.is_staff(request.membership):
        raise PermissionDenied


def _gate_param(raw):
    """Accept a raw TOKLAK-GATE payload, a typed code, or the full URL the gate QR holds."""
    raw = str(raw or "").strip()
    if raw.lower().startswith(("http://", "https://")):
        vals = parse_qs(urlsplit(raw).query).get("g")
        return vals[0] if vals else ""
    return raw


@school_required
def me(request):
    _need_staff(request)
    m = request.membership
    now = timezone.localtime()
    if request.GET.get("g"):  # opened from the gate QR with the phone's own camera
        return _preview(request, request.GET["g"])
    today = StaffClock.objects.filter(school=m.school, user=m.user, date=now.date()).select_related(
        "in_gate", "out_gate").first()
    start = now.date() - datetime.timedelta(days=13)
    days = S.staff_days(m.school, [m], start, now.date(), now=now).get(m.user_id, [])
    month = S.month_summary(m.school, now.date(), user_ids=[m.user_id], now=now).get(m.user_id)
    try:
        nxt, _ = S.next_action(m, now)
        blocked = ""
    except S.ClockError as exc:
        nxt, blocked = "", str(exc)
    return render(request, "clocking/me.html", {
        "mod": _module(), "today": today, "next": nxt, "blocked": blocked, "now": now,
        "days": [d for d in reversed(days) if d["status"] not in ("future",)],
        "month": month, "expected": any(x.pk == m.pk for x in S.expected_staff(m.school)),
        "corrections": ClockCorrection.objects.filter(school=m.school, user=m.user)[:10],
        "manager": S.can_manage(m), "gate_officer": S.can_gate(m)})


def _preview(request, code):
    m = request.membership
    try:
        p = S.preview(m, _gate_param(code))
    except S.ClockError as exc:
        messages.error(request, str(exc))
        return redirect("clocking:me")
    request.session[PENDING_KEY] = {"gate": p["gate"].pk, "method": p["method"], "action": p["action"],
                                    "at": p["at"].isoformat()}
    return render(request, "clocking/confirm.html", {"mod": _module(), "p": p})


@school_required
@require_POST
def me_scan(request):
    """Step 1: check the code and show the confirm screen. Step 2 (`confirm`): save."""
    _need_staff(request)
    m = request.membership
    if not request.POST.get("confirm"):
        return _preview(request, request.POST.get("code", ""))
    pending = request.session.pop(PENDING_KEY, None)
    if not pending:
        messages.error(request, "Scan the gate code again.")
        return redirect("clocking:me")
    at = datetime.datetime.fromisoformat(pending["at"])
    if (timezone.now() - at).total_seconds() > S.CONFIRM_SECONDS:
        messages.error(request, "That took too long, so nothing was saved. Scan the gate code again.")
        return redirect("clocking:me")
    action = request.POST.get("action", "")
    if action not in (pending["action"], "out_only") or (action == "out_only" and pending["action"] != "in"):
        messages.error(request, "Scan the gate code again.")
        return redirect("clocking:me")
    gate = Gate.objects.filter(pk=pending["gate"], school=m.school).first()
    if gate is None:
        messages.error(request, "Unknown gate. Scan again.")
        return redirect("clocking:me")
    try:
        S.record(m, gate=gate, method=pending["method"], action=action, at=at,
                 device=request.headers.get("User-Agent", ""), request=request)
    except S.ClockError as exc:
        messages.error(request, str(exc))
    else:
        when = S.clock(at)
        messages.success(request, f"Clocked in at {when}. Have a good day!" if action == "in" else
                         f"Clocked out at {when}. Goodbye!" + (" Ask for a correction for this morning's clock-in."
                                                               if action == "out_only" else ""))
    return redirect("clocking:me")


@school_required
def correction_new(request):
    _need_staff(request)
    m = request.membership
    initial = {"date": request.GET.get("date", ""), "kind": request.GET.get("kind", "out")}
    if request.method == "POST":
        day = _date(request.POST.get("date"))
        try:
            t = datetime.time.fromisoformat(request.POST.get("time", ""))
        except ValueError:
            t = None
        try:
            if day is None or t is None:
                raise S.ClockError("Choose the day and the time.")
            S.request_correction(m, day=day, kind=request.POST.get("kind", ""), time=t,
                                 reason=request.POST.get("reason", ""), request=request)
        except S.ClockError as exc:
            messages.error(request, str(exc))
            initial = {k: request.POST.get(k, "") for k in ("date", "kind", "time", "reason")}
        else:
            messages.success(request, "Sent. You'll get a message when it is approved or declined.")
            return redirect("clocking:me")
    return render(request, "clocking/correction_new.html", {"mod": _module(), "initial": initial,
                                                            "kinds": ClockCorrection.KINDS,
                                                            "today": timezone.localdate()})


# ================================================================ managers: corrections

@require_perm("clocking.manage")
def corrections(request):
    m = request.membership
    if request.method == "POST":
        c = get_object_or_404(ClockCorrection, pk=request.POST.get("pk") or 0, school=m.school)
        try:
            S.decide_correction(m, c, approve=request.POST.get("decision") == "approve",
                                note=request.POST.get("note", ""), request=request)
        except S.ClockError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, "Correction approved and recorded." if request.POST.get("decision") == "approve"
                             else "Correction declined.")
        return redirect("clocking:corrections")
    qs = ClockCorrection.objects.filter(school=m.school).select_related("user", "decided_by")
    return render(request, "clocking/corrections.html", {
        "mod": _module(), "pending": qs.filter(status=ClockCorrection.PENDING).order_by("date"),
        "decided": qs.exclude(status=ClockCorrection.PENDING)[:40]})


# ================================================================ gate kiosk

def _need_gate(request):
    if not S.can_gate(request.membership):
        raise PermissionDenied


@school_required
def kiosk(request):
    _need_gate(request)
    gates = S.gates(request.school)
    if len(gates) == 1:
        return redirect("clocking:kiosk_gate", gate_id=gates[0].pk)
    return render(request, "clocking/kiosk_choose.html", {"mod": _module(), "gates": gates})


def _gate(request, gate_id):
    _need_gate(request)
    return get_object_or_404(Gate, pk=gate_id, school=request.school, is_active=True)


@school_required
@never_cache
def kiosk_gate(request, gate_id):
    gate = _gate(request, gate_id)
    S.settings_for(request.school)  # clocking is now "in use"
    return render(request, "clocking/kiosk.html", {
        "gate": gate, "admin_login": request.membership.has_perm("users.manage"),
        "mode": "students" if request.GET.get("mode") == "students" else "staff",
        "now": timezone.localtime()})


def _code_payload(request, gate):
    w = tokens.window()
    url = request.build_absolute_uri(reverse("clocking:me")) + "?" + urlencode({"g": tokens.qr_payload(gate, w)})
    return url, tokens.short_code(gate, w)


@school_required
@never_cache
def kiosk_code(request, gate_id):
    """The current QR code + typed code (JSON). Polled by the kiosk every 30 seconds."""
    gate = _gate(request, gate_id)
    url, code = _code_payload(request, gate)
    # Keep the gate tablet signed in while the kiosk is open (the session's 12-hour timer restarts).
    last = request.session.get("kiosk_keepalive", 0)
    now = timezone.now().timestamp()
    if now - last > 600:
        request.session["kiosk_keepalive"] = now
    S.maybe_alert_after_cutoff(request.school)
    return JsonResponse({"svg": tokens.qr_svg(url), "code": f"{code[:3]} {code[3:]}",
                         "seconds_left": tokens.seconds_left(), "period": tokens.WINDOW,
                         "server_ms": int(timezone.now().timestamp() * 1000)})


def _student_json(request, student, action, glog, msg):
    from apps.core.templatetags.photos import student_avatar
    cls = S.class_of([student]).get(student.pk)
    cfg = S.settings_for(request.school)
    flag = ""
    if action == "arrive":
        from apps.attendance.models import AttendanceRecord
        rec = AttendanceRecord.objects.filter(student=student, date=glog.date).first()
        if rec is not None and rec.status == AttendanceRecord.ABSENT:
            flag = "Marked absent in today's register: the class teacher has been told."
    return {"ok": True, "action": action, "name": student.full_name, "first_name": student.first_name,
            "class": cls.name if cls else "", "admission_number": student.admission_number,
            "photo": str(student_avatar(student, 96)), "message": msg,
            "time": S.clock(glog.left_at if action == "leave" else glog.arrived_at) if glog else "",
            "late": action == "arrive" and S.student_is_late(cfg, glog), "flag": flag}


@school_required
@require_POST
def kiosk_card(request, gate_id):
    """A student's ID card was scanned (JSON for the kiosk)."""
    gate = _gate(request, gate_id)
    m = request.membership
    try:
        student = S.find_by_card(m, request.POST.get("code", ""))
        action, glog, msg = S.record_student(m, student, gate=gate, method="card", request=request)
    except S.ClockError as exc:
        return JsonResponse({"ok": False, "message": str(exc)})
    return JsonResponse(_student_json(request, student, action, glog, msg))


@school_required
@require_POST
def kiosk_admission(request, gate_id):
    """Typed admission number: show the student first (photo, class), then record on Confirm."""
    gate = _gate(request, gate_id)
    m = request.membership
    back = reverse("clocking:kiosk_gate", args=[gate.pk]) + "?mode=students"
    try:
        if request.POST.get("confirm"):
            from apps.students.models import Student
            student = get_object_or_404(Student, pk=request.POST.get("student") or 0, school=m.school,
                                        admission_number=request.POST.get("admission", ""))
            action, glog, msg = S.record_student(m, student, gate=gate, method="admission", request=request)
            (messages.info if action == "repeat" else messages.success)(request, msg)
            return redirect(back)
        student = S.find_by_admission(m, request.POST.get("admission", ""))
    except S.ClockError as exc:
        messages.error(request, str(exc))
        return redirect(back)
    action, glog, msg = S.student_next(student)
    return render(request, "clocking/kiosk_confirm.html", {
        "gate": gate, "s": student, "action": action, "glog": glog, "msg": msg, "back": back,
        "cls": S.class_of([student]).get(student.pk), "now": timezone.localtime()})


# ================================================================ Today board

@require_perm("clocking.view")
def today(request):
    S.maybe_alert_after_cutoff(request.school)
    b = S.today_board(request.school)
    return render(request, "clocking/today.html", {"mod": _module(), "b": b, "m": request.membership,
                                                   "manager": S.can_manage(request.membership),
                                                   "gate_officer": S.can_gate(request.membership)})


# ================================================================ history

def _classes(school):
    from apps.academics.models import SchoolClass
    return SchoolClass.objects.filter(school=school, is_active=True).order_by("level_order", "name")


def _class_students(school, class_id):
    from apps.academics.access import current_year
    from apps.academics.models import Enrollment
    year = current_year(school)
    if year is None:
        return []
    return list(Enrollment.objects.filter(school=school, academic_year=year, status=Enrollment.ACTIVE,
                                          school_class_id=class_id).values_list("student_id", flat=True))


@require_perm("clocking.view")
def history(request):
    school = request.school
    kind = "students" if request.GET.get("kind") == "students" else "staff"
    today_ = timezone.localdate()
    start = _date(request.GET.get("from"), today_ - datetime.timedelta(days=13))
    end = _date(request.GET.get("to"), today_)
    if end < start:
        start, end = end, start
    staff_members = S.expected_staff(school)
    person = request.GET.get("person", "")
    cls = request.GET.get("class", "")
    cfg = S.settings_for(school)
    if kind == "staff":
        qs = StaffClock.objects.filter(school=school, date__gte=start, date__lte=end).select_related(
            "user", "in_gate", "out_gate").order_by("-date", "in_at")
        if person.isdigit():
            qs = qs.filter(user_id=int(person))
        types = S.employment_types(school)
        closed = S.closed_days(school, start, end)
        rows = []
        for c in qs:
            s, e = S.times_for(cfg, types.get(c.user_id, ""))
            rows.append({"c": c, "d": S.classify(cfg, c.date, c, start=s, end=e, closed=closed.get(c.date, ""))})
        if request.GET.get("export") == "csv":
            return _csv(f"staff-clocking-{start}-{end}", ["Date", "Staff", "Clock in", "Clock out", "Hours",
                                                          "Late", "Left early", "In method", "Gate", "Notes"],
                        [[r["c"].date.isoformat(), _person(r["c"].user), S.clock(r["c"].in_at), S.clock(r["c"].out_at),
                          r["d"]["hours"] or "", "yes" if r["d"]["late"] else "", "yes" if r["d"]["left_early"] else "",
                          r["c"].get_in_method_display(), r["c"].in_gate.name if r["c"].in_gate else "",
                          r["d"]["label"]] for r in rows], request, f"staff clocking {start} to {end}")
    else:
        qs = StudentGateLog.objects.filter(school=school, date__gte=start, date__lte=end).select_related(
            "student", "in_gate", "out_gate").order_by("-date", "arrived_at")
        if cls.isdigit():
            qs = qs.filter(student_id__in=_class_students(school, int(cls)))
        logs = list(qs[:5000])
        classes = S.class_of([g.student for g in logs])
        rows = [{"g": g, "cls": classes.get(g.student_id), "late": S.student_is_late(cfg, g)} for g in logs]
        if request.GET.get("export") == "csv":
            return _csv(f"student-gate-{start}-{end}", ["Date", "Student", "Admission number", "Class", "Arrived",
                                                        "Left", "Late", "How"],
                        [[r["g"].date.isoformat(), r["g"].student.full_name, r["g"].student.admission_number,
                          r["cls"].name if r["cls"] else "", S.clock(r["g"].arrived_at), S.clock(r["g"].left_at),
                          "yes" if r["late"] else "", r["g"].get_in_method_display()] for r in rows],
                        request, f"student gate log {start} to {end}")
    page = Paginator(rows, 60).get_page(request.GET.get("page"))
    query = request.GET.copy()
    query.pop("page", None)
    return render(request, "clocking/history.html", {
        "mod": _module(), "kind": kind, "page": page, "from": start, "to": end, "person": person, "cls": cls,
        "staff_members": staff_members, "classes": _classes(school), "query": query.urlencode(), "cfg": cfg})


@require_perm("clocking.view")
def summary(request):
    school = request.school
    now = timezone.localtime()
    month = _month(request.GET.get("month")) or now.date().replace(day=1)
    members = S.expected_staff(school)
    data = S.month_summary(school, month)
    rows = [{"m": m, "s": data.get(m.user_id)} for m in members if data.get(m.user_id)]
    if request.GET.get("export") == "csv":
        return _csv(f"staff-attendance-{month:%Y-%m}", ["Staff", "Role", "Working days", "Days present", "Late",
                                                       "Left early", "No clock-out", "Absent", "On leave",
                                                       "Duty elsewhere", "Average arrival", "Hours worked"],
                    [[_person(r["m"].user), r["m"].role.name, r["s"]["working_days"], r["s"]["present"],
                      r["s"]["late"], r["s"]["left_early"], r["s"]["no_out"], r["s"]["absent"], r["s"]["leave"],
                      r["s"]["duty"], r["s"]["avg_arrival_label"], r["s"]["hours"]] for r in rows],
                    request, f"staff attendance summary {month:%B %Y}")
    prev = (month - datetime.timedelta(days=1)).replace(day=1)
    nxt = (month + datetime.timedelta(days=32)).replace(day=1)
    return render(request, "clocking/summary.html", {
        "mod": _module(), "rows": rows, "month": month, "prev": prev,
        "next": nxt if nxt <= now.date() else None, "cfg": S.settings_for(school)})


@school_required
def staff_person(request, user_id):
    m = request.membership
    if not (S.can_view(m) or m.user_id == user_id or m.has_perm("payroll.manage")):
        raise PermissionDenied
    from apps.accounts.models import Membership
    target = get_object_or_404(Membership.objects.select_related("user", "role"), school=request.school,
                               user_id=user_id, status=Membership.ACTIVE)
    now = timezone.localtime()
    month = _month(request.GET.get("month")) or now.date().replace(day=1)
    start, end = S.month_bounds(month)
    end = min(end, now.date())
    days = S.staff_days(request.school, [target], start, end, now=now).get(user_id, []) if end >= start else []
    prev = (month - datetime.timedelta(days=1)).replace(day=1)
    nxt = (month + datetime.timedelta(days=32)).replace(day=1)
    return render(request, "clocking/staff_person.html", {
        "mod": _module(), "t": target, "days": [d for d in days if d["status"] not in ("future", "untracked")],
        "s": S.summarise(days), "month": month, "prev": prev, "next": nxt if nxt <= now.date() else None,
        "viewer_can_view": S.can_view(m),
        "duties": StaffDuty.objects.filter(school=request.school, user_id=user_id, date__gte=start, date__lte=end)})


@school_required
def student_person(request, pk):
    """A student's gate arrivals and departures for a month: school staff with
    clocking.view, or the child's own guardians (allowed to see attendance)."""
    from apps.familylink.access import can_view as link_can_view
    from apps.familylink.access import link_for
    from apps.students.models import Student
    m = request.membership
    s = get_object_or_404(Student, pk=pk, school=request.school)
    if not S.can_view(m):
        if not link_can_view(link_for(request.user, request.school, s.pk), "attendance"):
            raise Http404
    now = timezone.localtime()
    month = _month(request.GET.get("month")) or now.date().replace(day=1)
    start, end = S.month_bounds(month)
    cfg = S.settings_for(request.school)
    logs = list(StudentGateLog.objects.filter(student=s, date__gte=start, date__lte=end).select_related(
        "in_gate", "out_gate").order_by("-date"))
    for g in logs:
        g.late = S.student_is_late(cfg, g)
    arrivals = [S._minutes(timezone.localtime(g.arrived_at).time()) for g in logs]
    avg = S.tclock(S._from_minutes(sum(arrivals) / len(arrivals))) if arrivals else "—"
    prev = (month - datetime.timedelta(days=1)).replace(day=1)
    nxt = (month + datetime.timedelta(days=32)).replace(day=1)
    return render(request, "clocking/student_person.html", {
        "mod": _module(), "s": s, "logs": logs, "month": month, "prev": prev,
        "next": nxt if nxt <= now.date() else None, "avg": avg, "lates": sum(1 for g in logs if g.late),
        "cls": S.class_of([s]).get(s.pk), "staff_view": S.can_view(m), "cfg": cfg})


# ================================================================ settings

@require_perm("clocking.manage")
def settings_view(request):
    from apps.accounts.models import Role
    from apps.staff.models import StaffProfile
    school = request.school
    cfg = S.settings_for(school)
    S.gates(school)
    if request.method == "POST":
        action = request.POST.get("action", "")
        try:
            if action == "rules":
                _save_rules(request, cfg)
                messages.success(request, "Clocking rules saved.")
            elif action == "gate_add":
                name = request.POST.get("name", "").strip()[:60]
                if not name:
                    raise S.ClockError("Give the gate a name, e.g. Back gate.")
                if Gate.objects.filter(school=school, name__iexact=name).exists():
                    raise S.ClockError("There is already a gate with that name.")
                g = Gate.objects.create(school=school, name=name)
                _audit(request, "clocking.gate_added", g, f"Gate added: {name}")
                messages.success(request, f"{name} added. Open the gate kiosk on that gate's tablet and choose it.")
            elif action == "gate_toggle":
                g = get_object_or_404(Gate, pk=request.POST.get("gate") or 0, school=school)
                if g.is_active and Gate.objects.filter(school=school, is_active=True).count() == 1:
                    raise S.ClockError("Keep at least one gate switched on.")
                g.is_active = not g.is_active
                g.save(update_fields=["is_active", "updated_at"])
                _audit(request, "clocking.gate_changed", g, f"Gate {g.name} {'switched on' if g.is_active else 'switched off'}")
                messages.success(request, f"{g.name} {'switched on' if g.is_active else 'switched off'}.")
            elif action == "duty_add":
                from apps.accounts.models import User
                u = get_object_or_404(User, pk=request.POST.get("user") or 0)
                day = _date(request.POST.get("date"))
                if day is None:
                    raise S.ClockError("Choose the day.")
                S.mark_duty(request.membership, user=u, day=day, reason=request.POST.get("reason", ""),
                            request=request)
                messages.success(request, f"{_person(u)} marked on duty elsewhere on {day:%a %d %b}.")
            elif action == "duty_remove":
                d = get_object_or_404(StaffDuty, pk=request.POST.get("duty") or 0, school=school)
                S.remove_duty(request.membership, d, request=request)
                messages.success(request, "Removed.")
        except S.ClockError as exc:
            messages.error(request, str(exc))
        return redirect("clocking:settings")
    roles = Role.objects.filter(school=school).exclude(key__in=S.NON_STAFF).order_by("name")
    cat = cfg.category_times or {}
    types = [{"key": k, "label": label, "start": (cat.get(k) or ["", ""])[0], "end": (cat.get(k) or ["", ""])[1]}
             for k, label in StaffProfile.TYPES]
    today_ = timezone.localdate()
    return render(request, "clocking/settings.html", {
        "mod": _module(), "cfg": cfg, "gates": Gate.objects.filter(school=school),
        "weekdays": list(enumerate(WEEKDAYS)), "days": cfg.days(), "roles": roles, "types": types,
        "staff_members": S.expected_staff(school, cfg),
        "duties": StaffDuty.objects.filter(school=school, date__gte=today_ - datetime.timedelta(days=7))
        .select_related("user").order_by("date")})


def _audit(request, action, target, summary):
    from apps.core import audit
    audit.record(action, request=request, target=target, summary=summary)


def _time(request, name):
    try:
        return datetime.time.fromisoformat(request.POST.get(name, ""))
    except ValueError as exc:
        raise S.ClockError("Enter times like 07:30.") from exc


def _save_rules(request, cfg):
    from apps.staff.models import StaffProfile
    start, end = _time(request, "resumption_time"), _time(request, "closing_time")
    if end <= start:
        raise S.ClockError("Closing time must be after resumption time.")
    try:
        grace = int(request.POST.get("grace_minutes") or 0)
    except ValueError as exc:
        raise S.ClockError("Grace minutes must be a number.") from exc
    if not 0 <= grace <= 120:
        raise S.ClockError("Grace minutes must be between 0 and 120.")
    days = "".join(sorted({d for d in request.POST.getlist("working_days") if d in "0123456" and len(d) == 1}))
    if not days:
        raise S.ClockError("Tick at least one working day.")
    tracking = _date(request.POST.get("tracking_from"))
    if tracking is None:
        raise S.ClockError("Choose the date to count absences from.")
    cat = {}
    for k, label in StaffProfile.TYPES:
        a, b = request.POST.get(f"start_{k}", "").strip(), request.POST.get(f"end_{k}", "").strip()
        if a or b:
            try:
                ta, tb = datetime.time.fromisoformat(a), datetime.time.fromisoformat(b)
            except ValueError as exc:
                raise S.ClockError(f"{label}: enter both times, like 08:00 and 13:00, or leave both empty.") from exc
            if tb <= ta:
                raise S.ClockError(f"{label}: the end time must be after the start time.")
            cat[k] = [ta.strftime("%H:%M"), tb.strftime("%H:%M")]
    from apps.accounts.models import Role
    valid_roles = set(Role.objects.filter(school=cfg.school).values_list("key", flat=True))
    cfg.resumption_time, cfg.closing_time, cfg.grace_minutes, cfg.working_days = start, end, grace, days
    cfg.student_start_time = _time(request, "student_start_time")
    cfg.register_cutoff = _time(request, "register_cutoff")
    cfg.category_times = cat
    cfg.exempt_roles = sorted(r for r in request.POST.getlist("exempt_roles") if r in valid_roles)
    cfg.tracking_from = tracking
    cfg.save()
    _audit(request, "clocking.settings_saved", cfg,
           f"Clocking rules: staff {start:%H:%M}–{end:%H:%M}, grace {grace} min, {cfg.days_label()}; students late "
           f"after {cfg.student_start_time:%H:%M}; register check {cfg.register_cutoff:%H:%M}")


# ================================================================ student ID cards

@require_perm("clocking.manage")
def cards(request):
    from apps.students.models import Student
    school = request.school
    cls_id = request.GET.get("class", "")
    students = []
    cls = None
    if cls_id.isdigit():
        from apps.academics.models import SchoolClass
        cls = get_object_or_404(SchoolClass, pk=int(cls_id), school=school)
        students = list(Student.objects.filter(pk__in=_class_students(school, cls.pk), status=Student.ACTIVE)
                        .order_by("last_name", "first_name"))
    elif request.GET.get("q"):
        q = request.GET["q"].strip()[:60]
        from django.db.models import Q
        students = list(Student.objects.filter(school=school, status=Student.ACTIVE).filter(
            Q(first_name__icontains=q) | Q(last_name__icontains=q) | Q(admission_number__icontains=q))[:30])
    cards_ = S.cards_for(students) if students else {}
    if students and request.GET.get("print"):
        from apps.core import audit
        audit.record("clocking.cards_printed", request=request,
                     summary=f"Printed {len(students)} gate ID card(s){f' for {cls.name}' if cls else ''}")
    classes_of = S.class_of(students)
    items = [{"s": s, "card": cards_[s.pk], "svg": S.card_svg(cards_[s.pk]), "cls": classes_of.get(s.pk)}
             for s in students]
    return render(request, "clocking/cards.html", {
        "mod": _module(), "classes": _classes(school), "cls": cls, "items": items, "q": request.GET.get("q", ""),
        "print": bool(request.GET.get("print"))})


@require_perm("clocking.manage")
@require_POST
def card_replace(request, pk):
    from apps.students.models import Student
    s = get_object_or_404(Student, pk=pk, school=request.school)
    try:
        S.replace_card(request.membership, s, request=request)
    except S.ClockError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, f"New card made for {s.full_name}. The old card no longer works: print this one.")
    return redirect(reverse("clocking:cards") + "?" + urlencode({"q": s.admission_number}))
