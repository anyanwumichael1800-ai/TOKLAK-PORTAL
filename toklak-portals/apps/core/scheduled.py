"""Jobs that run on a schedule: event reminders and scheduled reports.

Render's free plan has no cron, so they run in two interchangeable ways:
* `python manage.py run_scheduled` (Render Cron Job or a shell), or
* a POST to /internal/run-scheduled/ with header X-Cron-Secret: <CRON_SECRET>, called hourly by
  .github/workflows/scheduled.yml (free). Each job is safe to run twice: it records what it already did.
"""
import logging

from django.core.cache import cache

log = logging.getLogger(__name__)


def run_all():
    if not cache.add("scheduled-jobs-running", 1, 600):  # another run is in progress
        return {"skipped": "already running"}
    out = {}
    try:
        try:
            from apps.events.services import send_reminders
            out["event_reminders"] = send_reminders()
            from apps.billing.services import apply_plan_changes
            out["plan_changes"] = apply_plan_changes()
            try:
                from apps.reports.scheduled import send_due_reports
                out["scheduled_reports"] = send_due_reports()
            except ImportError:
                pass
        except Exception:  # never let one bad job stop the others next hour
            log.exception("scheduled jobs failed")
            out["error"] = True
        try:
            from apps.accounts.erasure import run_due as run_erasures
            out["erasures"] = run_erasures()
        except Exception:  # noqa: BLE001
            log.exception("scheduled erasures failed")
            out["erasures"] = "error"
        for name, job in (("omega_briefings", "send_due"), ("early_warnings", "send_weekly_warnings")):
            try:
                from apps.ai import briefing
                out[name] = getattr(briefing, job)()
            except Exception:  # noqa: BLE001 - each job on its own
                log.exception("scheduled job %s failed", name)
                out[name] = "error"
    finally:
        cache.delete("scheduled-jobs-running")
    return out
