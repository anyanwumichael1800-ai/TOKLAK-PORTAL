"""Omega and gate clocking: who is in, late or not in yet; students still in school;
approve a forgotten clock-out; mark a staff member on duty elsewhere.

Same rules as the pages: reading needs clocking.view, acting needs clocking.manage,
and every change goes through apps/clocking/services.py after the member presses
Confirm. Students whose parents said no to Omega are never named. Omega can never
clock anyone in or out: that needs the person at the gate."""
import datetime

from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from .actions import _one, go, point, proposal, say
from .tools import ToolError, _date, tool


def _hidden(m):
    from apps.safeguard.services import ai_opted_out_ids
    return ai_opted_out_ids(m.school)


def _name(u):
    return u.full_name or u.email


def _find_staff(m, text):
    from apps.clocking.services import expected_staff
    t = str(text or "").strip().lower()
    if not t:
        raise ToolError("Which staff member? Give their name or email.")
    staff = expected_staff(m.school)
    exact = [x for x in staff if t in (x.user.email.lower(), (x.user.full_name or "").lower())]
    if len(exact) == 1:
        return exact[0]
    words = t.split()
    hits = [x for x in staff if all(w in f"{x.user.full_name} {x.user.email}".lower() for w in words)]
    if not hits:
        raise ToolError(f"No staff member matching “{text}”.")
    if len(hits) > 1:
        raise ToolError(f"Several staff match “{text}”: " + "; ".join(_name(x.user) for x in hits[:5])
                        + ". Ask the user which one.")
    return hits[0]


@tool("clocking_status", "Gate clocking for a day (default today): which staff are in, late, not in yet, absent, on "
      "leave or left early, and students who arrived, left, are still in school, or came through the gate but are "
      "not marked present in the class register. who = staff, students or all. date like 2026-12-14.",
      {"date": {"type": "string"}, "who": {"type": "string", "enum": ["", "staff", "students", "all"]}},
      perm="clocking.view", module="clocking")
def clocking_status(m, date="", who="all"):
    from apps.clocking import services as S
    from apps.clocking.models import StudentGateLog
    who = who or "all"
    now = timezone.localtime()
    day = _date(date, "date") if date else now.date()
    if day > now.date():
        raise ToolError("That date is in the future.")
    out = {"date": day.isoformat(), "day": day.strftime("%A %d %B %Y")}
    cfg = S.settings_for(m.school)
    closed = S.closed_days(m.school, day, day).get(day)
    if closed or day.weekday() not in cfg.days():
        out["note"] = f"Not a working day ({closed or 'weekend / non-working day'})."
    if who in ("staff", "all"):
        members = S.expected_staff(m.school, cfg)
        rows = S.staff_days(m.school, members, day, day, now=now, cfg=cfg)
        staff = {"in": [], "late": [], "left_early": [], "not_in_yet": [], "absent": [], "on_leave_or_duty": [],
                 "no_clock_out": []}
        for x in members:
            r = rows[x.user_id][0]
            name = _name(x.user)
            if r["status"] == "present":
                staff["in"].append({"name": name, "in": S.clock(r["clk"].in_at), "out": S.clock(r["clk"].out_at)})
                if r["late"]:
                    staff["late"].append({"name": name, "minutes_late": r["minutes_late"]})
                if r["left_early"]:
                    staff["left_early"].append(name)
                if r["no_out"]:
                    staff["no_clock_out"].append(name)
            elif r["status"] == "not_yet":
                staff["not_in_yet"].append(name)
            elif r["status"] == "absent":
                staff["absent"].append(name)
            elif r["status"] in ("leave", "duty"):
                staff["on_leave_or_duty"].append(f"{name} ({r['label']})")
        staff["expected"] = len(members)
        staff["rules"] = (f"Resumption {S.tclock(cfg.resumption_time)}, {cfg.grace_minutes} minutes' grace, closing "
                          f"{S.tclock(cfg.closing_time)}, {cfg.days_label()}")
        out["staff"] = staff
    if who in ("students", "all"):
        hidden = _hidden(m)
        logs = list(StudentGateLog.objects.filter(school=m.school, date=day).select_related("student"))
        late = [g for g in logs if S.student_is_late(cfg, g)]
        still = [g for g in logs if not g.left_at]

        def nm(g):
            return g.student.full_name if g.student_id not in hidden else "(name hidden)"
        out["students"] = {
            "arrived": len(logs), "left": sum(1 for g in logs if g.left_at), "late": len(late),
            "still_in_school": len(still),
            "still_in_school_names": [nm(g) for g in still][:60],
            "late_names": [f"{nm(g)} ({S.clock(g.arrived_at)})" for g in late][:40],
            "register_mismatches": [{"student": f["student"].full_name if f["student"].pk not in hidden
                                     else "(name hidden)", "class": f["class"].name if f["class"] else "",
                                     "arrived": S.clock(f["glog"].arrived_at), "problem": f["reason"]}
                                    for f in S.register_flags(m.school, day, now)],
            "late_after": S.tclock(cfg.student_start_time)}
    return out


@tool("my_clocking", "The signed-in staff member's own clock-ins and clock-outs this month: days present, late, "
      "absent, average arrival, and today's clock in/out times.", {}, perm="dashboard.view", module="clocking")
def my_clocking(m):
    from apps.clocking import services as S
    from apps.clocking.models import StaffClock
    if not S.is_staff(m):
        raise ToolError("Clocking is only for staff.")
    now = timezone.localtime()
    s = S.month_summary(m.school, now.date(), user_ids=[m.user_id], now=now).get(m.user_id) or {}
    t = StaffClock.objects.filter(school=m.school, user=m.user, date=now.date()).first()
    return {"today_in": S.clock(t.in_at) if t else "", "today_out": S.clock(t.out_at) if t else "",
            "month": now.strftime("%B %Y"), "days_present": s.get("present", 0), "late": s.get("late", 0),
            "absent": s.get("absent", 0), "left_early": s.get("left_early", 0),
            "average_arrival": s.get("avg_arrival_label", "—"), "hours_worked": s.get("hours", 0),
            "note": "Clocking in or out must be done at the gate by scanning the QR code; Omega can't do it."}


@tool("decide_clock_correction", "Approve or decline a staff member's waiting clocking correction (forgot to clock "
      "in/out). Give the staff member's name; date if they have more than one waiting. The user confirms first.",
      {"staff": {"type": "string"}, "decision": {"type": "string", "enum": ["approve", "decline"]},
       "date": {"type": "string"}, "note": {"type": "string"}},
      perm="clocking.manage", module="clocking", action=True, required=("staff", "decision"))
def decide_clock_correction(m, staff, decision, date="", note=""):
    from apps.clocking.models import ClockCorrection
    if decision not in ("approve", "decline"):
        raise ToolError("decision must be approve or decline.")
    qs = ClockCorrection.objects.filter(school=m.school, status=ClockCorrection.PENDING).select_related("user")
    t = str(staff).strip()
    q = Q()
    for w in t.split():
        q &= Q(user__full_name__icontains=w) | Q(user__email__icontains=w)
    qs = qs.filter(q)
    if date:
        qs = qs.filter(date=_date(date, "date"))
    c = _one(qs.order_by("date"), "waiting clocking correction", t,
             lambda c: f"{_name(c.user)} {c.date:%d %b} clock-{c.kind}")
    if c.user_id == m.user_id:
        raise ToolError("Someone else must decide your own correction.")
    return proposal({"correction_id": c.pk, "approve": decision == "approve", "note": str(note or "")[:300]},
                    f"{'Approve' if decision == 'approve' else 'Decline'} {_name(c.user)}'s request to record "
                    f"clock-{c.kind} at {c.time:%H:%M} on {c.date:%a %d %b} (reason: {c.reason}).",
                    [go(reverse("clocking:corrections"), "Opening clocking corrections"),
                     point(f"#fix-{c.pk}", f"{_name(c.user)}, {c.date:%d %b}"), say("Ready to confirm")])


def run_decide_clock_correction(m, args, request=None):
    from apps.clocking import services as S
    from apps.clocking.models import ClockCorrection
    c = ClockCorrection.objects.get(pk=args["correction_id"], school=m.school)
    try:
        S.decide_correction(m, c, approve=args["approve"], note=args.get("note", ""), request=request)
    except S.ClockError as exc:
        raise ToolError(str(exc)) from exc
    return {"message": f"Correction {'approved and recorded' if args['approve'] else 'declined'}.",
            "url": reverse("clocking:corrections")}


@tool("mark_staff_duty", "Mark a staff member as on duty elsewhere for a day (training, exam supervision, a trip), so "
      "they are not counted absent or late. The user confirms first.",
      {"staff": {"type": "string"}, "date": {"type": "string", "description": "2026-12-14; default today"},
       "reason": {"type": "string"}},
      perm="clocking.manage", module="clocking", action=True, required=("staff", "reason"))
def mark_staff_duty(m, staff, reason, date=""):
    x = _find_staff(m, staff)
    day = _date(date, "date") if date else timezone.localdate()
    if abs((day - timezone.localdate()).days) > 60:
        raise ToolError("Choose a day within two months of today.")
    if len(str(reason).strip()) < 3:
        raise ToolError("Say where they are, e.g. WAEC supervision.")
    return proposal({"user_id": x.user_id, "date": day.isoformat(), "reason": str(reason).strip()[:160]},
                    f"Mark {_name(x.user)} as on duty elsewhere on {day:%a %d %b %Y} ({str(reason).strip()[:80]}). "
                    "They won't be counted absent or late that day.",
                    [go(reverse("clocking:settings"), "Opening clocking settings"), say("Ready to confirm")])


def run_mark_staff_duty(m, args, request=None):
    from apps.accounts.models import User
    from apps.clocking import services as S
    u = User.objects.get(pk=args["user_id"])
    try:
        S.mark_duty(m, user=u, day=datetime.date.fromisoformat(args["date"]), reason=args["reason"], request=request)
    except S.ClockError as exc:
        raise ToolError(str(exc)) from exc
    return {"message": f"{_name(u)} marked on duty elsewhere on {args['date']}.",
            "url": reverse("clocking:settings")}


RUNNERS = {"decide_clock_correction": run_decide_clock_correction, "mark_staff_duty": run_mark_staff_duty}
