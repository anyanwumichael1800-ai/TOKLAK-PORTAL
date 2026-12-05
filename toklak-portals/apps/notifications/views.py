from django.contrib import messages
from django.core.paginator import Paginator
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
        for key, _ in CATEGORIES:
            values = {"email": request.POST.get(f"email_{key}") == "on"}
            if sms_enabled():  # only channels shown on the form are changed
                values["sms"] = request.POST.get(f"sms_{key}") == "on"
            if whatsapp_enabled():
                values["whatsapp"] = request.POST.get(f"wa_{key}") == "on"
            Preference.objects.update_or_create(user=request.user, category=key, defaults=values)
        messages.success(request, "Notification preferences saved.")
        return redirect("notifications:preferences")
    rows = [(key, label, services.wants_email(request.user, key), services.wants(request.user, key, "sms"),
             services.wants(request.user, key, "whatsapp")) for key, label in CATEGORIES]
    from .channels import sms_enabled, whatsapp_enabled
    return render(request, "notifications/preferences.html", {
        "rows": rows, "email_ready": is_configured("resend"),
        "sms_ready": sms_enabled(), "whatsapp_ready": whatsapp_enabled(),
        "phone": services.phone_for(request.user, request.school),
    })
