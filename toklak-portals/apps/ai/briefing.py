"""The morning briefing: what needs attention today, built from live data with plain rules (no AI cost).

Each item is shown only to people whose role may see it, with a link to act on it. A broken item never breaks
the others (each check is wrapped), so the briefing is always shown."""
import logging

from django.urls import reverse
from django.utils import timezone

log = logging.getLogger(__name__)
FEE_ALERT_KOBO = 50_000 * 100  # owing more than ₦50,000


def _item(level, text, url="", label="Open"):
    return {"level": level, "text": text, "url": url, "label": label}


def school_day(school, day=None):
    from apps.academics.access import term_for_date
    day = day or timezone.localdate()
    return day.weekday() < 5 and term_for_date(school, day) is not None


def _registers_missing(m):
    from apps.academics.access import current_year, visible_classes
    from apps.attendance.models import AttendanceRecord
    if not (m.has_perm("attendance.manage") or m.has_perm("attendance.take")):
        return []
    if not school_day(m.school):
        return []
    today = timezone.localdate()
    year = current_year(m.school)
    classes = list(visible_classes(m).filter(is_active=True, enrollments__academic_year=year,
                                              enrollments__status="active").distinct())
    done = set(AttendanceRecord.objects.filter(school=m.school, date=today).values_list("school_class_id", flat=True))
    missing = [c.name for c in classes if c.pk not in done]
    if not missing or timezone.localtime().hour < 9:
        return []  # before 9am registers are still being taken
    names = ", ".join(missing[:6]) + (f" and {len(missing) - 6} more" if len(missing) > 6 else "")
    return [_item("high" if len(missing) > 2 else "medium",
                  f"{len(missing)} class register{'s' if len(missing) != 1 else ''} not taken today: {names}.",
                  reverse("attendance:home"), "Take registers")]


def _fees(m):
    if not m.has_perm("finance.manage"):
        return []
    from apps.academics.access import current_term
    from apps.finance.models import Invoice
    term = current_term(m.school)
    if term is None:
        return []
    owing = [inv for inv in Invoice.objects.filter(school=m.school, term=term,
                                                   status__in=[Invoice.ISSUED, Invoice.PART_PAID])
             if inv.balance_kobo > FEE_ALERT_KOBO]
    if not owing:
        return []
    total = sum(i.balance_kobo for i in owing)
    return [_item("medium", f"{len(owing)} student{'s' if len(owing) != 1 else ''} owe more than ₦50,000 this term "
                            f"(₦{total / 100:,.0f} in total).", reverse("finance:invoices"), "See invoices")]


def _results(m):
    if not m.has_perm("results.approve"):
        return []
    from apps.results.models import ResultSheet
    n = ResultSheet.objects.filter(school=m.school, status=ResultSheet.SUBMITTED).count()
    return [_item("medium", f"{n} results sheet{'s are' if n != 1 else ' is'} waiting for your approval.",
                  reverse("results:home"), "Review")] if n else []


def _joiners(m):
    if not (m.has_perm("join.staff_codes") or m.has_perm("members.manage")):
        return []
    from apps.accounts.models import Membership
    n = Membership.objects.filter(school=m.school, status=Membership.PENDING).count()
    return [_item("medium", f"{n} person{'s are' if n != 1 else ' is'} waiting for approval to join.",
                  reverse("accounts:members") + "#waiting", "Approve or decline")] if n else []


def _corrections(m):
    if not m.has_perm("clocking.manage"):
        return []
    from apps.clocking.models import ClockCorrection
    n = ClockCorrection.objects.filter(school=m.school, status=ClockCorrection.PENDING).count()
    return [_item("low", f"{n} staff clocking correction{'s' if n != 1 else ''} waiting.",
                  reverse("clocking:corrections"), "Decide")] if n else []


def _stock(m):
    if not m.has_perm("store.manage"):
        return []
    from apps.store.services import low_stock
    items = list(low_stock(m.school)[:30])
    return [_item("low", f"{len(items)} Campus Store item{'s are' if len(items) != 1 else ' is'} running low "
                         f"({', '.join(v.product.name for v in items[:3])}).", reverse("store:home"), "Restock")] \
        if items else []


def _events(m):
    from apps.events.services import visible_events
    today = timezone.localdate()
    evs = list(visible_events(m, today, today + timezone.timedelta(days=1))[:5])
    if not evs:
        return []
    names = "; ".join(f"{e.title} ({'today' if e.starts_on <= today else 'tomorrow'})" for e in evs)
    return [_item("low", f"Coming up: {names}.", reverse("events:calendar"), "Calendar")]


def _warnings(m):
    if not m.has_perm("earlywarning.view"):
        return []
    from apps.earlywarning.services import HIGH, flags
    rows = flags(m)
    high = [r for r in rows if r["level"] == HIGH]
    if not rows:
        return []
    return [_item("high" if high else "medium",
                  f"{len(rows)} student{'s' if len(rows) != 1 else ''} on the early-warning list"
                  + (f", {len(high)} serious" if high else "") + ".", reverse("earlywarning:home"), "See who")]


CHECKS = [_registers_missing, _results, _fees, _joiners, _warnings, _corrections, _stock, _events]


def build(m):
    items = []
    for check in CHECKS:
        try:
            items.extend(check(m))
        except Exception:  # noqa: BLE001 - one broken check must not hide the rest
            log.exception("briefing check %s failed", check.__name__)
    order = {"high": 0, "medium": 1, "low": 2}
    items.sort(key=lambda i: order.get(i["level"], 3))
    return items


def greeting():
    h = timezone.localtime().hour
    return "Good morning" if h < 12 else ("Good afternoon" if h < 17 else "Good evening")


def recipients(school):
    """Who gets the briefing delivered: the Head Admin and anyone who can see school reports."""
    from apps.accounts.models import Membership
    out = []
    for mm in Membership.objects.filter(school=school, status=Membership.ACTIVE).select_related("user", "role"):
        if getattr(mm, "is_head", False) or mm.has_perm("reports.view"):
            out.append(mm)
    return out


def send_due(now=None):
    """Called hourly (run_scheduled). Each school's briefing goes out once per school day at its hour."""
    from apps.notifications.services import notify
    from apps.tenants.models import School

    from .control import settings_for
    now = now or timezone.localtime()
    sent = 0
    for school in School.objects.filter(status=School.ACTIVE):
        s = settings_for(school)
        if not s.briefing_on or now.hour < s.briefing_hour or not school_day(school, now.date()):
            continue
        for mm in recipients(school):
            items = build(mm)
            if not items:
                continue
            body = "\n".join(f"• {i['text']}" for i in items[:8])
            notify([mm.user], school=school, category="briefing",
                   title=f"{greeting()}: today's briefing for {school.name}", body=body, url=reverse("ai:briefing"), dedupe_key=f"briefing:{school.pk}:{mm.user_id}:{now.date()}",
                   email=s.briefing_email)
            sent += 1
    return sent


def send_weekly_warnings(now=None):
    """Mondays: tell each class teacher (and early-warning viewers) about new serious flags in their classes."""
    from apps.accounts.models import Membership
    from apps.earlywarning.services import HIGH, flags
    from apps.notifications.services import notify
    from apps.tenants.models import School

    from .control import settings_for
    now = now or timezone.localtime()
    if now.weekday() != 0 or now.hour < 8:
        return 0
    week = now.date().isocalendar()
    sent = 0
    for school in School.objects.filter(status=School.ACTIVE):
        if not settings_for(school).warnings_on:
            continue
        for mm in Membership.objects.filter(school=school, status=Membership.ACTIVE).select_related("user", "role"):
            if not mm.has_perm("earlywarning.view"):
                continue
            try:
                rows = [r for r in flags(mm) if r["level"] == HIGH]
            except Exception:  # noqa: BLE001
                log.exception("early warning digest failed")
                continue
            if not rows:
                continue
            lines = "\n".join(f"• {r['student'].full_name} ({r['school_class'].name}): {'; '.join(r['reasons'][:2])}"
                              for r in rows[:8])
            notify([mm.user], school=school, category="early_warning",
                   title=f"{len(rows)} student{'s' if len(rows) != 1 else ''} may need help this week", body=lines,
                   url=reverse("earlywarning:home"), dedupe_key=f"ew:{school.pk}:{mm.user_id}:{week[0]}-{week[1]}")
            sent += 1
    return sent
