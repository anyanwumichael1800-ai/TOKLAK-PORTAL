from django.shortcuts import redirect, render
from django.contrib import messages
from django.core.paginator import Paginator
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.accounts.decorators import school_required
from apps.core.integrations import is_configured

from . import services
from .models import CATEGORIES, Notification, Preference


@school_required
def inbox(request):
    qs = Notification.objects.filter(user=request.user, school=request.school)
    cat = request.GET.get("c", "")
    if cat in dict(CATEGORIES):
        qs = qs.filter(category=cat)
    page = Paginator(qs, 30).get_page(request.GET.get("page"))
    return render(request, "notifications/inbox.html", {"page": page, "cat": cat, "categories": CATEGORIES})


@school_required
def open_notification(request, pk):
    n = get_object_or_404(Notification, pk=pk, user=request.user, school=request.school)
    if n.read_at is None:
        n.read_at = timezone.now()
        n.save(update_fields=["read_at", "updated_at"])
    return redirect(n.url if n.url.startswith("/") else "notifications:inbox")


@school_required
@require_POST
def mark_all_read(request):
    n = services.mark_read(request.user, request.school)
    messages.success(request, f"Marked {n} as read.")
    return redirect("notifications:inbox")


@school_required
def preferences(request):
    if request.method == "POST":
        from .channels import sms_enabled, whatsapp_enabled
        from .push import enabled as push_enabled
        push_on = push_enabled()
        for key, _ in CATEGORIES:
            values = {"email": request.POST.get(f"email_{key}") == "on"}
            if sms_enabled():  # only channels shown on the form are changed
                values["sms"] = request.POST.get(f"sms_{key}") == "on"
            if whatsapp_enabled():
                values["whatsapp"] = request.POST.get(f"wa_{key}") == "on"
            if push_on:
                values["push"] = request.POST.get(f"push_{key}") == "on"
            Preference.objects.update_or_create(user=request.user, category=key, defaults=values)
        messages.success(request, "Notification preferences saved.")
        return redirect("notifications:preferences")
    rows = [(key, label, services.wants_email(request.user, key), services.wants(request.user, key, "sms"),
             services.wants(request.user, key, "whatsapp"), services.wants(request.user, key, "push"))
            for key, label in CATEGORIES]
    from . import push
    from .channels import sms_enabled, whatsapp_enabled
    from .models import DeviceToken
    resp = render(request, "notifications/preferences.html", {
        "rows": rows, "email_ready": is_configured("resend"),
        "sms_ready": sms_enabled(), "whatsapp_ready": whatsapp_enabled(),
        "push_ready": push.enabled(), "push_config": push.web_config() if push.enabled() else None,
        "devices": DeviceToken.objects.filter(user=request.user).count(),
        "phone": services.phone_for(request.user, request.school),
    })
    if push.enabled():
        from apps.core.middleware import CSP
        resp["Content-Security-Policy"] = CSP.replace(
            "script-src 'self'", "script-src 'self' https://www.gstatic.com").replace(
            "connect-src 'self'", "connect-src 'self' https://*.googleapis.com https://www.gstatic.com")
    return resp


@school_required
@require_POST
def push_device(request):
    """Save (or forget) this browser's Firebase push token for the signed-in user."""
    from .models import DeviceToken
    token = (request.POST.get("token") or "").strip()
    if not token or len(token) > 512:
        return JsonResponse({"ok": False}, status=400)
    if request.POST.get("remove"):
        DeviceToken.objects.filter(user=request.user, token=token).delete()
    else:
        DeviceToken.objects.update_or_create(token=token, defaults={
            "user": request.user, "label": request.headers.get("User-Agent", "")[:120]})
    return JsonResponse({"ok": True, "devices": DeviceToken.objects.filter(user=request.user).count()})



def _admin(request):
    m = getattr(request, "membership", None)
    if m is None or not (m.has_perm("users.manage") or m.has_perm("connect.announce")):
        from django.core.exceptions import PermissionDenied
        raise PermissionDenied
    return m


@school_required
def deliveries(request):
    """Delivery history: what went out by email, SMS, WhatsApp and push, and what failed."""
    from django.core.paginator import Paginator

    from .models import CHANNELS, Delivery
    _admin(request)
    qs = Delivery.objects.filter(school=request.school).select_related("notification__user").order_by("-created_at")
    ch, st = request.GET.get("channel", ""), request.GET.get("status", "")
    if ch:
        qs = qs.filter(channel=ch)
    if st:
        qs = qs.filter(status=st)
    from django.db.models import Count
    week = timezone.now() - timezone.timedelta(days=7)
    summary = list(Delivery.objects.filter(school=request.school, created_at__gte=week)
                   .values("channel", "status").annotate(n=Count("id")).order_by("channel", "status"))
    return render(request, "notifications/deliveries.html", {
        "page": Paginator(qs, 50).get_page(request.GET.get("page")), "channels": CHANNELS, "channel": ch,
        "status": st, "summary": summary})


@school_required
def rules(request):
    from .models import CATEGORIES, SchoolChannelRule
    m = _admin(request)
    if not m.has_perm("users.manage"):
        from django.core.exceptions import PermissionDenied
        raise PermissionDenied
    if request.method == "POST":
        for key, _ in CATEGORIES:
            SchoolChannelRule.objects.update_or_create(school=request.school, category=key, defaults={
                ch: request.POST.get(f"{key}_{ch}") == "1" for ch in ("email", "sms", "whatsapp", "push")})
        from apps.core import audit
        audit.record("notifications.rules", request=request, school=request.school,
                     summary="Notification channel rules changed")
        messages.success(request, "Rules saved.")
        return redirect("notifications:rules")
    current = {r.category: r for r in SchoolChannelRule.objects.filter(school=request.school)}
    rows = [{"key": k, "label": v, "r": current.get(k)} for k, v in CATEGORIES]
    return render(request, "notifications/rules.html", {"rows": rows, "channels": ("email", "sms", "whatsapp", "push")})


@school_required
def templates_view(request):
    from .models import MessageTemplate
    _admin(request)
    if request.method == "POST":
        if request.POST.get("action") == "delete":
            MessageTemplate.objects.filter(school=request.school, pk=request.POST.get("pk")).delete()
        else:
            name, title, body = (request.POST.get(k, "").strip() for k in ("name", "title", "body"))
            if name and title and body:
                MessageTemplate.objects.create(school=request.school, name=name[:80], title=title[:160],
                                               body=body[:4000])
                messages.success(request, "Template saved.")
        return redirect("notifications:templates")
    return render(request, "notifications/templates.html",
                  {"items": MessageTemplate.objects.filter(school=request.school)})
