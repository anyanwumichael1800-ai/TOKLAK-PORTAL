"""Owner cost meter: measured usage × owner-entered prices → this month's cost,
a month-end projection, and budget warnings. Measured numbers and estimates are
kept clearly apart; nothing is guessed when a metric isn't measured yet."""
import calendar
import os
from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.db import connection
from django.utils import timezone

from apps.accounts.models import Membership, User
from apps.core.models import EmailLog
from apps.tenants.models import School

from .models import CostItem, CostSettings

LIVE_WINDOW_MINUTES = 5


def month_bounds(now=None):
    now = now or timezone.localtime()
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    days = calendar.monthrange(now.year, now.month)[1]
    elapsed = max(Decimal(str((now - start).total_seconds() / 86400)), Decimal("0.5"))
    return start, Decimal(days), elapsed


def live_users():
    now = timezone.now()
    since = now - timezone.timedelta(minutes=LIVE_WINDOW_MINUTES)
    live = User.objects.filter(last_seen_at__gte=since)
    per_school = (Membership.objects.filter(user__in=live, status=Membership.ACTIVE)
                  .values("school__name").order_by("school__name"))
    counts = {}
    for row in per_school:
        counts[row["school__name"]] = counts.get(row["school__name"], 0) + 1
    return {
        "now": live.count(),
        "last_hour": User.objects.filter(last_seen_at__gte=now - timezone.timedelta(hours=1)).count(),
        "today": User.objects.filter(last_seen_at__gte=now - timezone.timedelta(hours=24)).count(),
        "per_school": sorted(counts.items(), key=lambda kv: -kv[1]),
        "window": LIVE_WINDOW_MINUTES,
    }


def db_size_mb():
    try:
        if connection.vendor == "postgresql":
            with connection.cursor() as cur:
                cur.execute("SELECT pg_database_size(current_database())")
                return Decimal(cur.fetchone()[0]) / (1024 * 1024)
        if connection.vendor == "sqlite":
            return Decimal(os.path.getsize(settings.DATABASES["default"]["NAME"])) / (1024 * 1024)
    except Exception:  # noqa: BLE001 - a meter must never break the page
        return None
    return None


def tokens_this_month():
    from apps.ai.services import tokens_this_month as t
    return t()



def _phone_sent(channel, start):
    from apps.notifications.models import Delivery
    return Delivery.objects.filter(channel=channel, status=Delivery.SENT, created_at__gte=start).count()


def _voice_minutes(kind, start):
    from django.db.models import Sum

    from apps.ai.models import VoiceUsage
    secs = VoiceUsage.objects.filter(kind=kind, created_at__gte=start).aggregate(s=Sum("seconds"))["s"] or 0
    return (Decimal(secs) / 60).quantize(Decimal("0.1"))


def measure():
    start, _, _ = month_bounds()
    size = db_size_mb()
    return {
        "emails_sent": Decimal(EmailLog.objects.filter(sent=True, created_at__gte=start).count()),
        "active_users": Decimal(User.objects.filter(last_seen_at__gte=start).count()),
        "db_size_mb": size.quantize(Decimal("0.1")) if size is not None else None,
        "ai_tokens_thousands": (Decimal(tokens_this_month()) / 1000).quantize(Decimal("0.1")),
        "sms_sent": Decimal(_phone_sent("sms", start)),
        "whatsapp_sent": Decimal(_phone_sent("whatsapp", start)),
        "voice_heard_minutes": _voice_minutes("heard", start),
        "voice_spoken_minutes": _voice_minutes("spoken", start),
        "failed_emails": EmailLog.objects.filter(sent=False, created_at__gte=start).count(),
        "schools": School.objects.filter(status=School.ACTIVE).count(),
    }


# Metrics that accumulate through the month (projected); others are levels (not projected).
CUMULATIVE = {"emails_sent", "ai_tokens_thousands", "sms_sent", "whatsapp_sent", "voice_heard_minutes",
              "voice_spoken_minutes"}


def _money(x):
    return x.quantize(Decimal("1"), rounding=ROUND_HALF_UP)


def estimate():
    cfg = CostSettings.get()
    usage = measure()
    _, days, elapsed = month_bounds()
    rows, total_now, total_proj, problems = [], Decimal(0), Decimal(0), []
    for item in CostItem.objects.filter(active=True):
        rate = Decimal(1) if item.currency == "NGN" else cfg.usd_to_ngn
        if item.currency == "USD" and not cfg.usd_to_ngn:
            problems.append(f"Set the ₦ per US$ rate to include {item}.")
            continue
        if item.kind == CostItem.FIXED:
            now_cost = proj_cost = item.amount * rate
            used = None
        else:
            used = usage.get(item.metric)
            if used is None:
                rows.append({"item": item, "used": None, "now": None, "proj": None,
                             "note": "Not measured yet"})
                continue
            projected_use = used * days / elapsed if item.metric in CUMULATIVE else used
            per = Decimal(item.per_units or 1)
            now_cost = max(used - item.free_units, 0) / per * item.amount * rate
            proj_cost = max(projected_use - item.free_units, 0) / per * item.amount * rate
        total_now += now_cost
        total_proj += proj_cost
        rows.append({"item": item, "used": used, "now": _money(now_cost), "proj": _money(proj_cost), "note": ""})
    warnings = list(problems)
    budget = cfg.monthly_budget_ngn
    level = "ok"
    if budget > 0:
        pct = total_proj / budget * 100
        if total_proj > budget:
            level = "over"
            warnings.insert(0, f"Projected ₦{_money(total_proj):,} is above your ₦{_money(budget):,} monthly budget.")
        elif pct >= cfg.warn_percent:
            level = "warn"
            warnings.insert(0, f"Projected spend is {pct:.0f}% of your monthly budget.")
    if usage["failed_emails"]:
        warnings.append(f"{usage['failed_emails']} email(s) failed to send this month (check Resend).")
    return {"rows": rows, "now": _money(total_now), "projected": _money(total_proj), "budget": budget,
            "warnings": warnings, "level": level, "usage": usage, "settings": cfg,
            "days": int(days), "elapsed": float(elapsed)}
