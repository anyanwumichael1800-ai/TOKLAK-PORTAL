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
                  "description"]
        widgets = {"starts_on": DATE, "ends_on": DATE, "start_time": TIME, "end_time": TIME,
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
    return render(request, "events/calendar.html", {
        "weeks": weeks, "first": first, "prev": prev, "next": nxt, "upcoming": upcoming,
        "can_manage": request.membership.has_perm("events.manage"),
        "weekdays": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
    })


@require_perm("events.view")
def detail(request, pk):
    e = get_object_or_404(Event, pk=pk, school=request.school)
    if not services.visible(request.membership, e):
        raise Http404
    return render(request, "events/detail.html", {"e": e, "can_manage": request.membership.has_perm("events.manage")})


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
