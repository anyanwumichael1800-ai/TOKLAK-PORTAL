"""Refer a school, get a free month: when a school that signed up with your
referral link pays for its first subscription, your school gets 30 days added."""
import datetime

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.core import audit

SESSION_KEY = "referral_code"
FREE_DAYS = 30


def remember(request):
    """Keep ?ref=CODE from the sign-up link until the school is registered."""
    code = (request.GET.get("ref") or "").strip().upper()[:12]
    if code:
        request.session[SESSION_KEY] = code


def attach(request, school):
    """Called right after a new school is registered."""
    from apps.tenants.models import School
    code = request.session.pop(SESSION_KEY, "")
    if not code:
        return None
    referrer = School.objects.filter(referral_code=code, is_demo=False).exclude(pk=school.pk).first()
    if referrer is None:
        return None
    school.referred_by = referrer
    school.save(update_fields=["referred_by"])
    audit.record("growth.referred_signup", request=request, school=referrer, target=school,
                 summary=f"{school.name} signed up with {referrer.name}'s referral link")
    return referrer


def reward_first_payment(school):
    """Give the referrer its free month the first time a referred school pays."""
    from apps.billing.models import SchoolSubscription

    from .models import ReferralReward
    referrer = school.referred_by
    if referrer is None or referrer.is_demo or ReferralReward.objects.filter(referred=school).exists():
        return None
    try:
        with transaction.atomic():
            reward = ReferralReward.objects.create(referrer=referrer, referred=school, months=1)
            sub = SchoolSubscription.objects.select_for_update().filter(school=referrer).first()
            if sub is not None:
                start = max(sub.period_end, timezone.localdate())
                sub.period_end = start + datetime.timedelta(days=FREE_DAYS)
                sub.save(update_fields=["period_end", "updated_at"])
    except IntegrityError:
        return None  # rewarded already (two webhooks at once)
    audit.record("growth.referral_reward", school=referrer, target=school,
                 summary=f"Free month: {school.name} started paying")
    from apps.notifications.services import notify
    from apps.accounts.models import Membership
    heads = [m.user for m in Membership.objects.filter(school=referrer, is_head=True, status=Membership.ACTIVE)]
    notify(heads, school=referrer, category="account", title="You earned a free month",
           body=f"{school.name} joined TOKLAK with your link and started paying. 30 days were added to your plan.",
           url="/app/growth/refer/")
    return reward


def summary(school):
    from .models import ReferralReward
    rewarded = set(ReferralReward.objects.filter(referrer=school).values_list("referred_id", flat=True))
    return [{"name": s.name, "joined": s.created_at, "rewarded": s.pk in rewarded}
            for s in school.referred_schools.order_by("-created_at")]
