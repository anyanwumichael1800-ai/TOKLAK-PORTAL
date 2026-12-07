"""Bus trips (drivers/escorts), the school's trip history, and the parent's bus pass."""
import datetime

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.accounts.decorators import school_required

from . import buses
from .models import Route, TransportAssignment, Trip, TripStop


def _module():
    from apps.navigation.registry import MODULES_BY_SLUG
    return MODULES_BY_SLUG["transport"]


def _runner(request):
    if not buses.can_run(request.membership):
        raise PermissionDenied


def _trip(request, pk):
    if not buses.can_view(request.membership):
        raise PermissionDenied
    return get_object_or_404(Trip.objects.select_related("route__vehicle", "started_by", "closed_by"),
                             pk=pk, school=request.school)


# ---------------------------------------------------------------- driver: today's trips

@school_required
def trips_today(request):
    _runner(request)
    m = request.membership
    if request.method == "POST":
        try:
            route = buses.route_for(m, request.POST.get("route") or 0)
            trip, created = buses.start_trip(membership=m, route=route, kind=request.POST.get("kind", ""),
                                             request=request)
        except buses.BusError as exc:
            messages.error(request, str(exc))
            return redirect("ops:bus_trips")
        if created:
            messages.success(request, f"Trip started: {trip}.")
        else:
            messages.info(request, "That trip is already running. Carry on below.")
        return redirect("ops:trip", pk=trip.pk)
    routes = list(Route.objects.filter(school=request.school).select_related("vehicle").order_by("name"))
    riders = {}
    for rid in TransportAssignment.objects.filter(school=request.school, active=True).values_list("route_id",
                                                                                                    flat=True):
        riders[rid] = riders.get(rid, 0) + 1
    today = buses.today_panel(request.school)
    return render(request, "ops/bus_trips.html", {
        "mod": _module(), "routes": [{"r": r, "riders": riders.get(r.pk, 0)} for r in routes],
        "today": today, "kinds": Trip.KINDS, "default_kind": buses.default_kind(),
        "open_trips": [t for t in today if t["trip"].status == Trip.OPEN],
        "manager": m.has_perm("transport.manage")})


# ---------------------------------------------------------------- driver: one trip

@school_required
def trip(request, pk):
    t = _trip(request, pk)
    if t.status == Trip.OPEN:
        buses._ensure_stops(t)
    stops = list(t.stops.select_related("student", "recorded_by"))
    c = buses.counts(t)
    return render(request, "ops/bus_trip.html", {
        "mod": _module(), "t": t, "stops": stops, "c": c, "can_run": buses.can_run(request.membership),
        "is_open": t.status == Trip.OPEN, "scan_word": "boarded" if t.is_morning else "dropped off",
        "on_board": [s for s in stops if s.status == TripStop.BOARDED]})


@school_required
@require_POST
def trip_mark(request, pk, stop_pk):
    _runner(request)
    t = _trip(request, pk)
    stop = get_object_or_404(TripStop, pk=stop_pk, trip=t, school=request.school)
    try:
        msg = buses.mark(membership=request.membership, trip=t, stop=stop, status=request.POST.get("status", ""),
                         request=request)
    except buses.BusError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, msg)
    return redirect(reverse("ops:trip", args=[t.pk]) + f"#stop-{stop.pk}")


@school_required
@require_POST
def trip_scan(request, pk):
    """Step 1 (no `confirm`): show which children the pass would mark. Step 2 (`confirm`): mark the ticked ones."""
    _runner(request)
    t = _trip(request, pk)
    m = request.membership
    code = request.POST.get("code", "")
    try:
        if request.POST.get("confirm"):
            done, skipped, action = buses.confirm_scan(membership=m, trip=t, code=code,
                                                       student_ids=request.POST.getlist("student"), request=request)
            word = "on the bus" if action == TripStop.BOARDED else "dropped off"
            if done:
                messages.success(request, f"{', '.join(done)} marked {word}. Parents have been told.")
            if skipped:
                messages.info(request, "Not changed: " + "; ".join(skipped) + ".")
            return redirect("ops:trip", pk=t.pk)
        preview = buses.preview_scan(membership=m, trip=t, code=code)
    except buses.BusError as exc:
        messages.error(request, str(exc))
        return redirect("ops:trip", pk=t.pk)
    return render(request, "ops/bus_scan.html", {"mod": _module(), "t": t, "p": preview, "code": code,
                                                 "word": "boarded" if t.is_morning else "dropped off"})


@school_required
def trip_close(request, pk):
    _runner(request)
    t = _trip(request, pk)
    if request.method == "POST":
        try:
            t, still = buses.close_trip(membership=request.membership, trip=t, request=request)
        except buses.BusError as exc:
            messages.error(request, str(exc))
        else:
            if still:
                messages.error(request, f"Trip closed with {len(still)} child{'ren' if len(still) != 1 else ''} "
                                        "still marked on board. The transport manager has been alerted.")
            else:
                messages.success(request, "Trip closed. Every child is accounted for.")
        return redirect("ops:trip", pk=t.pk)
    if t.status != Trip.OPEN:
        return redirect("ops:trip", pk=t.pk)
    return render(request, "ops/bus_close.html", {"mod": _module(), "t": t, "on_board": buses.on_board(t),
                                                  "waiting": t.stops.filter(status=TripStop.WAITING).count()})


# ---------------------------------------------------------------- school: history

@school_required
def trip_history(request):
    m = request.membership
    if not buses.can_view(m):
        raise PermissionDenied
    qs = Trip.objects.filter(school=request.school).select_related("route__vehicle", "started_by", "closed_by")
    routes = Route.objects.filter(school=request.school).order_by("name")
    route = request.GET.get("route", "")
    if route.isdigit():
        qs = qs.filter(route_id=int(route))
    dates = {}
    for key in ("from", "to"):
        try:
            dates[key] = datetime.date.fromisoformat(request.GET.get(key, ""))
        except ValueError:
            dates[key] = None
    if dates["from"]:
        qs = qs.filter(date__gte=dates["from"])
    if dates["to"]:
        qs = qs.filter(date__lte=dates["to"])
    if request.GET.get("flagged"):
        qs = qs.filter(on_board_at_close__gt=0)
    page = Paginator(qs, 40).get_page(request.GET.get("page"))
    rows = [{"t": t, "c": buses.counts(t)} for t in page]
    query = request.GET.copy()
    query.pop("page", None)
    return render(request, "ops/bus_history.html", {
        "mod": _module(), "rows": rows, "page": page, "routes": routes, "route": route,
        "from": request.GET.get("from", ""), "to": request.GET.get("to", ""),
        "flagged": bool(request.GET.get("flagged")), "query": query.urlencode()})


# ---------------------------------------------------------------- parent: my bus pass

@school_required
def my_pass(request):
    from apps.billing.services import entitled
    from apps.familylink.access import guardian_record, visible_children
    g = guardian_record(request.user, request.school)
    if g is None:
        raise PermissionDenied
    ctx = {"guardian": g, "entitled": entitled(request.school, "transport")}
    if not g.is_verified or not ctx["entitled"]:
        return render(request, "ops/bus_pass.html", ctx)
    if request.method == "POST":
        try:
            buses.rotate_pass(user=request.user, school=request.school, request=request)
        except buses.BusError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, "Done. You have a new bus pass code. The old QR code and short code no "
                                      "longer work, so show the bus staff this new one.")
        return redirect("familylink:bus_pass")
    p = buses.pass_for(request.user, request.school)
    mine = set(visible_children(request.user, request.school).values_list("pk", flat=True))
    covered = [s for s in buses.pass_children(p) if s.pk in mine] if p else []
    assigned = {a.student_id: a for a in TransportAssignment.objects.filter(
        school=request.school, active=True, student__in=covered).select_related("route__vehicle")}
    events = buses.child_events_today([s.pk for s in covered])
    children = [{"s": s, "a": assigned.get(s.pk), "events": events.get(s.pk, [])} for s in covered]
    not_covered = [s for s in visible_children(request.user, request.school) if s.pk not in {c.pk for c in covered}]
    ctx.update({"p": p, "children": children, "riders": [c for c in children if c["a"]],
                "not_covered": not_covered, "qr": buses.qr_svg(p) if p else "",
                "now": timezone.localtime()})
    return render(request, "ops/bus_pass.html", ctx)
