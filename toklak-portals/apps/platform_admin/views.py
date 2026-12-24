"""Super Admin Console (module 30). Separate from school navigation; requires
User.is_platform_admin. Every state change is audited."""
from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.accounts import services
from apps.accounts.decorators import platform_admin_required
from apps.accounts.models import Membership, User
from apps.billing.models import Plan
from apps.billing.services import state as billing_state
from apps.core import audit as audit_log
from apps.core.integrations import all_statuses
from apps.core.models import AuditLog
from apps.tenants.models import School


@platform_admin_required
def overview(request):
    return render(request, "platform_admin/overview.html", {
        "school_total": School.objects.count(),
        "school_active": School.objects.filter(status=School.ACTIVE).count(),
        "school_suspended": School.objects.filter(status=School.SUSPENDED).count(),
        "user_total": User.objects.count(),
        "recent": AuditLog.objects.select_related("school", "actor")[:10],
        "providers": all_statuses(),
    })


@platform_admin_required
def schools(request):
    q = request.GET.get("q", "").strip()
    qs = School.objects.annotate(
        members=Count("memberships", filter=Q(memberships__status=Membership.ACTIVE))
    ).order_by("name")
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(slug__icontains=q) | Q(state__icontains=q))
    page = Paginator(qs, 25).get_page(request.GET.get("page"))
    return render(request, "platform_admin/schools.html", {"page": page, "q": q})


@platform_admin_required
def school_detail(request, pk):
    school = get_object_or_404(School, pk=pk)
    head = Membership.objects.filter(school=school, is_head=True).select_related("user").first()
    return render(request, "platform_admin/school_detail.html", {
        "school": school, "head": head,
        "members": Membership.objects.filter(school=school, status=Membership.ACTIVE).count(),
        "recent": AuditLog.objects.filter(school=school).select_related("actor")[:15],
        "st": billing_state(school), "plans": Plan.objects.filter(scope=Plan.SCHOOL),
        "erasures": school.erasures.all()[:5],
    })


@platform_admin_required
@require_POST
def erasure_action(request, pk, eid):
    from apps.accounts import erasure as er
    from apps.accounts.models import DataErasure
    e = get_object_or_404(DataErasure, pk=eid, school_id=pk)
    try:
        if request.POST.get("do") == "cancel":
            er.cancel(erasure=e, user=request.user, request=request)
            messages.success(request, "Cancelled.")
        elif request.POST.get("do") == "run" and e.pending:
            er.run(e)
            messages.success(request, "Done." if DataErasure.objects.get(pk=e.pk).done_at else "It didn't finish; see the result.")
            if e.kind == DataErasure.CLOSE:
                return redirect("platform_admin:schools")
    except er.ErasureError as exc:
        messages.error(request, str(exc))
    return redirect("platform_admin:school_detail", pk=pk)


@platform_admin_required
@require_POST
def school_set_status(request, pk):
    school = get_object_or_404(School, pk=pk)
    status = request.POST.get("status")
    try:
        services.set_school_status(school, status, request=request)
        messages.success(request, f"{school.name} is now {school.get_status_display().lower()}.")
    except services.MembershipError as exc:
        messages.error(request, str(exc))
    return redirect("platform_admin:school_detail", pk=pk)


@platform_admin_required
def audit(request):
    page = Paginator(AuditLog.objects.select_related("school", "actor"), 50).get_page(request.GET.get("page"))
    return render(request, "platform_admin/audit.html", {"page": page})


# ================================================================ owner console

def owner_required(view):
    """Platform admin with 2FA AND the configured PLATFORM_OWNER_EMAIL. Anyone
    else gets a 404, so the page's existence isn't revealed."""
    from functools import wraps

    @wraps(view)
    @platform_admin_required
    def wrapper(request, *args, **kwargs):
        if not request.user.is_platform_owner:
            raise Http404
        return view(request, *args, **kwargs)

    return wrapper


@owner_required
def owner(request):
    from django import forms as dj_forms

    from .metering import estimate, live_users
    from .models import CostItem, CostSettings

    class SettingsForm(dj_forms.ModelForm):
        class Meta:
            model = CostSettings
            fields = ["usd_to_ngn", "monthly_budget_ngn", "warn_percent"]

    class ItemForm(dj_forms.ModelForm):
        class Meta:
            model = CostItem
            fields = ["provider", "label", "kind", "metric", "amount", "per_units", "free_units", "currency"]

    cfg = CostSettings.get()
    sform, iform = SettingsForm(instance=cfg, prefix="s"), ItemForm(prefix="i")
    if request.method == "POST":
        a = request.POST.get("action")
        if a == "settings":
            sform = SettingsForm(request.POST, instance=cfg, prefix="s")
            if sform.is_valid():
                sform.save()
                audit_log.record("owner.cost_settings", request=request, summary="Updated cost meter settings")
                return redirect("platform_admin:owner")
        elif a == "add_item":
            iform = ItemForm(request.POST, prefix="i")
            if iform.is_valid():
                item = iform.save(commit=False)
                if item.kind == CostItem.PER_UNIT and not item.metric:
                    iform.add_error("metric", "Choose what usage this price applies to.")
                else:
                    item.save()
                    audit_log.record("owner.cost_item", request=request, summary=f"Added cost item {item}")
                    return redirect("platform_admin:owner")
        elif a in ("toggle", "delete"):
            item = get_object_or_404(CostItem, pk=request.POST.get("item"))
            if a == "toggle":
                item.active = not item.active
                item.save(update_fields=["active"])
            else:
                item.delete()
            audit_log.record("owner.cost_item", request=request, summary=f"{a.capitalize()}d cost item {item}")
            return redirect("platform_admin:owner")
    return render(request, "platform_admin/owner.html", {
        "live": live_users(), "est": estimate(), "sform": sform, "iform": iform,
        "items": CostItem.objects.all(),
    })


# ================================================================ support tickets

@platform_admin_required
def support_tickets(request):
    from apps.help.models import SupportTicket

    qs = SupportTicket.objects.select_related("school", "created_by").order_by("-updated_at")
    status = request.GET.get("status", "open")
    if status in dict(SupportTicket.STATUS_CHOICES):
        qs = qs.filter(status=status)
    else:
        status = ""
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(Q(subject__icontains=q) | Q(school__name__icontains=q) | Q(created_by__email__icontains=q))
    page = Paginator(qs, 25).get_page(request.GET.get("page"))
    return render(request, "platform_admin/tickets.html", {
        "page": page, "status": status, "q": q, "statuses": SupportTicket.STATUS_CHOICES,
    })


@platform_admin_required
def support_ticket(request, pk):
    from apps.help import services as help_services
    from apps.help.models import SupportReply, SupportTicket

    t = get_object_or_404(SupportTicket.objects.select_related("school", "created_by"), pk=pk)
    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action == "reply":
                help_services.platform_reply(user=request.user, ticket=t, body=request.POST.get("body", ""),
                                             request=request)
                messages.success(request, "Reply sent. The person who opened the ticket has been notified.")
            elif action == "close":
                help_services.close_ticket(ticket=t, actor=request.user, request=request, by_platform=True)
                messages.success(request, "Ticket closed.")
        except help_services.SupportError as exc:
            messages.error(request, str(exc))
        return redirect("platform_admin:support_ticket", pk=t.pk)
    return render(request, "platform_admin/ticket.html", {
        "t": t, "replies": SupportReply.objects.filter(ticket=t).select_related("author"), "platform_view": True,
    })
