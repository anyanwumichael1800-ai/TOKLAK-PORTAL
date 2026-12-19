"""Custom reports and scheduled report emails.

Each recipient only ever receives the datasets their own role may see, worked out at send time,
so changing someone's role takes effect on the next email."""
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import Membership
from apps.core import audit

from . import services
from .models import ReportSchedule


def sections_for(membership, keys, period=None):
    allowed = set(services.allowed(membership))
    out = []
    for k in keys:
        if k in allowed:
            out.append((k, services._run(membership, k, period or None)))
    return out


def headline(data, limit=6):
    rows = data["rows"][:limit]
    lines = [data["title"]]
    for r in rows:
        lines.append("  • " + " · ".join(str(c) for c in r[:len(data["columns"])]))
    if len(data["rows"]) > limit:
        lines.append(f"  … and {len(data['rows']) - limit} more rows")
    return "\n".join(lines)


def is_due(schedule, today):
    if not schedule.active:
        return False
    if schedule.frequency == ReportSchedule.WEEKLY:
        return today.weekday() == 0 and schedule.last_sent_on != today
    return today.day == 1 and schedule.last_sent_on != today


def send_due_reports(today=None, base_url=""):
    from django.conf import settings as dj

    from apps.core.email import send_email
    from apps.notifications.services import notify
    today = today or timezone.localdate()
    base = base_url or getattr(dj, "SITE_URL", "") or ""
    sent = 0
    for sch in ReportSchedule.objects.filter(active=True).select_related("report__school", "report__owner"):
        if not is_due(sch, today):
            continue
        rep = sch.report
        people = {rep.owner} | set(sch.recipients.all())
        for u in people:
            m = Membership.objects.filter(user=u, school=rep.school, status=Membership.ACTIVE).first()
            if m is None:
                continue
            secs = sections_for(m, rep.keys, rep.period)
            if not secs:
                continue
            url = base + reverse("reports:saved", args=[rep.pk])
            text = (f"{rep.name} for {rep.school.name}, {today:%d %B %Y}\n\n" + "\n\n".join(headline(d) for _, d in secs)
                    + f"\n\nOpen the full report (sign-in needed): {url}")
            send_email(u.email, f"{rep.name} · {rep.school.name}", text)
            notify([u], school=rep.school, category="account", title=f"Report ready: {rep.name}",
                   body=f"{len(secs)} section(s)", url=reverse("reports:saved", args=[rep.pk]),
                   dedupe_key=f"sched:{sch.pk}:{today}", email=False)
            sent += 1
        sch.last_sent_on = today
        sch.save(update_fields=["last_sent_on", "updated_at"])
        audit.record("reports.scheduled_sent", school=rep.school, target=rep,
                     summary=f"Scheduled report '{rep.name}' sent to {len(people)} people")
    return sent
