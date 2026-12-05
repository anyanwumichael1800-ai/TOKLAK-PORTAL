from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from apps.connect.services import is_staff_member, resolve_audience
from apps.core import audit
from apps.notifications.services import notify

from .models import Event


class EventError(Exception):
    pass


def visible(membership, event):
    if event.school_id != membership.school_id:
        return False
    if membership.has_perm("events.manage") or event.audience == Event.EVERYONE:
        return True
    if event.audience == Event.STAFF:
        return is_staff_member(membership)
    users = resolve_audience(membership.school, event.audience, list(event.classes.values_list("pk", flat=True)))
    return membership.user in users or (event.audience != Event.CLASSES and is_staff_member(membership))


def visible_events(membership, start, end):
    qs = (Event.objects.filter(school=membership.school, cancelled_at__isnull=True, starts_on__lte=end)
          .exclude(ends_on__lt=start).exclude(ends_on__isnull=True, starts_on__lt=start).prefetch_related("classes"))
    return [e for e in qs if visible(membership, e)]


@transaction.atomic
def save_event(*, membership, data, classes, instance=None, notify_audience=False, request=None):
    if not membership.has_perm("events.manage"):
        raise EventError("You can't manage events.")
    if data.get("ends_on") and data["ends_on"] < data["starts_on"]:
        raise EventError("The event can't end before it starts.")
    if data["audience"] == Event.CLASSES and not classes:
        raise EventError("Choose at least one class.")
    e = instance or Event(school=membership.school, created_by=membership.user)
    for f in ("title", "description", "category", "starts_on", "ends_on", "start_time", "end_time", "location",
              "audience"):
        setattr(e, f, data.get(f))
    e.save()
    e.classes.set([c for c in classes if c.school_id == membership.school_id])
    audit.record("events.saved", request=request, school=e.school, target=e,
                 summary=f"{'Updated' if instance else 'Added'} event “{e.title}” on {e.starts_on:%d %b %Y}")
    if notify_audience:
        users = resolve_audience(e.school, "everyone" if e.audience == Event.EVERYONE else e.audience,
                                 [c.pk for c in e.classes.all()])
        notify(users, school=e.school, category="events", title=f"{e.title}: {e.starts_on:%a %d %b}",
               body=e.description[:200], url=reverse("events:detail", args=[e.pk]),
               dedupe_key=f"event:{e.pk}:{e.updated_at:%Y%m%d%H%M%S}")
    return e


@transaction.atomic
def cancel_event(*, membership, event, request=None):
    if not membership.has_perm("events.manage") or event.school_id != membership.school_id:
        raise EventError("You can't manage events.")
    event.cancelled_at = timezone.now()
    event.save(update_fields=["cancelled_at", "updated_at"])
    audit.record("events.cancelled", request=request, school=event.school, target=event,
                 summary=f"Cancelled event “{event.title}”")
