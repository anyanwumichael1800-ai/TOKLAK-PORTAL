from django.urls import reverse
import calendar
import datetime

from django import forms
from django.contrib import messages
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.academics.models import SchoolClass
from apps.accounts.decorators import require_perm

from . import services
from .models import Event

DATE = forms.DateInput(attrs={"type": "date"})
TIME = forms.TimeInput(attrs={"type": "time"})


class EventForm(forms.ModelForm):
    notify_audience = forms.BooleanField(required=False, label="Notify the audience now")

    class Meta:
        model = Event
        fields = ["title", "category", "starts_on", "ends_on", "start_time", "end_time", "location", "audience",
                  "description", "remind_days_before", "registration", "capacity", "rsvp_by"]
        widgets = {"starts_on": DATE, "ends_on": DATE, "start_time": TIME, "end_time": TIME, "rsvp_by": DATE,
                   "description": forms.Textarea(attrs={"rows": 4})}


@require_perm("events.view")
def calendar_view(request):
    today = timezone.localdate()
    try:
        year, month = int(request.GET.get("y", today.year)), int(request.GET.get("m", today.month))
        first = datetime.date(year, month, 1)
    except ValueError as exc:
        raise Http404 from exc
    last = datetime.date(year, month, calendar.monthrange(year, month)[1])
    events = services.visible_events(request.membership, first, last)
    weeks = []
    for week in calendar.Calendar(firstweekday=0).monthdatescalendar(year, month):
        weeks.append([{"day": d, "in_month": d.month == month, "today": d == today,
                       "events": [e for e in events if e.starts_on <= d <= e.last_day]} for d in week])
    prev = (first - datetime.timedelta(days=1)).replace(day=1)
    nxt = last + datetime.timedelta(days=1)
    upcoming = services.visible_events(request.membership, today, today + datetime.timedelta(days=60))[:10]
    from .models import CalendarFeed
    feed = CalendarFeed.objects.filter(school=request.school, user=request.user).first()
    feed_url = request.build_absolute_uri(reverse("calendar_ics", args=[feed.token])) if feed else ""
    return render(request, "events/calendar.html", {"feed_url": feed_url,
                                                    "webcal": feed_url.replace("https://", "webcal://").replace(
                                                        "http://", "webcal://"),
        "weeks": weeks, "first": first, "prev": prev, "next": nxt, "upcoming": upcoming,
        "can_manage": request.membership.has_perm("events.manage"),
        "weekdays": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
    })


@require_perm("events.view")
def detail(request, pk):
    from .models import EventRSVP
    e = get_object_or_404(Event, pk=pk, school=request.school)
    if not services.visible(request.membership, e):
        raise Http404
    can_manage = request.membership.has_perm("events.manage")
    if request.method == "POST" and request.POST.get("action") == "rsvp":
        try:
            services.rsvp(membership=request.membership, event=e, response=request.POST.get("response", ""),
                          guests=request.POST.get("guests") or 0, note=request.POST.get("note", ""), request=request)
            messages.success(request, "Thanks, your answer is saved.")
        except services.EventError as exc:
            messages.error(request, str(exc))
        return redirect("events:detail", pk=pk)
    rsvps = e.rsvps.select_related("user") if e.registration else EventRSVP.objects.none()
    if can_manage and request.GET.get("export") == "csv":
        import csv

        from django.http import HttpResponse
        resp = HttpResponse(content_type="text/csv; charset=utf-8")
        resp["Content-Disposition"] = f'attachment; filename="event-{e.pk}-registrations.csv"'
        resp.write("\ufeff")
        w = csv.writer(resp)
        w.writerow(["Name", "Email", "Answer", "Extra people", "Note", "Updated"])
        for r in rsvps:
            w.writerow([r.user.full_name, r.user.email, r.get_response_display(), r.guests, r.note,
                        timezone.localtime(r.updated_at).strftime("%Y-%m-%d %H:%M")])
        return resp
    return render(request, "events/detail.html", {
        "e": e, "can_manage": can_manage, "rsvps": rsvps if can_manage else None,
        "mine": rsvps.filter(user=request.user).first() if e.registration else None,
        "places": services.places_taken(e) if e.registration else 0, "responses": EventRSVP.RESPONSES,
        "rsvp_open": services.rsvp_open(e)})


@require_perm("events.view")
def feed_link(request):
    """Create (or reset) this person's private calendar link."""
    if request.method == "POST":
        services.calendar_token(request.membership, reset=request.POST.get("reset") == "1")
        messages.success(request, "Your calendar link is ready. Add it to your phone's calendar below.")
    return redirect(reverse("events:calendar") + "#sync")


def ics(request, token):
    """The calendar feed itself (no sign-in: the long random token is the key)."""
    from .models import CalendarFeed
    feed = CalendarFeed.objects.select_related("user", "school").filter(token=token).first()
    if feed is None:
        raise Http404
    from apps.accounts.models import Membership
    m = Membership.objects.filter(user=feed.user, school=feed.school, status=Membership.ACTIVE).first()
    if m is None or not feed.user.is_active:
        raise Http404
    from django.http import HttpResponse
    return HttpResponse(services.ics_for(m), content_type="text/calendar; charset=utf-8")


@require_perm("events.manage")
def edit(request, pk=None):
    e = get_object_or_404(Event, pk=pk, school=request.school) if pk else None
    form = EventForm(request.POST or None, instance=e, initial={"starts_on": request.GET.get("d")} if not e else None)
    classes = SchoolClass.objects.filter(school=request.school, is_active=True)
    chosen = [int(x) for x in request.POST.getlist("classes") if x.isdigit()] if request.method == "POST" else (
        list(e.classes.values_list("pk", flat=True)) if e else [])
    if request.method == "POST" and form.is_valid():
        try:
            ev = services.save_event(membership=request.membership, data=form.cleaned_data,
                                     classes=list(classes.filter(pk__in=chosen)), instance=e,
                                     notify_audience=form.cleaned_data["notify_audience"], request=request)
        except services.EventError as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, "Event saved.")
            return redirect("events:detail", pk=ev.pk)
    return render(request, "events/form.html", {"form": form, "e": e, "classes": classes, "chosen": chosen})


@require_perm("events.manage")
@require_POST
def cancel(request, pk):
    e = get_object_or_404(Event, pk=pk, school=request.school)
    services.cancel_event(membership=request.membership, event=e, request=request)
    messages.success(request, "Event cancelled.")
    return redirect("events:calendar")
