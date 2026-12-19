"""Live connection checks (read-only calls that cost nothing), webhook status and usage monitoring.

A provider is only ever called "Verified" from a successful live check recorded here; otherwise it is
"Configured, not verified". Secret values are never shown or logged."""
import datetime
import os

import requests
from django.db import connection
from django.utils import timezone

from .files import supabase_headers
from .integrations import is_configured
from .models import IntegrationEvent

TIMEOUT = 12


def _get(url, headers=None, params=None):
    r = requests.get(url, headers=headers or {}, params=params or {}, timeout=TIMEOUT)
    return r.status_code < 300, f"HTTP {r.status_code}"


def _db():
    with connection.cursor() as c:
        c.execute("SELECT 1")
        c.fetchone()
    return True, f"Database answered ({connection.vendor})"


def _supabase():
    base = os.environ["SUPABASE_URL"].rstrip("/")
    key = os.environ["SUPABASE_SERVICE_ROLE_KEY"]
    return _get(f"{base}/storage/v1/bucket", supabase_headers(key))


def _openai():
    base = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    return _get(f"{base}/models", {"Authorization": f"Bearer {os.environ['OPENAI_API_KEY']}"})


def _paystack():
    return _get("https://api.paystack.co/transaction", {"Authorization": f"Bearer {os.environ['PAYSTACK_SECRET_KEY']}"},
                {"perPage": 1})


def _resend():
    return _get("https://api.resend.com/domains", {"Authorization": f"Bearer {os.environ['RESEND_API_KEY']}"})


def _termii():
    return _get("https://api.ng.termii.com/api/get-balance", params={"api_key": os.environ["TERMII_API_KEY"]})


def _whatsapp():
    v = os.environ.get("WHATSAPP_API_VERSION", "").strip() or "v21.0"
    return _get(f"https://graph.facebook.com/{v}/{os.environ['WHATSAPP_PHONE_NUMBER_ID']}",
                {"Authorization": f"Bearer {os.environ['WHATSAPP_ACCESS_TOKEN']}"}, {"fields": "display_phone_number"})


def _daily():
    return _get("https://api.daily.co/v1/rooms", {"Authorization": f"Bearer {os.environ['DAILY_API_KEY']}"},
                {"limit": 1})


def _elevenlabs():
    return _get("https://api.elevenlabs.io/v1/user", {"xi-api-key": os.environ["ELEVENLABS_API_KEY"]})


CHECKS = {"supabase_db": _db, "supabase": _supabase, "openai": _openai, "paystack": _paystack, "resend": _resend,
          "termii": _termii, "whatsapp": _whatsapp, "daily": _daily, "elevenlabs": _elevenlabs}
NO_FREE_CHECK = {"gcv": "Needs a picture to test: send Omega a photo of a document instead.",
                 "google_maps": "Each test request is billed; check the bus map page instead.",
                 "fcm": "Tested by sending a push to your own phone from Notification preferences.",
                 "sentry": "Errors appear in your Sentry dashboard.", "posthog": "Events appear in PostHog.",
                 "agora": "Not used."}


def check(key, user=None):
    if key not in CHECKS:
        raise KeyError(key)
    if not is_configured(key):
        ok, detail = False, "Credentials missing"
    else:
        try:
            ok, detail = CHECKS[key]()
        except requests.RequestException as exc:
            ok, detail = False, f"Couldn't connect ({exc.__class__.__name__})"
        except Exception as exc:  # a check must never crash the page
            ok, detail = False, f"Check failed ({exc.__class__.__name__})"
    return IntegrationEvent.objects.create(provider=key, kind=IntegrationEvent.CHECK, ok=ok, detail=detail[:200],
                                           by=user)


def log_webhook(provider, ok, detail=""):
    try:
        IntegrationEvent.objects.create(provider=provider, kind=IntegrationEvent.WEBHOOK, ok=ok, detail=detail[:200])
    except Exception:  # logging must never break a webhook
        pass


def health():
    """{provider: {"check": last check event, "webhook": last webhook event}}"""
    out = {}
    for e in IntegrationEvent.objects.order_by("-created_at")[:500]:
        slot = out.setdefault(e.provider, {})
        slot.setdefault(e.kind, e)
    return out


def usage(school=None, days=30):
    """Usage over the last N days, per provider (platform-wide, or one school)."""
    from apps.ai.models import AIUsage, VoiceUsage
    from apps.connect.models import CallRoom
    from apps.finance.models import PaystackTransaction
    from apps.notifications.models import Delivery
    from django.db.models import Count, Sum

    from .models import EmailLog, StoredFile
    since = timezone.now() - datetime.timedelta(days=days)
    q = (lambda qs: qs.filter(school=school)) if school else (lambda qs: qs)
    dl = dict(q(Delivery.objects.filter(created_at__gte=since, status="sent")).values("channel")
              .annotate(n=Count("id")).values_list("channel", "n"))
    ai = q(AIUsage.objects.filter(created_at__gte=since)).aggregate(n=Count("id"), p=Sum("prompt_tokens"),
                                                                     c=Sum("completion_tokens"))
    voice = q(VoiceUsage.objects.filter(created_at__gte=since)).aggregate(s=Sum("seconds"))
    files = q(StoredFile.objects.all()).aggregate(n=Count("id"), b=Sum("size"))
    rows = [
        ("openai", "Omega requests", f"{ai['n'] or 0:,} requests · {((ai['p'] or 0) + (ai['c'] or 0)):,} tokens"),
        ("openai", "Voice (heard + spoken)", f"{(voice['s'] or 0) // 60:,} minutes"),
        ("resend", "Emails sent", f"{dl.get('email', 0):,}" if school else
         f"{EmailLog.objects.filter(created_at__gte=since, sent=True).count():,}"),
        ("termii", "SMS sent", f"{dl.get('sms', 0):,}"),
        ("whatsapp", "WhatsApp messages sent", f"{dl.get('whatsapp', 0):,}"),
        ("fcm", "Push notifications sent", f"{dl.get('push', 0):,}"),
        ("paystack", "Paystack payments (successful)",
         f"{q(PaystackTransaction.objects.filter(created_at__gte=since, status='success')).count():,}"),
        ("daily", "Video calls started", f"{q(CallRoom.objects.filter(created_at__gte=since)).count():,}"),
        ("supabase", "Stored files (all time)", f"{files['n'] or 0:,} files · {(files['b'] or 0) / 1024 / 1024:,.1f} MB"),
    ]
    return rows
