import hashlib
import hmac
import json
import logging
import os

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.http import HttpResponse, HttpResponseForbidden
from django.shortcuts import redirect, render
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from apps.accounts.decorators import school_required
from apps.core import audit
from apps.notifications.channels import send_whatsapp_text

from . import bot, facts
from .models import WhatsAppInbound, WhatsAppLink, WhatsAppLinkCode

log = logging.getLogger(__name__)
MAX_MESSAGES = 20  # per webhook call


def _signature_ok(request):
    secret = os.environ.get("WHATSAPP_APP_SECRET", "").strip()
    sent = request.headers.get("X-Hub-Signature-256", "")
    if not secret or not sent.startswith("sha256="):
        return False
    good = hmac.new(secret.encode(), request.body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(good, sent[7:])


@csrf_exempt
def webhook(request):
    if request.method == "GET":  # Meta's one-time "Verify and save" check
        token = os.environ.get("WHATSAPP_VERIFY_TOKEN", "").strip()
        if (token and request.GET.get("hub.mode") == "subscribe"
                and hmac.compare_digest(request.GET.get("hub.verify_token", ""), token)):
            return HttpResponse(request.GET.get("hub.challenge", ""), content_type="text/plain")
        return HttpResponseForbidden("Verification failed")
    if request.method != "POST":
        return HttpResponse(status=405)
    from apps.core.integration_health import log_webhook
    if not bot.enabled() or not _signature_ok(request):
        log_webhook("whatsapp", False, "Refused: feature off or bad signature")
        return HttpResponseForbidden("Bad signature")
    log_webhook("whatsapp", True, "Messages received")
    try:
        payload = json.loads(request.body or b"{}")
    except ValueError:
        return HttpResponse("ok")
    our_number = os.environ.get("WHATSAPP_PHONE_NUMBER_ID", "").strip()
    handled = 0
    for entry in payload.get("entry") or []:
        for change in entry.get("changes") or []:
            value = change.get("value") or {}
            if str((value.get("metadata") or {}).get("phone_number_id", "")) != our_number:
                continue
            for msg in value.get("messages") or []:
                if handled >= MAX_MESSAGES:
                    break
                handled += 1
                _one(msg)
    return HttpResponse("ok")


def _one(msg):
    mid, phone = str(msg.get("id", ""))[:128], "".join(ch for ch in str(msg.get("from", "")) if ch.isdigit())[:16]
    if not mid or not phone:
        return
    try:
        with transaction.atomic():
            WhatsAppInbound.objects.create(message_id=mid)
    except IntegrityError:
        return  # Meta retried a message we already answered
    if mid.endswith(("0", "5")):  # now and then, forget ids older than a week
        from django.utils import timezone
        WhatsAppInbound.objects.filter(received_at__lt=timezone.now() - timezone.timedelta(days=7)).delete()
    if msg.get("type") == "text":
        text = (msg.get("text") or {}).get("body", "")
    elif msg.get("type") == "interactive":
        i = msg.get("interactive") or {}
        text = (i.get("button_reply") or i.get("list_reply") or {}).get("title", "")
    else:
        text = ""
    try:
        reply = bot.handle(phone, text) if text else (
            "" if not WhatsAppLink.objects.filter(phone=phone).exists()
            else "I can only read text messages for now. " + bot.MENU)
    except Exception:  # never let one message break the webhook (Meta would retry forever)
        log.exception("whatsapp omega failed")
        reply = "Sorry, something went wrong. Please try again in a moment."
    if reply:
        ok, detail = send_whatsapp_text(phone, reply)
        if not ok:
            log.warning("whatsapp reply not sent: %s", detail)


# ------------------------------------------------------------------ parent page

@school_required
def parent(request):
    m = getattr(request, "membership", None)
    if m is None:
        raise PermissionDenied
    from .staff import staff_membership
    is_parent = bool(facts.parent_schools(request.user))
    is_staff = staff_membership(request.user) is not None
    link = WhatsAppLink.objects.filter(user=request.user).first()
    code = request.session.pop("wa_link_code", None)
    number = "".join(ch for ch in os.environ.get("WHATSAPP_DISPLAY_NUMBER", "") if ch.isdigit())
    return render(request, "whatsapp/parent.html", {
        "on": bot.enabled(), "is_parent": is_parent, "is_staff": is_staff, "link": link, "code": code,
        "number": number})


@school_required
@require_POST
def new_code(request):
    from .staff import staff_membership
    if getattr(request, "membership", None) is None or not (facts.parent_schools(request.user)
                                                             or staff_membership(request.user)):
        raise PermissionDenied
    request.session["wa_link_code"] = WhatsAppLinkCode.issue(request.user)
    return redirect("whatsapp:parent")


@school_required
@require_POST
def unlink(request):
    if getattr(request, "membership", None) is None:
        raise PermissionDenied
    deleted, _ = WhatsAppLink.objects.filter(user=request.user).delete()
    if deleted:
        audit.record("whatsapp.unlinked", request=request, school=None, target=request.user,
                     summary="Parent unlinked WhatsApp from Omega")
        messages.success(request, "WhatsApp unlinked. Omega won't answer that number any more.")
    return redirect("whatsapp:parent")
