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



# ---------------------------------------------------------------- 0.14: registration, reminders, calendar sharing
def rsvp_open(event):
    from django.utils import timezone
    today = timezone.localdate()
    return (event.registration and not event.cancelled_at and today <= event.starts_on
            and (event.rsvp_by is None or today <= event.rsvp_by))


def places_taken(event):
    from django.db.models import Sum
    from .models import EventRSVP
    rows = event.rsvps.filter(response=EventRSVP.GOING).aggregate(n=models_count(), g=Sum("guests"))
    return (rows["n"] or 0) + (rows["g"] or 0)


def models_count():
    from django.db.models import Count
    return Count("id")


def rsvp(*, membership, event, response, guests=0, note="", request=None):
    from .models import EventRSVP
    if not rsvp_open(event):
        raise EventError("Registration for this event is closed.")
    if response not in dict(EventRSVP.RESPONSES):
        raise EventError("Choose your answer.")
    try:
        guests = max(0, min(int(guests or 0), 10))
    except (TypeError, ValueError):
        guests = 0
    with transaction.atomic():
        mine = EventRSVP.objects.select_for_update().filter(event=event, user=membership.user).first()
        if response == EventRSVP.GOING and event.capacity:
            already = places_taken(event) - ((1 + mine.guests) if mine and mine.response == EventRSVP.GOING else 0)
            if already + 1 + guests > event.capacity:
                raise EventError(f"Sorry, only {max(0, event.capacity - already)} place(s) left.")
        EventRSVP.objects.update_or_create(event=event, user=membership.user, defaults={
            "school": event.school, "response": response, "guests": guests if response == EventRSVP.GOING else 0,
            "note": note.strip()[:200]})
    audit.record("events.rsvp", request=request, school=event.school, target=event,
                 summary=f"RSVP {response} for {event.title}")


def send_reminders(today=None):
    """Remind each event's audience N days before. Called by the scheduled job runner."""
    from django.utils import timezone
    from .models import Event
    today = today or timezone.localdate()
    sent = 0
    for e in Event.objects.filter(cancelled_at__isnull=True, reminded_at__isnull=True, remind_days_before__gt=0,
                                  starts_on__gte=today).select_related("school").prefetch_related("classes"):
        if (e.starts_on - today).days > e.remind_days_before:
            continue
        users = resolve_audience(e.school, "everyone" if e.audience == Event.EVERYONE else e.audience,
                                 [c.pk for c in e.classes.all()])
        when = e.starts_on.strftime("%a %d %b") + (f", {e.start_time:%H:%M}" if e.start_time else "")
        notify(users, school=e.school, category="events", title=f"Reminder: {e.title}", body=f"{when}. {e.location}"[:200],
               url=reverse("events:detail", args=[e.pk]), dedupe_key=f"event:{e.pk}:reminder")
        e.reminded_at = timezone.now()
        e.save(update_fields=["reminded_at"])
        sent += 1
    return sent


def calendar_token(membership, reset=False):
    import secrets
    from .models import CalendarFeed
    feed = CalendarFeed.objects.filter(school=membership.school, user=membership.user).first()
    if feed is None:
        feed = CalendarFeed.objects.create(school=membership.school, user=membership.user,
                                           token=secrets.token_urlsafe(24))
    elif reset:
        feed.token = secrets.token_urlsafe(24)
        feed.save(update_fields=["token", "updated_at"])
    return feed.token


def _ics_escape(t):
    return (t or "").replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def ics_for(membership):
    """iCalendar text of the events this person can see (60 days back, a year ahead)."""
    import datetime as dt
    from django.utils import timezone
    today = timezone.localdate()
    events = visible_events(membership, today - dt.timedelta(days=60), today + dt.timedelta(days=365))
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//TOKLAK PORTALS//Calendar//EN", "CALSCALE:GREGORIAN",
             f"X-WR-CALNAME:{_ics_escape(membership.school.name)}", "X-WR-TIMEZONE:Africa/Lagos"]
    stamp = timezone.now().strftime("%Y%m%dT%H%M%SZ")
    for e in events:
        lines += ["BEGIN:VEVENT", f"UID:toklak-event-{e.pk}@toklak", f"DTSTAMP:{stamp}",
                  f"SUMMARY:{_ics_escape(e.title)}"]
        if e.start_time:
            start = timezone.make_aware(dt.datetime.combine(e.starts_on, e.start_time))
            end_t = e.end_time or (dt.datetime.combine(e.starts_on, e.start_time) + dt.timedelta(hours=1)).time()
            end = timezone.make_aware(dt.datetime.combine(e.ends_on or e.starts_on, end_t))
            lines += [f"DTSTART:{start.astimezone(dt.timezone.utc):%Y%m%dT%H%M%SZ}",
                      f"DTEND:{end.astimezone(dt.timezone.utc):%Y%m%dT%H%M%SZ}"]
        else:
            lines += [f"DTSTART;VALUE=DATE:{e.starts_on:%Y%m%d}",
                      f"DTEND;VALUE=DATE:{(e.ends_on or e.starts_on) + dt.timedelta(days=1):%Y%m%d}"]
        if e.location:
            lines.append(f"LOCATION:{_ics_escape(e.location)}")
        if e.description:
            lines.append(f"DESCRIPTION:{_ics_escape(e.description[:1000])}")
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"
