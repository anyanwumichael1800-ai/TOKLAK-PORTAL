import datetime

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from apps.accounts.decorators import platform_admin_required, require_perm
from apps.core.money import MoneyError, to_kobo
from apps.finance import paystack
from apps.finance.models import PaystackTransaction
from apps.tenants.models import School

from . import services
from .models import IndividualSubscription, Plan, SchoolSubscription


@require_perm("subscription.view")
def home(request):
    st = services.state(request.school)
    return render(request, "billing/home.html", {
        "st": st, "plans": Plan.objects.filter(scope=Plan.SCHOOL, is_active=True),
        "can_pay": request.membership.has_perm("subscription.manage"), "paystack": paystack.enabled(),
        "credits": services.credits_status(request.user, request.school),
        "history": PaystackTransaction.objects.filter(school=request.school, purpose="subscription")[:20],
    })


@require_perm("subscription.manage")
@require_POST
def checkout(request, code):
    plan = get_object_or_404(Plan, code=code, scope=Plan.SCHOOL)
    try:
        url = services.start_checkout(membership_or_user=request.membership, plan=plan,
                                      period=request.POST.get("period", "monthly"), school=request.school,
                                      callback_url=request.build_absolute_uri(reverse("finance:callback")))
    except services.BillingError as exc:
        messages.error(request, str(exc))
        return redirect("billing:home")
    return redirect(url)


@login_required
def me(request):
    sub = IndividualSubscription.objects.filter(user=request.user).select_related("plan").first()
    credits = services.credits_status(request.user, request.school) if getattr(request, "school", None) else None
    return render(request, "billing/me.html", {
        "sub": sub, "plans": Plan.objects.filter(scope=Plan.INDIVIDUAL, is_active=True), "credits": credits,
        "paystack": paystack.enabled(),
        "history": PaystackTransaction.objects.filter(user=request.user, purpose="individual")[:20]})


@login_required
@require_POST
def me_checkout(request, code):
    plan = get_object_or_404(Plan, code=code, scope=Plan.INDIVIDUAL)
    try:
        url = services.start_checkout(membership_or_user=request.user, plan=plan,
                                      period=request.POST.get("period", "monthly"),
                                      callback_url=request.build_absolute_uri(reverse("finance:callback")))
    except services.BillingError as exc:
        messages.error(request, str(exc))
        return redirect("billing:me")
    return redirect(url)


# ------------------------------------------------------------ Super Admin

def _modules_from(text):
    mods = [m.strip() for m in text.replace("\n", ",").split(",") if m.strip()]
    return ["*"] if "*" in mods else mods


@platform_admin_required
def admin_plans(request):
    if request.method == "POST":
        plan = get_object_or_404(Plan, pk=request.POST.get("plan"))
        try:
            plan.name = request.POST.get("name", plan.name).strip()[:60] or plan.name
            plan.price_monthly_kobo = to_kobo(request.POST.get("monthly", "0") or "0")
            annual = request.POST.get("annual", "").strip()
            plan.price_annual_kobo = to_kobo(annual) if annual else None
            plan.ai_credits_monthly = int(request.POST.get("credits", "0") or 0)
            plan.modules = _modules_from(request.POST.get("modules", ""))
            plan.is_active = request.POST.get("is_active") == "on"
            plan.save()
        except (MoneyError, ValueError) as exc:
            messages.error(request, f"Not saved: {exc}")
        else:
            from apps.core import audit
            audit.record("billing.plan_updated", request=request, summary=f"Plan {plan.code} updated")
            messages.success(request, f"{plan.name} saved.")
        return redirect("billing:admin_plans")
    return render(request, "billing/admin_plans.html", {"plans": Plan.objects.all()})


@platform_admin_required
@require_POST
def admin_set_subscription(request, pk):
    school = get_object_or_404(School, pk=pk)
    plan = get_object_or_404(Plan, pk=request.POST.get("plan"), scope=Plan.SCHOOL)
    try:
        end = datetime.date.fromisoformat(request.POST.get("period_end", ""))
        status = request.POST.get("status", "active")
        if status not in (SchoolSubscription.TRIAL, SchoolSubscription.ACTIVE, SchoolSubscription.CANCELLED):
            raise ValueError("bad status")
        services.admin_set(actor=request.user, school=school, plan=plan, period_end=end, status=status,
                           request=request)
    except (ValueError, services.BillingError) as exc:
        messages.error(request, f"Not saved: {exc}")
    else:
        messages.success(request, "Subscription updated.")
    return redirect("platform_admin:school_detail", pk=pk)
