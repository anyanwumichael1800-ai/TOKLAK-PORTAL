"""Gate clocking rules.

Staff
-----
* The gate kiosk (a school tablet signed in by a member with `clocking.gate`)
  shows a QR code and a 6-character code that change every 30 seconds
  (apps/clocking/tokens.py). Staff scan it, or type the code, on their own phone.
* First scan of the day = clock in; the next = clock out. A confirm screen says
  which. A second scan within 2 minutes of clocking in is refused (double scan).
* Only staff (any role except parent/student, or anyone with an active staff
  record) can clock. Wrong codes are limited per person.
* Late = clocked in after resumption time + grace minutes. Left early = clocked
  out before closing time. Per employment type times can override the school's.
* Absent = a working day (school's working weekdays, inside a term when terms
  are set up, not a holiday on the school calendar) with no clock-in, no approved
  leave and no "duty elsewhere" mark. Today only counts as absent after closing
  time. Absences are counted from "Count absences from" and from when the person
  joined, and never for roles the school exempts.
* Forgot to clock out (or in)? Staff request a correction with a reason; a
  member with `clocking.manage` approves or declines it. Everything is audited.

Students
--------
* Each student has a personal QR on their ID card (revocable: "Replace card"
  makes the old one stop working). The gate scans it: first scan of the day =
  arrived, later scan = left. Typed admission number works too, with a confirm.
* Guardians allowed to get notices (verified, active link, not custody-
  restricted, allowed to see attendance) are told at once, category "gate".
* A student who came through the gate but is marked ABSENT in today's class
  register, or isn't marked present by the register check time, is flagged on
  the Today board and the class teacher is told. The register is only read.
"""
import datetime
import logging

from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone

from apps.core import audit
from apps.notifications.services import guardian_users, members_with_perm, notify

from . import tokens
from .models import METHODS, ClockCorrection, ClockingSettings, Gate, StaffClock, StaffDuty, StudentCard, \
    StudentGateLog

log = logging.getLogger(__name__)

NON_STAFF = ("parent", "student")
STAFF_FAIL_LIMIT, STAFF_TOTAL_LIMIT, WINDOW_SECONDS = 5, 30, 600
GATE_FAIL_LIMIT, GATE_TOTAL_LIMIT = 20, 900
DOUBLE_SCAN_SECONDS = 120
CONFIRM_SECONDS = 120
CARD_PREFIX = "TOKLAK-CARD:"


class ClockError(Exception):
    pass


# ================================================================ small helpers

def clock(dt):
    """7:05am / 3:42pm in the school's local time."""
    if dt is None:
        return ""
    t = timezone.localtime(dt) if isinstance(dt, datetime.datetime) else dt
    return f"{t.hour % 12 or 12}:{t.minute:02d}{'am' if t.hour < 12 else 'pm'}"


def tclock(t):
    return clock(t) if t is not None else ""


def _minutes(t):
    return t.hour * 60 + t.minute + t.second / 60


def _from_minutes(mins):
    mins = int(round(mins))
    return datetime.time(min(23, mins // 60), mins % 60)


def _now(now=None):
    return timezone.localtime(now or timezone.now())


def settings_for(school):
    obj, _ = ClockingSettings.objects.get_or_create(school=school)
    return obj


def gates(school, create=True):
    """Active gates. A school always has at least a "Main gate"."""
    qs = list(Gate.objects.filter(school=school, is_active=True))
    if not qs and create and not Gate.objects.filter(school=school).exists():
        try:
            with transaction.atomic():
                qs = [Gate.objects.create(school=school, name="Main gate")]
        except IntegrityError:
            qs = list(Gate.objects.filter(school=school, is_active=True))
    return qs


def can_view(m):
    return m is not None and m.has_perm("clocking.view")


def can_gate(m):
    return m is not None and m.has_perm("clocking.gate")


def can_manage(m):
    return m is not None and m.has_perm("clocking.manage")


def is_staff(m):
    """Anyone with a staff role (not parent/student) or an active staff record here."""
    if m is None:
        return False
    if m.role.key not in NON_STAFF:
        return True
    from apps.staff.models import StaffProfile
    return StaffProfile.objects.filter(school=m.school_id, user=m.user_id, is_active=True).exists()


def _throttle(key, fail_limit, total_limit, fail_msg, total_msg):
    if cache.get(f"{key}:fail", 0) >= fail_limit:
        raise ClockError(fail_msg)
    total = cache.get(f"{key}:all", 0)
    if total >= total_limit:
        raise ClockError(total_msg)
    cache.set(f"{key}:all", total + 1, WINDOW_SECONDS)


def _failed(key):
    cache.set(f"{key}:fail", cache.get(f"{key}:fail", 0) + 1, WINDOW_SECONDS)


# ================================================================ calendar

def times_for(cfg, employment_type=""):
    """(start, end) times for a staff member's employment type."""
    custom = (cfg.category_times or {}).get(employment_type or "")
    if custom and len(custom) == 2:
        try:
            return datetime.time.fromisoformat(custom[0]), datetime.time.fromisoformat(custom[1])
        except (TypeError, ValueError):
            pass
    return cfg.resumption_time, cfg.closing_time


def closed_days(school, start, end):
    """{date: reason} for days the school is closed between start and end:
    holidays on the school calendar, and days between terms (only when terms are
    set up for that academic year)."""
    from apps.academics.models import AcademicYear, Term
    from apps.events.models import Event
    out = {}
    from django.db.models import Q
    for e in Event.objects.filter(Q(ends_on__gte=start) | Q(ends_on__isnull=True, starts_on__gte=start),
                                  school=school, category="holiday", cancelled_at__isnull=True, starts_on__lte=end):
        d = max(e.starts_on, start)
        while d <= min(e.last_day, end):
            out[d] = e.title
            d += datetime.timedelta(days=1)
    years = list(AcademicYear.objects.filter(school=school, start_date__lte=end, end_date__gte=start))
    terms = list(Term.objects.filter(school=school, academic_year__in=years))
    if terms:
        with_terms = {t.academic_year_id for t in terms}
        d = start
        while d <= end:
            if d not in out:
                year = next((y for y in years if y.contains(d)), None)
                if year is not None and year.pk in with_terms and not any(
                        t.academic_year_id == year.pk and t.start_date <= d <= t.end_date for t in terms):
                    out[d] = "Term break"
            d += datetime.timedelta(days=1)
    return out


def leave_days(school, start, end, user_ids=None):
    """{(user_id, date): kind label} of APPROVED leave between start and end."""
    from apps.ops.models import LeaveRequest
    qs = LeaveRequest.objects.filter(school=school, status=LeaveRequest.APPROVED, start_date__lte=end,
                                     end_date__gte=start)
    if user_ids is not None:
        qs = qs.filter(user_id__in=user_ids)
    kinds = dict(LeaveRequest.KINDS)
    out = {}
    for lr in qs:
        d = max(lr.start_date, start)
        while d <= min(lr.end_date, end):
            out[(lr.user_id, d)] = f"{kinds.get(lr.kind, lr.kind)} leave"
            d += datetime.timedelta(days=1)
    return out


def duty_days(school, start, end, user_ids=None):
    qs = StaffDuty.objects.filter(school=school, date__gte=start, date__lte=end)
    if user_ids is not None:
        qs = qs.filter(user_id__in=user_ids)
    return {(d.user_id, d.date): d.reason for d in qs}


def expected_staff(school, cfg=None):
    """Active staff memberships who are expected to clock in, ordered by name."""
    from apps.accounts.models import Membership
    from apps.staff.models import StaffProfile
    cfg = cfg or settings_for(school)
    inactive = set(StaffProfile.objects.filter(school=school, is_active=False).values_list("user_id", flat=True))
    return [m for m in Membership.objects.filter(school=school, status=Membership.ACTIVE)
            .exclude(role__key__in=NON_STAFF).exclude(role__key__in=list(cfg.exempt_roles or []))
            .select_related("user", "role").order_by("user__full_name", "user__email")
            if m.user_id not in inactive]


def employment_types(school):
    from apps.staff.models import StaffProfile
    return dict(StaffProfile.objects.filter(school=school).values_list("user_id", "employment_type"))


# ================================================================ one staff day

def classify(cfg, day, clk, *, start, end, leave="", duty="", closed="", tracked_from=None, now=None):
    """Plain facts about one staff member's day.
    status: present | duty | leave | holiday | off | untracked | future | not_yet | absent"""
    now = _now(now)
    today = now.date()
    working = day.weekday() in cfg.days() and not closed
    out = {"date": day, "status": "", "late": False, "left_early": False, "no_out": False, "minutes_late": 0,
           "hours": None, "clk": clk, "label": "", "note": leave or duty or closed, "working": working,
           "start": start, "end": end}
    if clk is not None and (clk.in_at or clk.out_at):
        out["status"] = "present"
        if clk.in_at and working:
            t = timezone.localtime(clk.in_at).time()
            late_by = _minutes(t) - _minutes(start)
            if late_by > cfg.grace_minutes:
                out["late"], out["minutes_late"] = True, int(late_by)
        if clk.out_at and working and timezone.localtime(clk.out_at).time() < end:
            out["left_early"] = True
        if clk.in_at and clk.out_at and clk.out_at > clk.in_at:
            out["hours"] = round((clk.out_at - clk.in_at).total_seconds() / 3600, 2)
        if clk.in_at and not clk.out_at and (day < today or now.time() > end):
            out["no_out"] = True
        bits = []
        if clk.in_at is None:
            bits.append("No clock-in")
        if out["late"]:
            bits.append(f"Late ({out['minutes_late']} min)")
        if out["left_early"]:
            bits.append("Left early")
        if out["no_out"]:
            bits.append("No clock-out")
        out["label"] = ", ".join(bits) or ("On time" if working else "Worked (not a working day)")
        return out
    if duty:
        out.update(status="duty", label=f"Duty elsewhere: {duty}")
    elif leave:
        out.update(status="leave", label=leave)
    elif closed:
        out.update(status="holiday", label=closed)
    elif day.weekday() not in cfg.days():
        out.update(status="off", label="Not a working day")
    elif tracked_from is not None and day < tracked_from:
        out.update(status="untracked", label="Before clocking started")
    elif day > today:
        out.update(status="future", label="")
    elif day == today and now.time() <= end:
        late_now = _minutes(now.time()) - _minutes(start) > cfg.grace_minutes
        out.update(status="not_yet", label="Not in yet" + (" (late)" if late_now else ""), late=late_now)
    else:
        out.update(status="absent", label="Absent")
    return out


def _tracked_from(cfg, membership):
    joined = timezone.localtime(membership.created_at).date() if membership is not None else cfg.tracking_from
    return max(cfg.tracking_from, joined)


def staff_days(school, members, start, end, now=None, cfg=None):
    """{user_id: [classify() for each day start..end]} for these memberships."""
    cfg = cfg or settings_for(school)
    ids = [m.user_id for m in members]
    clocks = {(c.user_id, c.date): c for c in StaffClock.objects.filter(
        school=school, user_id__in=ids, date__gte=start, date__lte=end).select_related("in_gate", "out_gate")}
    leave = leave_days(school, start, end, ids)
    duty = duty_days(school, start, end, ids)
    closed = closed_days(school, start, end)
    types = employment_types(school)
    out = {}
    for m in members:
        s, e = times_for(cfg, types.get(m.user_id, ""))
        tf = _tracked_from(cfg, m)
        rows = []
        d = start
        while d <= end:
            rows.append(classify(cfg, d, clocks.get((m.user_id, d)), start=s, end=e, leave=leave.get((m.user_id, d), ""),
                                 duty=duty.get((m.user_id, d), ""), closed=closed.get(d, ""), tracked_from=tf, now=now))
            d += datetime.timedelta(days=1)
        out[m.user_id] = rows
    return out


def summarise(rows):
    """Totals for a list of classify() rows."""
    present = [r for r in rows if r["status"] == "present"]
    arrivals = [_minutes(timezone.localtime(r["clk"].in_at).time()) for r in present if r["clk"].in_at]
    hours = [r["hours"] for r in present if r["hours"] is not None]
    avg = _from_minutes(sum(arrivals) / len(arrivals)) if arrivals else None
    return {
        "working_days": sum(1 for r in rows if r["working"] and r["status"] not in ("untracked", "future")),
        "present": len(present), "late": sum(1 for r in present if r["late"]),
        "left_early": sum(1 for r in present if r["left_early"]),
        "no_out": sum(1 for r in present if r["no_out"]),
        "absent": sum(1 for r in rows if r["status"] == "absent"),
        "leave": sum(1 for r in rows if r["status"] == "leave"),
        "duty": sum(1 for r in rows if r["status"] == "duty"),
        "avg_arrival": avg, "avg_arrival_label": tclock(avg) if avg else "—",
        "hours": round(sum(hours), 1), "hours_days": len(hours),
        "avg_hours": round(sum(hours) / len(hours), 1) if hours else None,
    }


def month_bounds(month):
    first = month.replace(day=1)
    nxt = (first + datetime.timedelta(days=32)).replace(day=1)
    return first, nxt - datetime.timedelta(days=1)


def month_summary(school, month, user_ids=None, now=None):
    """{user_id: summarise()} for staff expected to clock in, for the month of `month`
    (only up to today). Used by the monthly summary and payroll screens."""
    cfg = settings_for(school)
    start, end = month_bounds(month)
    end = min(end, _now(now).date())
    if end < start:
        return {}
    members = expected_staff(school, cfg)
    if user_ids is not None:
        members = [m for m in members if m.user_id in set(user_ids)]
    days = staff_days(school, members, start, end, now=now, cfg=cfg)
    return {uid: summarise(rows) for uid, rows in days.items()}


def in_use(school):
    """True once anyone has clocked in or a student card has been scanned at this school."""
    return StaffClock.objects.filter(school=school).exists() or StudentGateLog.objects.filter(school=school).exists()


# ================================================================ staff clock in / out

def check_code(m, code, now=None):
    """Validate a scanned/typed gate code for this staff member. Returns (gate, method)."""
    if not is_staff(m):
        raise ClockError("Only school staff can clock in. Parents and students don't need to.")
    key = f"clockcode:{m.school_id}:{m.user_id}"
    _throttle(key, STAFF_FAIL_LIMIT, STAFF_TOTAL_LIMIT,
              "Too many wrong codes. Wait 10 minutes and try again, or ask the gate officer for help.",
              "Too many tries in a short time. Wait a few minutes.")
    if isinstance(now, datetime.datetime):
        now = now.timestamp()
    try:
        return tokens.verify(m.school, code, gates(m.school), now=now)
    except tokens.TokenError as exc:
        _failed(key)
        raise ClockError(str(exc)) from exc


def next_action(m, now=None):
    """('in' | 'out', today's StaffClock or None). Raises ClockError when nothing is allowed."""
    now = _now(now)
    clk = StaffClock.objects.filter(school=m.school, user=m.user, date=now.date()).first()
    if clk is None or (clk.in_at is None and clk.out_at is None):
        return "in", clk
    if clk.out_at is not None:
        if clk.in_at is None:
            raise ClockError(f"You clocked out at {clock(clk.out_at)} today. If something is wrong, ask for a "
                             "correction.")
        raise ClockError(f"You have already clocked in ({clock(clk.in_at)}) and out ({clock(clk.out_at)}) today. "
                         "If that's wrong, ask for a correction.")
    if (now - clk.in_at).total_seconds() < DOUBLE_SCAN_SECONDS:
        raise ClockError(f"You clocked in at {clock(clk.in_at)} just now. Scan again when you leave, to clock out.")
    return "out", clk


def preview(m, code, now=None):
    """What a scan would do. Returns a dict the confirm screen shows (nothing is saved)."""
    gate, method = check_code(m, code, now=now)
    action, clk = next_action(m, now=now)
    now = _now(now)
    cfg = settings_for(m.school)
    s, e = times_for(cfg, employment_types(m.school).get(m.user_id, ""))
    working = now.weekday() in cfg.days()
    late = action == "in" and working and _minutes(now.time()) - _minutes(s) > cfg.grace_minutes
    early = action == "out" and working and now.time() < e
    return {"gate": gate, "method": method, "action": action, "at": now, "clk": clk, "late": late,
            "left_early": early, "start": s, "end": e, "can_out_only": action == "in" and now.time() >= datetime.time(12)}


@transaction.atomic
def record(m, *, gate, method, action, at, device="", request=None):
    """Save a clock in/out. `action` is 'in', 'out' or 'out_only' (forgot to clock in;
    leaving now). Rules are checked again here."""
    if not is_staff(m):
        raise ClockError("Only school staff can clock in.")
    if gate.school_id != m.school_id or not gate.is_active:
        raise ClockError("Unknown gate.")
    at = _now(at)
    expected, _ = next_action(m, now=at)
    if action == "out_only":
        if expected != "in":
            raise ClockError("You are already clocked in today. Scan again to clock out.")
    elif action != expected:
        raise ClockError("Your clocking changed in the meantime. Please scan again.")
    clk, _ = StaffClock.objects.select_for_update().get_or_create(school=m.school, user=m.user, date=at.date())
    device = (device or "")[:200]
    if action == "in":
        clk.in_at, clk.in_gate, clk.in_method, clk.in_device = at, gate, method, device
        fields = ["in_at", "in_gate", "in_method", "in_device"]
    else:
        clk.out_at, clk.out_gate, clk.out_method, clk.out_device = at, gate, method, device
        fields = ["out_at", "out_gate", "out_method", "out_device"]
    clk.save(update_fields=fields + ["updated_at"])
    word = "in" if action == "in" else "out"
    audit.record(f"clocking.clock_{word}", request=request, actor=m.user, school=m.school, target=clk,
                 summary=f"{m.user.full_name or m.user.email} clocked {word} at {clock(at)} ({gate.name}, "
                         f"{dict(METHODS).get(method, method).lower()})"
                         + (" without a clock-in" if action == "out_only" else ""))
    return clk


# ================================================================ corrections

def _managers(school, exclude=None):
    return [u for u in members_with_perm(school, "clocking.manage") if exclude is None or u.pk != exclude]


@transaction.atomic
def request_correction(m, *, day, kind, time, reason, request=None):
    if not is_staff(m):
        raise ClockError("Only staff can ask for a clocking correction.")
    today = timezone.localdate()
    if day > today or (today - day).days > 31:
        raise ClockError("Choose a day in the last month (not in the future).")
    if kind not in dict(ClockCorrection.KINDS):
        raise ClockError("Say whether you forgot to clock in or out.")
    reason = (reason or "").strip()
    if len(reason) < 3:
        raise ClockError("Give a short reason, e.g. \"Phone battery died\".")
    if day == today and time > _now().time():
        raise ClockError("That time hasn't happened yet.")
    clk = StaffClock.objects.filter(school=m.school, user=m.user, date=day).first()
    if kind == "out":
        if clk is None or clk.in_at is None:
            raise ClockError("You didn't clock in that day, so there's nothing to clock out. Ask for a clock-in "
                             "correction first, or ask the school office.")
        if clk.out_at is not None:
            raise ClockError(f"You clocked out at {clock(clk.out_at)} that day.")
        if time <= timezone.localtime(clk.in_at).time():
            raise ClockError(f"You clocked in at {clock(clk.in_at)}; the clock-out time must be later.")
    else:
        if clk is not None and clk.in_at is not None:
            raise ClockError(f"You clocked in at {clock(clk.in_at)} that day.")
        if clk is not None and clk.out_at is not None and time >= timezone.localtime(clk.out_at).time():
            raise ClockError(f"You clocked out at {clock(clk.out_at)}; the clock-in time must be earlier.")
    if ClockCorrection.objects.filter(school=m.school, user=m.user, date=day, kind=kind,
                                      status=ClockCorrection.PENDING).exists():
        raise ClockError("You already asked for this correction. Wait for it to be decided.")
    c = ClockCorrection.objects.create(school=m.school, user=m.user, date=day, kind=kind, time=time,
                                       reason=reason[:300])
    who = m.user.full_name or m.user.email
    audit.record("clocking.correction_requested", request=request, actor=m.user, school=m.school, target=c,
                 summary=f"{who} asked to record clock-{kind} at {tclock(time)} on {day:%a %d %b}: {reason[:80]}")
    notify(_managers(m.school, exclude=m.user_id), school=m.school, category="account",
           title=f"Clocking correction to check: {who}",
           body=f"Clock-{kind} at {tclock(time)} on {day:%a %d %b}. Reason: {reason[:120]}",
           url=reverse("clocking:corrections"), dedupe_key=f"clockfix:{c.pk}")
    return c


@transaction.atomic
def decide_correction(m, correction, *, approve, note="", request=None):
    if not can_manage(m):
        raise ClockError("Only people who manage clocking can decide corrections.")
    c = ClockCorrection.objects.select_for_update().select_related("user").get(pk=correction.pk)
    if c.school_id != m.school_id:
        raise ClockError("Unknown correction.")
    if c.status != ClockCorrection.PENDING:
        raise ClockError("This correction has already been decided.")
    if c.user_id == m.user_id and _managers(m.school, exclude=m.user_id):
        raise ClockError("Someone else must decide your own correction.")
    note = (note or "").strip()[:300]
    if approve:
        clk, _ = StaffClock.objects.select_for_update().get_or_create(school=c.school, user=c.user, date=c.date)
        at = timezone.make_aware(datetime.datetime.combine(c.date, c.time))
        if c.kind == "out":
            if clk.in_at is None or at <= clk.in_at:
                raise ClockError("The clock-out time must be after the clock-in time.")
            clk.out_at, clk.out_method, clk.out_gate = at, "correction", None
        else:
            if clk.out_at is not None and at >= clk.out_at:
                raise ClockError("The clock-in time must be before the clock-out time.")
            clk.in_at, clk.in_method, clk.in_gate = at, "correction", None
        clk.save()
    c.status = ClockCorrection.APPROVED if approve else ClockCorrection.REJECTED
    c.decided_by, c.decided_at, c.note = m.user, timezone.now(), note
    c.save(update_fields=["status", "decided_by", "decided_at", "note", "updated_at"])
    word = "approved" if approve else "declined"
    who = c.user.full_name or c.user.email
    audit.record(f"clocking.correction_{word}", request=request, school=m.school, actor=m.user, target=c,
                 summary=f"Clock-{c.kind} correction for {who} on {c.date:%a %d %b} ({tclock(c.time)}) {word}"
                         + (f": {note}" if note else ""))
    notify([c.user], school=c.school, category="account",
           title=f"Your clock-{c.kind} correction for {c.date:%a %d %b} was {word}",
           body=note or (f"Recorded as {tclock(c.time)}." if approve else ""), url=reverse("clocking:me"),
           dedupe_key=f"clockfix-done:{c.pk}")
    return c


# ================================================================ duty elsewhere

@transaction.atomic
def mark_duty(m, *, user, day, reason, request=None):
    from apps.accounts.models import Membership
    if not can_manage(m):
        raise ClockError("Only people who manage clocking can mark duty elsewhere.")
    if not Membership.objects.filter(school=m.school, user=user, status=Membership.ACTIVE).exclude(
            role__key__in=NON_STAFF).exists():
        raise ClockError("Choose a staff member of this school.")
    reason = (reason or "").strip()
    if len(reason) < 3:
        raise ClockError("Say where they are, e.g. \"WAEC supervision\".")
    d, created = StaffDuty.objects.update_or_create(school=m.school, user=user, date=day,
                                                    defaults={"reason": reason[:160], "created_by": m.user})
    audit.record("clocking.duty_marked", request=request, actor=m.user, school=m.school, target=d,
                 summary=f"{user.full_name or user.email} on duty elsewhere on {day:%a %d %b}: {reason[:80]}")
    return d


@transaction.atomic
def remove_duty(m, duty, request=None):
    if not can_manage(m) or duty.school_id != m.school_id:
        raise ClockError("Only people who manage clocking can change this.")
    audit.record("clocking.duty_removed", request=request, actor=m.user, school=m.school, target=duty,
                 summary=f"Duty elsewhere removed for {duty.user.full_name or duty.user.email} on {duty.date:%d %b}")
    duty.delete()


# ================================================================ student cards

def card_for(student, create=True):
    card = StudentCard.objects.filter(student=student).first()
    if card is None and create:
        try:
            with transaction.atomic():
                card = StudentCard.objects.create(school_id=student.school_id, student=student)
        except IntegrityError:
            card = StudentCard.objects.filter(student=student).first()
    return card


def cards_for(students):
    """{student_id: card}, creating missing cards."""
    have = {c.student_id: c for c in StudentCard.objects.filter(student__in=students)}
    for s in students:
        if s.pk not in have:
            have[s.pk] = card_for(s)
    return have


def card_payload(card):
    return CARD_PREFIX + card.token


def card_svg(card, scale=4):
    import segno
    return segno.make(card_payload(card), error="m").svg_inline(scale=scale, dark="#0B1220", light="#FFFFFF",
                                                                 border=2, omitsize=True)


@transaction.atomic
def replace_card(m, student, request=None):
    if not can_manage(m) or student.school_id != m.school_id:
        raise ClockError("Only people who manage clocking can replace ID cards.")
    card = card_for(student)
    card = StudentCard.objects.select_for_update().get(pk=card.pk)
    card.token = StudentCard._meta.get_field("token").default()
    card.active, card.replaced_at, card.times_replaced = True, timezone.now(), card.times_replaced + 1
    card.save(update_fields=["token", "active", "replaced_at", "times_replaced", "updated_at"])
    audit.record("clocking.card_replaced", request=request, actor=m.user, school=m.school, target=student,
                 summary=f"New gate ID card for {student.full_name}; the old card no longer works")
    return card


def _gate_key(m):
    return f"gatecard:{m.school_id}:{m.user_id}"


def _need_gate(m):
    if not can_gate(m):
        raise ClockError("Only gate officers can scan student cards.")


def find_by_card(m, raw):
    """The ACTIVE student this card belongs to (this school only)."""
    from apps.students.models import Student
    _need_gate(m)
    key = _gate_key(m)
    _throttle(key, GATE_FAIL_LIMIT, GATE_TOTAL_LIMIT, "Too many unknown cards. Wait 10 minutes, or type admission "
              "numbers.", "Too many scans in a short time. Wait a few minutes.")
    raw = str(raw or "").strip()
    card = None
    if raw.startswith(CARD_PREFIX) and len(raw) <= len(CARD_PREFIX) + 64:
        card = StudentCard.objects.select_related("student").filter(token=raw[len(CARD_PREFIX):]).first()
    if card is None or card.school_id != m.school_id or not card.active:
        _failed(key)
        raise ClockError("This card isn't valid here. It may be an old card that was replaced, or from another "
                         "school. Type the admission number instead.")
    if card.student.status != Student.ACTIVE:
        raise ClockError(f"{card.student.full_name} is not an active student of this school.")
    return card.student


def find_by_admission(m, text):
    from apps.students.models import Student
    _need_gate(m)
    key = _gate_key(m)
    _throttle(key, GATE_FAIL_LIMIT, GATE_TOTAL_LIMIT, "Too many wrong numbers. Wait 10 minutes.",
              "Too many checks in a short time. Wait a few minutes.")
    t = str(text or "").strip()[:40]
    s = Student.objects.filter(school=m.school, admission_number__iexact=t).first() if t else None
    if s is None:
        _failed(key)
        raise ClockError("No student has that admission number. Check it and try again.")
    if s.status != Student.ACTIVE:
        raise ClockError(f"{s.full_name} is not an active student of this school.")
    return s


def class_of(students):
    """{student_id: SchoolClass} in the current academic year."""
    from apps.academics.access import current_year
    from apps.academics.models import Enrollment
    students = list(students)
    if not students:
        return {}
    year = current_year(students[0].school)
    if year is None:
        return {}
    return {e.student_id: e.school_class for e in Enrollment.objects.filter(
        student__in=students, academic_year=year, status=Enrollment.ACTIVE).select_related("school_class")}


def student_next(student, now=None):
    """('arrive' | 'leave' | 'repeat', today's log, message for a repeat)."""
    now = _now(now)
    g = StudentGateLog.objects.filter(student=student, date=now.date()).first()
    if g is None:
        return "arrive", g, ""
    if g.left_at is None:
        if (now - g.arrived_at).total_seconds() < DOUBLE_SCAN_SECONDS:
            return "repeat", g, f"{student.first_name} already arrived at {clock(g.arrived_at)}."
        return "leave", g, ""
    return "repeat", g, f"{student.first_name} already left school at {clock(g.left_at)} today."


def _notify_gate(student, glog, action, gate_name):
    if action == "arrive":
        title = f"{student.first_name} arrived at school at {clock(glog.arrived_at)}"
    else:
        title = f"{student.first_name} left school at {clock(glog.left_at)}"
    return notify(guardian_users([student], "attendance"), school=glog.school, category="gate", title=title,
                  body=f"Scanned at the {gate_name.lower() if gate_name == 'Main gate' else gate_name}.",
                  url=reverse("familylink:portal"), dedupe_key=f"gate:{glog.pk}:{action}")


@transaction.atomic
def record_student(m, student, *, gate, method, now=None, request=None):
    """Arrive / leave one student at the gate. Returns (action, log, message)."""
    from apps.students.models import Student
    _need_gate(m)
    if student.school_id != m.school_id or student.status != Student.ACTIVE:
        raise ClockError("That student isn't an active student of this school.")
    if gate.school_id != m.school_id or not gate.is_active:
        raise ClockError("Unknown gate.")
    if method not in ("card", "admission"):
        method = "admission"
    now = _now(now)
    action, glog, msg = student_next(student, now)
    if action == "repeat":
        return action, glog, msg
    if action == "arrive":
        try:
            with transaction.atomic():
                glog = StudentGateLog.objects.create(school=m.school, student=student, date=now.date(), arrived_at=now,
                                                     in_gate=gate, in_method=method, in_by=m.user)
        except IntegrityError:  # scanned at two gates at the same moment
            glog = StudentGateLog.objects.get(student=student, date=now.date())
            return "repeat", glog, f"{student.first_name} already arrived at {clock(glog.arrived_at)}."
        msg = f"{student.first_name} arrived at {clock(now)}."
    else:
        glog = StudentGateLog.objects.select_for_update().get(pk=glog.pk)
        if glog.left_at is not None:
            return "repeat", glog, f"{student.first_name} already left school at {clock(glog.left_at)} today."
        glog.left_at, glog.out_gate, glog.out_method, glog.out_by = now, gate, method, m.user
        glog.save(update_fields=["left_at", "out_gate", "out_method", "out_by", "updated_at"])
        msg = f"{student.first_name} left at {clock(now)}."
    audit.record(f"clocking.student_{'arrived' if action == 'arrive' else 'left'}", request=request, actor=m.user,
                 school=m.school, target=glog,
                 summary=f"{student.full_name} {'arrived at' if action == 'arrive' else 'left'} school {clock(now)} "
                         f"({gate.name}, {'ID card' if method == 'card' else 'admission number typed'})")
    _notify_gate(student, glog, action, gate.name)
    if action == "arrive":
        try:
            with transaction.atomic():
                from apps.attendance.models import AttendanceRecord
                rec = AttendanceRecord.objects.filter(student=student, date=now.date()).first()
                if rec is None:
                    from apps.attendance.services import fill_from_gate
                    fill_from_gate(student, glog, m.user, student_is_late(settings_for(m.school), glog))
                if rec is not None and rec.status == AttendanceRecord.ABSENT:
                    alert_mismatch(student, now.date(), glog, "is marked absent in the class register")
        except Exception:  # an alert must never stop the gate
            log.exception("register mismatch alert failed")
    return action, glog, msg


def student_is_late(cfg, glog):
    return glog is not None and timezone.localtime(glog.arrived_at).time() > cfg.student_start_time


# ================================================================ register mismatch (read-only on attendance)

def register_flags(school, day=None, now=None):
    """Students who came through the gate on `day` but the class register disagrees.
    [{student, glog, class, reason}]"""
    from apps.attendance.models import AttendanceRecord
    from apps.students.models import Student
    now = _now(now)
    day = day or now.date()
    cfg = settings_for(school)
    logs = list(StudentGateLog.objects.filter(school=school, date=day).select_related("student"))
    if not logs:
        return []
    recs = dict(AttendanceRecord.objects.filter(school=school, date=day, student__in=[g.student for g in logs])
                .values_list("student_id", "status"))
    after_cutoff = day < now.date() or now.time() >= cfg.register_cutoff
    classes = class_of([g.student for g in logs])
    out = []
    for g in logs:
        if g.student.status != Student.ACTIVE:
            continue
        st = recs.get(g.student_id)
        reason = why = ""
        if st == AttendanceRecord.ABSENT:
            reason, why = "Marked absent in the class register", "is marked absent in the class register"
        elif after_cutoff and st is None:
            reason = f"Not on the class register by {tclock(cfg.register_cutoff)}"
            why = f"is not marked present in the class register by {tclock(cfg.register_cutoff)}"
        elif after_cutoff and st == AttendanceRecord.EXCUSED:
            reason, why = "Marked as excused absence in the register", "is marked as an excused absence in the register"
        if reason:
            out.append({"student": g.student, "glog": g, "class": classes.get(g.student_id), "reason": reason,
                        "why": why})
    out.sort(key=lambda f: (f["class"].name if f["class"] else "~", f["student"].last_name))
    return out


def alert_mismatch(student, day, glog, why):
    """Tell the class teacher (once per student per day)."""
    cls = class_of([student]).get(student.pk)
    if cls is None or cls.class_teacher_id is None:
        return 0
    from apps.accounts.models import User
    teacher = User.objects.filter(pk=cls.class_teacher_id).first()
    url = reverse("attendance:register", args=[cls.pk]) + f"?date={day.isoformat()}"
    return notify([teacher], school=glog.school, category="attendance",
                  title=f"Check the register: {student.full_name} came through the gate",
                  body=f"{student.first_name} arrived at {clock(glog.arrived_at)} on {day:%a %d %b} but {why} "
                       f"({cls.name}). Please check where they are.",
                  url=url, dedupe_key=f"gateflag:{student.pk}:{day.isoformat()}")


def maybe_alert_after_cutoff(school, now=None):
    """After the register check time, tell class teachers about flagged students
    (at most every 10 minutes per school; called by the kiosk and the Today board)."""
    now = _now(now)
    cfg = settings_for(school)
    if now.time() < cfg.register_cutoff or now.weekday() not in cfg.days():
        return 0
    if not cache.add(f"gateflag-run:{school.pk}:{now.date().isoformat()}", 1, 600):
        return 0
    n = 0
    try:
        for f in register_flags(school, now.date(), now):
            n += alert_mismatch(f["student"], now.date(), f["glog"], f["why"])
    except Exception:
        log.exception("after-cutoff register alerts failed")
    return n


# ================================================================ the Today board

def today_board(school, now=None):
    from apps.academics.access import current_year
    from apps.academics.models import Enrollment
    now = _now(now)
    day = now.date()
    cfg = settings_for(school)
    members = expected_staff(school, cfg)
    days = staff_days(school, members, day, day, now=now, cfg=cfg)
    staff = []
    for m in members:
        r = days[m.user_id][0]
        r["m"] = m
        staff.append(r)
    groups = {
        "in": [r for r in staff if r["status"] == "present" and r["clk"].in_at and not r["clk"].out_at],
        "late": [r for r in staff if r["status"] == "present" and r["late"]],
        "not_in": [r for r in staff if r["status"] in ("not_yet", "absent")],
        "leave": [r for r in staff if r["status"] in ("leave", "duty")],
        "left_early": [r for r in staff if r["status"] == "present" and r["left_early"]],
        "out": [r for r in staff if r["status"] == "present" and r["clk"].out_at],
    }
    logs = list(StudentGateLog.objects.filter(school=school, date=day).select_related("student", "in_gate"))
    classes = class_of([g.student for g in logs])
    for g in logs:
        g.cls = classes.get(g.student_id)
        g.late = student_is_late(cfg, g)
    year = current_year(school)
    enrolled = Enrollment.objects.filter(school=school, academic_year=year, status=Enrollment.ACTIVE,
                                         student__status="active").count() if year else 0
    flags = register_flags(school, day, now)
    return {
        "now": now, "cfg": cfg, "working": day.weekday() in cfg.days(), "closed": closed_days(school, day, day).get(day),
        "staff": staff, "groups": groups, "expected": len(staff),
        "present": sum(1 for r in staff if r["status"] == "present"),
        "logs": logs, "arrived": len(logs), "left": [g for g in logs if g.left_at],
        "still_in": [g for g in logs if not g.left_at], "late_students": [g for g in logs if g.late],
        "enrolled": enrolled, "not_scanned": max(0, enrolled - len(logs)), "flags": flags,
        "corrections": ClockCorrection.objects.filter(school=school, status=ClockCorrection.PENDING).count(),
    }
