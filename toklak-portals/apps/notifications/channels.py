"""SMS (Termii) and WhatsApp (WhatsApp Business Cloud API) delivery.

Both stay off until their keys are set (Integrations page shows the status).
Written to the providers' documented HTTP APIs and tested with simulated
responses; treat them as "configured, not verified" until a live test.

* Phone numbers are normalised to Nigerian international format (234XXXXXXXXXX).
* Termii base URL and channel are configurable (accounts can have their own
  base URL; the "dnd" channel needs Termii's approval but reaches DND numbers).
* WhatsApp only lets businesses START a conversation with an approved message
  TEMPLATE. Create one in WhatsApp Manager with two body variables, e.g.
    "{{1}}\n\n{{2}}\n\nOpen TOKLAK PORTALS for details."
  and set WHATSAPP_TEMPLATE_NAME (and WHATSAPP_TEMPLATE_LANG, default "en").
"""
import os
import re

import requests

from apps.core.integrations import is_configured


def to_international(phone):
    """'0803 123 4567' / '+234 803…' / '234803…' → '2348031234567'; '' if not a valid Nigerian mobile.
    Numbers already in another country's international format (10–15 digits, no leading 0) pass through."""
    digits = re.sub(r"\D", "", phone or "")
    if digits.startswith("0") and len(digits) == 11:
        return "234" + digits[1:]
    if digits.startswith("234") and len(digits) == 13:
        return digits
    if (phone or "").strip().startswith("+") and 10 <= len(digits) <= 15:
        return digits
    return ""


def sms_enabled():
    return is_configured("termii")


def whatsapp_enabled():
    return is_configured("whatsapp") and bool(os.environ.get("WHATSAPP_TEMPLATE_NAME", "").strip())


def send_sms(phone, text):
    """Returns (ok, detail). Never raises."""
    to = to_international(phone)
    if not sms_enabled():
        return False, "SMS not configured"
    if not to:
        return False, "No valid phone number"
    base = os.environ.get("TERMII_BASE_URL", "").strip().rstrip("/") or "https://api.ng.termii.com"
    try:
        r = requests.post(f"{base}/api/sms/send", timeout=15, json={
            "api_key": os.environ["TERMII_API_KEY"], "to": to, "from": os.environ["TERMII_SENDER_ID"],
            "sms": text[:640], "type": "plain", "channel": os.environ.get("TERMII_CHANNEL", "generic") or "generic"})
        data = r.json() if r.content else {}
    except (requests.RequestException, ValueError):
        return False, "Couldn't reach Termii"
    ok = r.status_code < 300 and (data.get("code") == "ok" or bool(data.get("message_id")))
    return ok, "" if ok else str(data.get("message") or f"Termii error {r.status_code}")[:200]


def send_whatsapp(phone, title, body):
    """Template message (required for business-initiated chats). Returns (ok, detail)."""
    to = to_international(phone)
    if not whatsapp_enabled():
        return False, "WhatsApp not configured"
    if not to:
        return False, "No valid phone number"
    version = os.environ.get("WHATSAPP_API_VERSION", "").strip() or "v21.0"
    url = f"https://graph.facebook.com/{version}/{os.environ['WHATSAPP_PHONE_NUMBER_ID']}/messages"
    params = [{"type": "text", "text": _clean(title)[:200]}, {"type": "text", "text": _clean(body or "-")[:900]}]
    try:
        r = requests.post(url, timeout=15, headers={"Authorization": f"Bearer {os.environ['WHATSAPP_ACCESS_TOKEN']}"},
                          json={"messaging_product": "whatsapp", "to": to, "type": "template", "template": {
                              "name": os.environ["WHATSAPP_TEMPLATE_NAME"].strip(),
                              "language": {"code": os.environ.get("WHATSAPP_TEMPLATE_LANG", "en") or "en"},
                              "components": [{"type": "body", "parameters": params}]}})
        data = r.json() if r.content else {}
    except (requests.RequestException, ValueError):
        return False, "Couldn't reach WhatsApp"
    ok = r.status_code < 300 and bool(data.get("messages"))
    return ok, "" if ok else str((data.get("error") or {}).get("message") or f"WhatsApp error {r.status_code}")[:200]


def _clean(text):
    # Template parameters may not contain new lines, tabs or more than 4 consecutive spaces.
    return re.sub(r"\s+", " ", str(text)).strip()


def send_whatsapp_text(phone, text):
    """A free-form WhatsApp reply. Meta only allows these within 24 hours of the person's
    own last message (the "customer service window"), so use it only to answer them.
    Returns (ok, detail). Never raises."""
    to = to_international(phone) or re.sub(r"\D", "", phone or "")
    if not is_configured("whatsapp"):
        return False, "WhatsApp not configured"
    if not to:
        return False, "No valid phone number"
    version = os.environ.get("WHATSAPP_API_VERSION", "").strip() or "v21.0"
    url = f"https://graph.facebook.com/{version}/{os.environ['WHATSAPP_PHONE_NUMBER_ID']}/messages"
    try:
        r = requests.post(url, timeout=15, headers={"Authorization": f"Bearer {os.environ['WHATSAPP_ACCESS_TOKEN']}"},
                          json={"messaging_product": "whatsapp", "to": to, "type": "text",
                                "text": {"preview_url": False, "body": str(text)[:4000]}})
        data = r.json() if r.content else {}
    except (requests.RequestException, ValueError):
        return False, "Couldn't reach WhatsApp"
    ok = r.status_code < 300 and bool(data.get("messages"))
    return ok, "" if ok else str((data.get("error") or {}).get("message") or f"WhatsApp error {r.status_code}")[:200]
