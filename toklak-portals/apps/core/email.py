"""Shared email service. Sends through Resend when configured; otherwise logs
that email is not configured (never pretends an email was delivered)."""
import logging

import requests
from django.conf import settings

from .integrations import is_configured

log = logging.getLogger(__name__)

RESEND_URL = "https://api.resend.com/emails"


def send_email(to, subject, text):
    """Returns True only if Resend accepted the message."""
    ok = _send(to, subject, text)
    from .models import EmailLog
    EmailLog.objects.create(to_domain=(to or "").rsplit("@", 1)[-1][:120], subject=subject[:200], sent=ok)
    return ok


def _send(to, subject, text):
    if not is_configured("resend"):
        log.warning("Email not sent (Resend not configured): subject=%s", subject)
        return False
    import os

    try:
        resp = requests.post(
            RESEND_URL,
            headers={"Authorization": f"Bearer {os.environ['RESEND_API_KEY']}"},
            json={"from": settings.EMAIL_FROM, "to": [to], "subject": subject, "text": text},
            timeout=10,
        )
    except requests.RequestException as exc:
        log.error("Resend request failed: %s", exc.__class__.__name__)
        return False
    if resp.status_code >= 300:
        log.error("Resend rejected email: status=%s", resp.status_code)
        return False
    return True
