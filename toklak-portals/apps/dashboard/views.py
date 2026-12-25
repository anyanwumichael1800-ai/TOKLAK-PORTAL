import logging

from django.db.models import Count
from django.shortcuts import redirect, render
from django.utils import timezone

from apps.accounts.decorators import school_required
from apps.accounts.models import Invitation, Membership
from apps.core.models import AuditLog

log = logging.getLogger(__name__)
GLANCE_PERMS = ("finance.manage", "attendance.manage", "results.view_all", "students.view_all")


def _glance(m):
    """'School at a glance': up to 4 small charts and the top insights, only from reports this member
    may see (school-wide money needs finance.manage, so parents and teachers never get it)."""
    if not any(m.has_perm(p) for p in GLANCE_PERMS):
        return None
    from apps.billing.services import entitled
    from apps.reports import charts as rch
    from apps.reports import services as rep
    try:
        keys = rep.allowed(m)
        cards = []
        for k in rep.GLANCE:
            if k in keys and len(cards) < 4:
                d = rep._run(m, k)
                if rch.has_data(d):
                    cards.append({"key": k, "title": rep.label(k), "chart": rch.from_dataset(d, compact=True)})
        lines = rep.top_insights(m, 4)
    except Exception:  # the dashboard must always load
        log.exception("dashboard glance failed")
        return None
    if not cards and not lines:
        return None
    return {"cards": cards, "insights": lines,
            "reports_link": m.has_perm("reports.view") and entitled(m.school, "reports")}


@school_required
def home(request):
    m = request.membership
    school = request.school
    ctx = {"widgets": []}
    from apps.growth.setup import checklist
    ctx["setup"] = checklist(request)
    if request.membership.is_head or request.membership.has_perm("school.settings"):
        from apps.accounts.erasure import pending_for, run_if_due
        ran = run_if_due(request.school)
        if ran == "closed":
            from django.contrib.auth import logout
            logout(request)
            return redirect("/")
        if ran == "cleared":
            from django.contrib import messages
            messages.success(request, "Start over is done: the school's data was cleared. Your school, staff, "
                                      "settings and plan are kept.")
        ctx["erasure"] = pending_for(request.school)
    m = request.membership
    if m.is_head or m.has_perm("reports.view") or m.has_perm("attendance.take") or m.has_perm("finance.manage"):
        try:
            from apps.ai import briefing
            ctx["briefing_items"] = briefing.build(m)[:6]
            ctx["briefing_greeting"] = briefing.greeting()
        except Exception:  # noqa: BLE001 - the dashboard must always load
            ctx["briefing_items"] = None

    if m.has_perm("users.manage"):
        counts = dict(
            Membership.objects.filter(school=school, status=Membership.ACTIVE)
            .values_list("role__name").annotate(n=Count("id")).values_list("role__name", "n")
        )
        ctx["role_counts"] = sorted(counts.items(), key=lambda kv: -kv[1])
        ctx["member_total"] = sum(counts.values())
        ctx["pending_invites"] = Invitation.objects.filter(
            school=school, accepted_at__isnull=True, revoked_at__isnull=True, expires_at__gt=timezone.now()
        ).count()
        ctx["show_people"] = True
        ctx["waiting_members"] = Membership.objects.filter(school=school, status=Membership.PENDING).count()

    if m.has_perm("subscription.manage"):
        from apps.billing.services import state as billing_state
        st = billing_state(school)
        if st["status"] in ("grace", "expired", "none") or (st["status"] in ("trial", "active") and st["days_left"] <= 7):
            ctx["billing"] = st

    if m.has_perm("students.view"):
        from apps.students.models import Application, Student
        ctx["student_total"] = Student.objects.for_school(school).filter(status=Student.ACTIVE).count()
        if m.has_perm("students.manage"):
            ctx["open_applications"] = Application.objects.for_school(school).filter(
                status__in=[Application.SUBMITTED, Application.REVIEW]).count()
    if m.has_perm("results.approve"):
        from apps.results.models import ResultSheet
        ctx["results_waiting"] = ResultSheet.objects.filter(school=school, status=ResultSheet.SUBMITTED).count()
    if m.has_perm("familylink.manage"):
        from apps.familylink.models import Guardian
        ctx["unverified_guardians"] = Guardian.objects.for_school(school).filter(
            verification_status=Guardian.UNVERIFIED).count()

    from apps.familylink.access import guardian_record, own_student_record, visible_children
    if guardian_record(request.user, school) is not None:
        ctx["my_children"] = visible_children(request.user, school)
        ctx["is_guardian"] = True
        from apps.navigation.context_processors import has_bus_children
        ctx["bus_pass"] = has_bus_children(request)
    ctx["my_student"] = own_student_record(request.user, school)

    from apps.connect.services import unread_conversations, visible_announcements
    ctx["unread_conversations"] = unread_conversations(request.user, school)
    ctx["latest_announcements"] = visible_announcements(request.user, school)[:3]
    from apps.events.services import visible_events
    today = timezone.localdate()
    ctx["upcoming_events"] = visible_events(m, today, today + timezone.timedelta(days=30))[:4] \
        if m.has_perm("events.view") else []

    from apps.billing.services import entitled
    if entitled(school, "clocking"):
        from apps.clocking import services as clocking
        if clocking.is_staff(m):
            from apps.clocking.models import StaffClock
            ctx["clock_today"] = StaffClock.objects.filter(school=school, user=request.user, date=today).first()
            ctx["clock_staff"] = True
        if clocking.can_view(m) and clocking.in_use(school):
            try:
                b = clocking.today_board(school)
                ctx["clock_board"] = {"present": b["present"], "expected": b["expected"],
                                      "late": len(b["groups"]["late"]), "not_in": len(b["groups"]["not_in"]),
                                      "arrived": b["arrived"], "flags": len(b["flags"])}
            except Exception:  # the dashboard must always load
                log.exception("dashboard clocking panel failed")

    ctx["glance"] = _glance(m)

    if m.has_perm("audit.view"):
        ctx["recent_activity"] = AuditLog.objects.filter(school=school).select_related("actor")[:8]

    # Quick actions are only offered when the action really exists and the user may do it.
    actions = []
    if m.has_perm("users.manage"):
        actions.append(("Invite a member", "accounts:invitations"))
        actions.append(("Manage members", "accounts:members"))
    if m.has_perm("join.teacher_code") or m.has_perm("join.staff_codes") or m.has_perm("join.admin_link"):
        actions.append(("Join codes", "accounts:join_codes"))
    if m.has_perm("students.manage"):
        actions.insert(0, ("Register a student", "students:create"))
        actions.insert(1, ("Admissions", "students:admissions"))
    if m.has_perm("familylink.manage"):
        actions.insert(2, ("FamilyLink", "familylink:families"))
    if m.has_perm("attendance.take") or m.has_perm("attendance.manage"):
        actions.insert(0, ("Take a register", "attendance:home"))
    if m.has_perm("results.enter") or m.has_perm("results.approve"):
        actions.insert(1, ("Results", "results:home"))
    if m.has_perm("transport.trips"):
        actions.insert(0, ("Today's bus trips", "ops:bus_trips"))
    if ctx.get("clock_board"):
        actions.insert(0, ("Gate clocking today", "clocking:today"))
    if m.has_perm("clocking.gate") and entitled(school, "clocking"):
        actions.insert(0, ("Open gate kiosk", "clocking:kiosk"))
    if ctx.get("clock_staff"):
        actions.insert(0, ("Clock in / out", "clocking:me"))
    if m.has_perm("school.settings"):
        actions.append(("Edit school profile", "accounts:school_profile"))
    actions.append(("My profile", "accounts:profile"))
    ctx["quick_actions"] = actions
    return render(request, "dashboard/home.html", ctx)
