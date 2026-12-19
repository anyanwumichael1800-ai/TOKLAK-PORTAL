"""Entitlement engine + subscription lifecycle.

Access to a module = role permission (as before) AND the school's plan includes
the module (checked server-side by EntitlementMiddleware for every request).
* New schools get a full-access trial (SUBSCRIPTION_TRIAL_DAYS).
* After the paid period ends, full access continues for SUBSCRIPTION_GRACE_DAYS,
  then only core modules work until renewal. Data is never deleted.
* Individual plans only add personal AI credits; they never unlock school
  modules or override school permissions, and nobody pays twice for AI their
  school already provides (school credits are used first).
"""
import datetime

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.core import audit

from .models import IndividualSubscription, Plan, SchoolSubscription

CORE_MODULES = {"dashboard", "settings", "integrations", "notifications", "help", "subscription"}

# Path prefix → module, for the middleware.
PATH_MODULES = [
    ("/app/students/", "students"), ("/app/familylink/", "familylink"), ("/app/academics/", "academics"),
    ("/app/results/", "academics"), ("/app/attendance/", "attendance"), ("/app/connect/", "school_connect"),
    ("/app/events/", "events"), ("/app/activities/", "classroom_activity"), ("/app/finance/", "finance"),
    ("/app/store/", "campus_store"), ("/app/ai/", "ai_workspace"),
    ("/app/reports/", "reports"), ("/app/gate/", "security"), ("/app/clocking/", "clocking"),
    ("/app/staff/me/", None), ("/app/staff/payslips/", None), ("/app/staff/", "teachers_staff"),
]


class BillingError(Exception):
    pass


def module_for_path(path):
    for prefix, module in PATH_MODULES:
        if path.startswith(prefix):
            return module
    if path.startswith("/app/ops/"):
        parts = path.split("/")
        return parts[3] if len(parts) > 3 and parts[3] else None
    if path.startswith("/app/m/"):
        parts = path.split("/")
        return parts[3] if len(parts) > 3 else None
    return None


def subscription(school):
    return SchoolSubscription.objects.filter(school=school).select_related("plan").first()


def state(school, today=None):
    """Returns dict: plan, status (trial/active/grace/expired/none), period_end, days_left."""
    today = today or timezone.localdate()
    sub = subscription(school)
    if sub is None:
        return {"plan": None, "status": "none", "period_end": None, "days_left": 0, "sub": None}
    grace_end = sub.period_end + datetime.timedelta(days=settings.SUBSCRIPTION_GRACE_DAYS)
    if sub.status == SchoolSubscription.CANCELLED or today > grace_end:
        status = "expired"
    elif today > sub.period_end:
        status = "grace"
    else:
        status = sub.status
    return {"plan": sub.plan, "status": status, "period_end": sub.period_end,
            "days_left": (sub.period_end - today).days, "grace_end": grace_end, "sub": sub}


def entitled_modules(school):
    st = state(school)
    if st["status"] in ("expired", "none"):
        return set(CORE_MODULES)
    mods = st["plan"].modules or []
    if "*" in mods:
        return {"*"}
    return set(mods) | CORE_MODULES | addon_modules(school)


def active_addons(school, today=None):
    from .models import SchoolAddOn
    today = today or timezone.localdate()
    return SchoolAddOn.objects.filter(school=school, starts_on__lte=today, ends_on__gte=today).select_related("addon")


def addon_modules(school):
    return {a.addon.module for a in active_addons(school) if a.addon.kind == "module" and a.addon.module}


def addon_credits(school):
    return sum(a.addon.value for a in active_addons(school) if a.addon.kind == "ai_credits")


def entitled(school, module):
    if module is None or module in CORE_MODULES:
        return True
    mods = entitled_modules(school)
    return "*" in mods or module in mods


@transaction.atomic
def start_trial(school):
    plan = Plan.objects.filter(scope=Plan.SCHOOL, is_active=True).order_by("-sort").first()
    if plan is None:
        return None
    sub, _ = SchoolSubscription.objects.get_or_create(
        school=school, defaults={"plan": plan, "status": SchoolSubscription.TRIAL,
                                 "period_end": timezone.localdate() + datetime.timedelta(days=settings.SUBSCRIPTION_TRIAL_DAYS)})
    return sub


def price_for(plan, period):
    if period == "annual":
        if not plan.price_annual_kobo:
            raise BillingError("This plan isn't offered annually.")
        return plan.price_annual_kobo
    return plan.price_monthly_kobo


@transaction.atomic
def start_checkout(*, membership_or_user, plan, period, callback_url, school=None):
    from apps.finance import paystack
    from apps.finance.models import PaystackTransaction
    if not plan.is_active:
        raise BillingError("This plan isn't available.")
    amount = price_for(plan, period)
    if amount <= 0:
        raise BillingError("This plan is free; nothing to pay.")
    user = getattr(membership_or_user, "user", membership_or_user)
    if plan.scope == Plan.SCHOOL:
        if school is None or not membership_or_user.has_perm("subscription.manage"):
            raise BillingError("Only the school's administrators can pay for the school plan.")
        purpose, obj = "subscription", school.pk
    else:
        purpose, obj = "individual", user.pk
    ref = paystack.new_reference("SUB" if purpose == "subscription" else "IND")
    PaystackTransaction.objects.create(school=school if purpose == "subscription" else None, user=user, reference=ref,
                                       purpose=purpose, object_id=str(obj), amount_kobo=amount, email=user.email,
                                       metadata={"plan": plan.code, "period": period})
    try:
        return paystack.initialize(email=user.email, amount_kobo=amount, reference=ref, callback_url=callback_url,
                                   metadata={"purpose": purpose, "plan": plan.code, "period": period})
    except paystack.PaystackError as exc:
        raise BillingError(str(exc)) from exc


def _extend(current_end, period):
    start = max(current_end or timezone.localdate(), timezone.localdate())
    return start + datetime.timedelta(days=365 if period == "annual" else 30)


@transaction.atomic
def apply_paid_subscription(txn):
    """Called once per verified Paystack success (see finance.services.settle)."""
    if txn.purpose == "addon":
        return apply_addon(txn)
    plan = Plan.objects.get(code=txn.metadata["plan"])
    period = txn.metadata.get("period", "monthly")
    if txn.purpose == "subscription":
        from apps.tenants.models import School
        school = School.objects.get(pk=txn.object_id)
        sub = SchoolSubscription.objects.select_for_update().filter(school=school).first()
        if sub is None:
            sub = SchoolSubscription(school=school, plan=plan, period_end=timezone.localdate())
        sub.period_end = _extend(sub.period_end if sub.status != SchoolSubscription.TRIAL else None, period)
        sub.plan, sub.status, sub.next_plan = plan, SchoolSubscription.ACTIVE, None
        sub.save()
        audit.record("billing.subscription_paid", school=school, actor=txn.user,
                     summary=f"{plan.name} ({period}) paid via Paystack {txn.reference}; active until {sub.period_end}")
        from apps.growth.referrals import reward_first_payment
        reward_first_payment(school)
    elif txn.purpose == "addon":
        return apply_addon(txn)
    else:
        sub, _ = IndividualSubscription.objects.get_or_create(user=txn.user, defaults={"plan": plan})
        sub.plan, sub.period_end = plan, _extend(sub.period_end, period)
        sub.save()


@transaction.atomic
def admin_set(*, actor, school, plan, period_end, status, request=None):
    """Super Admin manual change (e.g. offline payment, goodwill extension). Audited."""
    if not actor.is_platform_admin:
        raise BillingError("Platform administrators only.")
    sub, _ = SchoolSubscription.objects.get_or_create(school=school, defaults={"plan": plan, "period_end": period_end})
    old = f"{sub.plan.name}/{sub.status}/{sub.period_end}"
    sub.plan, sub.period_end, sub.status = plan, period_end, status
    sub.save()
    audit.record("billing.admin_set", request=request, actor=actor, school=school,
                 summary=f"Subscription {old} → {plan.name}/{status}/{period_end}")


# ---------------------------------------------------------------- AI credits

def credits_status(user, school):
    """Monthly AI credits: the school's pool first, then the user's personal plan."""
    from apps.ai.models import AIUsage
    month_start = timezone.localdate().replace(day=1)
    st = state(school)
    school_allow = st["plan"].ai_credits_monthly if st["plan"] and st["status"] not in ("expired", "none") else 0
    school_allow += addon_credits(school)
    school_used = AIUsage.objects.filter(school=school, created_at__date__gte=month_start, charged_to="school").count()
    ind = IndividualSubscription.objects.filter(user=user).select_related("plan").first()
    personal_allow = 0
    if ind and (ind.plan.price_monthly_kobo == 0 or (ind.period_end and ind.period_end >= timezone.localdate())):
        personal_allow = ind.plan.ai_credits_monthly
    else:
        free = Plan.objects.filter(scope=Plan.INDIVIDUAL, price_monthly_kobo=0, is_active=True).first()
        personal_allow = free.ai_credits_monthly if free else 0
    personal_used = AIUsage.objects.filter(user=user, created_at__date__gte=month_start, charged_to="personal").count()
    return {"school_left": max(school_allow - school_used, 0), "school_allow": school_allow,
            "personal_left": max(personal_allow - personal_used, 0), "personal_allow": personal_allow}


def charge_ai_credit(user, school):
    """Returns "school"/"personal" to charge, or raises if nothing left."""
    c = credits_status(user, school)
    if c["school_left"] > 0:
        return "school"
    if c["personal_left"] > 0:
        return "personal"
    raise BillingError("No AI credits left this month. Your school can upgrade, or you can add a personal plan.")



# ---------------------------------------------------------------- 0.14: downgrades and add-ons
def schedule_downgrade(*, membership, plan, request=None):
    """Switch to a cheaper plan when the current paid period ends (nothing is cut off early, no refunds)."""
    if not membership.has_perm("subscription.manage"):
        raise BillingError("Only the school's administrators can change the plan.")
    sub = subscription(membership.school)
    if sub is None or not plan.is_active or plan.scope != Plan.SCHOOL:
        raise BillingError("Choose an available school plan.")
    if plan.price_monthly_kobo >= sub.plan.price_monthly_kobo:
        raise BillingError("That plan isn't cheaper. Use Upgrade to move up straight away.")
    sub.next_plan = plan
    sub.save(update_fields=["next_plan", "updated_at"])
    audit.record("billing.downgrade_scheduled", request=request, school=membership.school,
                 summary=f"Switch from {sub.plan.name} to {plan.name} on {sub.period_end:%d %b %Y}")
    return sub


def cancel_downgrade(*, membership, request=None):
    if not membership.has_perm("subscription.manage"):
        raise BillingError("Only the school's administrators can change the plan.")
    SchoolSubscription.objects.filter(school=membership.school).update(next_plan=None)
    audit.record("billing.downgrade_cancelled", request=request, school=membership.school,
                 summary="Planned plan change cancelled")


def apply_plan_changes(today=None):
    """At the end of a paid period, move schools to the plan they chose. Free plans stay active; paid ones are
    renewed by paying for the new plan (the usual grace period applies)."""
    today = today or timezone.localdate()
    n = 0
    for sub in SchoolSubscription.objects.filter(next_plan__isnull=False, period_end__lt=today) \
            .select_related("next_plan", "plan", "school"):
        old = sub.plan.name
        sub.plan, sub.next_plan = sub.next_plan, None
        if sub.plan.price_monthly_kobo == 0:
            sub.status, sub.period_end = SchoolSubscription.ACTIVE, today + datetime.timedelta(days=3650)
        sub.save()
        audit.record("billing.plan_changed", school=sub.school, summary=f"Moved from {old} to {sub.plan.name}")
        n += 1
    return n


def start_addon_checkout(*, membership, addon, callback_url):
    from apps.finance import paystack
    from apps.finance.models import PaystackTransaction
    if not membership.has_perm("subscription.manage"):
        raise BillingError("Only the school's administrators can buy add-ons.")
    if not addon.is_active or addon.price_kobo <= 0:
        raise BillingError("This add-on isn't available.")
    st = state(membership.school)
    if st["status"] in ("expired", "none"):
        raise BillingError("Renew the school plan first; add-ons sit on top of a plan.")
    ref = paystack.new_reference("ADD")
    PaystackTransaction.objects.create(school=membership.school, user=membership.user, reference=ref,
                                       purpose="addon", object_id=str(membership.school_id),
                                       amount_kobo=addon.price_kobo, email=membership.user.email,
                                       metadata={"addon": addon.code})
    try:
        return paystack.initialize(email=membership.user.email, amount_kobo=addon.price_kobo, reference=ref,
                                   callback_url=callback_url, metadata={"purpose": "addon", "addon": addon.code})
    except paystack.PaystackError as exc:
        raise BillingError(str(exc)) from exc


def apply_addon(txn):
    from apps.tenants.models import School

    from .models import AddOn, SchoolAddOn
    addon = AddOn.objects.get(code=txn.metadata["addon"])
    school = School.objects.get(pk=txn.object_id)
    today = timezone.localdate()
    current = SchoolAddOn.objects.filter(school=school, addon=addon, ends_on__gte=today).order_by("-ends_on").first()
    start = (current.ends_on + datetime.timedelta(days=1)) if current else today
    SchoolAddOn.objects.create(school=school, addon=addon, starts_on=start,
                               ends_on=start + datetime.timedelta(days=30 * addon.months - 1), reference=txn.reference)
    audit.record("billing.addon_paid", school=school, actor=txn.user,
                 summary=f"Add-on {addon.name} paid via Paystack {txn.reference}")
