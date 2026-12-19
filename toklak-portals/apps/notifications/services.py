"""The shared notification service. Every module notifies people through
`notify()`; nobody sends emails for events directly.

* In-app notification always (in the user's inbox for that school).
* Email if the user's preference allows and Resend is configured; delivery is
  recorded honestly as sent / failed / skipped.
* SMS (Termii) and WhatsApp (Cloud API) by preference once configured, to the
  user's phone (or their guardian record's phone).
* Push (Firebase) to every device the user turned push on for.
* `dedupe_key` stops the same event notifying someone twice.
* Emails go out only after the triggering transaction commits.
"""
import logging

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.core.email import send_email

from . import channels
from .models import CATEGORIES, Delivery, Notification, Preference

log = logging.getLogger(__name__)
EMAIL_DEFAULTS = {"attendance": True, "results": True, "announcements": True, "messages": True, "account": True,
                  "activities": False, "events": True, "transport": False, "gate": False}


# SMS costs money per message, so by default only time-sensitive notices go by SMS.
# School-bus notices are frequent (up to four a day per child): in-app, WhatsApp and push by
# default; email and paid SMS only if the parent turns them on. Gate arrivals (twice a day per
# child) follow the same rule.
SMS_DEFAULTS = {"attendance": True, "results": False, "announcements": False, "messages": False, "account": True,
                "activities": False, "events": False, "transport": False, "gate": False}
WHATSAPP_DEFAULTS = {"attendance": True, "results": True, "announcements": True, "messages": True, "account": True,
                     "activities": False, "events": True, "transport": True, "gate": True}


def school_allows(school, category, channel):
    """The school's rule for this kind of notification on this channel (default: allowed)."""
    from .models import SchoolChannelRule
    rule = SchoolChannelRule.objects.filter(school=school, category=category).first()
    return True if rule is None else bool(getattr(rule, channel, True))


def wants_email(user, category):
    pref = Preference.objects.filter(user=user, category=category).first()
    return pref.email if pref else EMAIL_DEFAULTS.get(category, True)


def wants(user, category, channel):
    pref = Preference.objects.filter(user=user, category=category).first()
    value = getattr(pref, channel, None) if pref else None
    if value is None:
        if channel == "push":
            return True
        return (SMS_DEFAULTS if channel == "sms" else WHATSAPP_DEFAULTS).get(category, False)
    return value


def phone_for(user, school):
    """The user's own phone, else the phone on their guardian record at this school."""
    if channels.to_international(user.phone):
        return user.phone
    from apps.familylink.models import Guardian
    g = Guardian.objects.filter(school=school, user=user).exclude(phone="").first()
    return g.phone if g else ""


def notify(users, *, school, category, title, body="", url="", dedupe_key="", email=True):
    """Create notifications for `users` (iterable of User). Returns how many were created."""
    assert category in dict(CATEGORIES)
    if url and not url.startswith("/"):
        url = ""  # internal links only
    created = []
    seen = set()
    for user in users:
        if user is None or user.pk in seen or not user.is_active:
            continue
        seen.add(user.pk)
        try:
            with transaction.atomic():
                n = Notification.objects.create(school=school, user=user, category=category, title=title[:160],
                                                body=body, url=url, dedupe_key=dedupe_key[:120])
        except IntegrityError:
            continue  # already notified for this event
        created.append(n)
    if created and getattr(school, "is_demo", False):
        # Demo schools never send real messages: in-app notifications only.
        return len(created)
    if created:
        ids = [n.pk for n in created]
        if email:
            transaction.on_commit(lambda: _deliver_email(ids))
        if channels.sms_enabled() or channels.whatsapp_enabled():
            transaction.on_commit(lambda: _deliver_phone(ids))
        from . import push
        if push.enabled():
            transaction.on_commit(lambda: _deliver_push(ids))
    return len(created)


def _deliver_push(ids):
    from . import push
    from .models import DeviceToken
    for n in Notification.objects.filter(pk__in=ids).select_related("user", "school"):
        if not DeviceToken.objects.filter(user=n.user).exists() or not wants(n.user, n.category, "push") \
                or not school_allows(n.school, n.category, "push"):
            continue
        sent, detail = push.send_to_user(n.user, title=f"{n.school.name}: {n.title}", body=n.body, url=n.url)
        Delivery.objects.create(school=n.school, notification=n, channel="push",
                                status=Delivery.SENT if sent else Delivery.FAILED, detail=detail[:200])


def _deliver_phone(ids):
    sms_on, wa_on = channels.sms_enabled(), channels.whatsapp_enabled()
    for n in Notification.objects.filter(pk__in=ids).select_related("user", "school"):
        phone = phone_for(n.user, n.school)
        for channel, on in (("whatsapp", wa_on), ("sms", sms_on)):
            if not on or not wants(n.user, n.category, channel) or not school_allows(n.school, n.category, channel):
                continue
            if not phone:
                Delivery.objects.create(school=n.school, notification=n, channel=channel, status=Delivery.SKIPPED,
                                        detail="No phone number")
                continue
            if channel == "sms":
                ok, detail = channels.send_sms(phone, f"{n.school.name}: {n.title}. {n.body}"[:320])
            else:
                ok, detail = channels.send_whatsapp(phone, f"{n.school.name}: {n.title}", n.body)
            Delivery.objects.create(school=n.school, notification=n, channel=channel,
                                    status=Delivery.SENT if ok else Delivery.FAILED, detail=detail)


def _deliver_email(ids):
    for n in Notification.objects.filter(pk__in=ids).select_related("user", "school"):
        if not wants_email(n.user, n.category) or not school_allows(n.school, n.category, "email"):
            Delivery.objects.create(school=n.school, notification=n, channel="email", status=Delivery.SKIPPED,
                                    detail="Turned off in preferences")
            continue
        text = f"{n.body}\n\nOpen TOKLAK PORTALS to see more." if n.body else "Open TOKLAK PORTALS to see more."
        ok = send_email(n.user.email, f"{n.school.name}: {n.title}", text)
        Delivery.objects.create(school=n.school, notification=n, channel="email",
                                status=Delivery.SENT if ok else Delivery.FAILED,
                                detail="" if ok else "Email not configured or rejected")


def unread_count(user, school):
    if school is None or not user.is_authenticated:
        return 0
    return Notification.objects.filter(user=user, school=school, read_at__isnull=True).count()


def mark_read(user, school, ids=None):
    qs = Notification.objects.filter(user=user, school=school, read_at__isnull=True)
    if ids is not None:
        qs = qs.filter(pk__in=ids)
    return qs.update(read_at=timezone.now())


# ---------------------------------------------------------------- audiences

def guardian_users(students, aspect=None):
    """Logins of verified guardians with an active, unrestricted link to these
    students (optionally only those allowed to see `aspect`)."""
    from apps.familylink.access import ASPECTS
    from apps.familylink.models import Guardian, GuardianRelationship

    qs = GuardianRelationship.objects.filter(
        student__in=students, status=GuardianRelationship.ACTIVE, custody_restricted=False,
        guardian__verification_status=Guardian.VERIFIED, guardian__user__isnull=False,
    )
    if aspect:
        qs = qs.filter(**{ASPECTS[aspect]: True})
    return [link.guardian.user for link in qs.select_related("guardian__user")]


def members_with_perm(school, code):
    from apps.accounts.models import Membership
    return [m.user for m in Membership.objects.filter(school=school, status=Membership.ACTIVE,
                                                      role__permissions__code=code).select_related("user")]
