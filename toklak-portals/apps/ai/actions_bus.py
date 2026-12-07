"""Omega and the school bus: who is on which bus now, start a trip, mark a child.

Same rules as the pages: reading needs transport.view, acting needs
transport.trips, and every change goes through apps/ops/buses.py after the
member presses Confirm. Children whose parents said no to Omega are never named."""
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from .actions import _one, check, go, pick, point, proposal, say
from .tools import ToolError, tool

STATUS_WORDS = {"boarded": "boarded (on the bus)", "dropped": "dropped off", "absent": "absent",
                "waiting": "back to waiting (undo)"}


def _hidden(m):
    from apps.safeguard.services import ai_opted_out_ids
    return ai_opted_out_ids(m.school)


def _find_route(m, text):
    from apps.ops.models import Route
    t = str(text or "").strip()
    qs = Route.objects.filter(school=m.school).select_related("vehicle")
    if not t:
        raise ToolError("Which route? Name the route (e.g. 'Route A').")
    exact = qs.filter(name__iexact=t)
    if exact.exists():
        return exact.first()
    return _one(qs.filter(Q(name__icontains=t) | Q(vehicle__name__icontains=t)), "route", t, lambda r: r.name)


@tool("bus_status", "School buses TODAY: each trip (route, morning/afternoon, running or closed), how many children "
      "are waiting, on the bus, dropped off or absent, and who is on each bus right now. Optional route name.",
      {"route": {"type": "string"}}, perm="transport.view", module="transport")
def bus_status(m, route=""):
    from apps.ops import buses
    from apps.ops.models import Trip, TripStop
    hidden = _hidden(m)
    qs = Trip.objects.filter(school=m.school, date=timezone.localdate()).select_related("route__vehicle")
    if route:
        qs = qs.filter(route=_find_route(m, route))
    out = []
    for t in qs.order_by("route__name", "kind"):
        c = buses.counts(t)
        on = [s for s in t.stops.filter(status=TripStop.BOARDED).select_related("student")]
        out.append({"trip": str(t), "bus": buses.bus_name(t.route), "status": t.get_status_display(),
                    "waiting": c["waiting"], "on_the_bus": c["boarded"], "dropped_off": c["dropped"],
                    "absent": c["absent"],
                    "on_the_bus_now": [s.student.full_name if s.student_id not in hidden else "(name hidden)"
                                       for s in on] if t.status == Trip.OPEN else [],
                    "closed_with_children_on_board": t.close_note if t.on_board_at_close else ""})
    if not out:
        return {"trips_today": [], "note": "No bus trips have been started today."}
    return {"trips_today": out}


@tool("start_trip", "Start today's morning or afternoon bus trip on a route (the user confirms first).",
      {"route": {"type": "string"}, "kind": {"type": "string", "enum": ["morning", "afternoon"]}},
      perm="transport.trips", module="transport", action=True, required=("route", "kind"))
def start_trip(m, route, kind):
    from apps.ops.models import TransportAssignment, Trip
    r = _find_route(m, route)
    if kind not in ("morning", "afternoon"):
        raise ToolError("kind must be morning or afternoon.")
    existing = Trip.objects.filter(route=r, date=timezone.localdate(), kind=kind).first()
    if existing is not None and existing.status == Trip.CLOSED:
        raise ToolError(f"Today's {kind} trip on {r.name} has already been closed.")
    if existing is not None:
        raise ToolError(f"Today's {kind} trip on {r.name} is already running. Use open_page with bus_trips to go "
                        "to it.")
    n = TransportAssignment.objects.filter(route=r, active=True).count()
    if not n:
        raise ToolError(f"No children are assigned to {r.name}.")
    return proposal({"route_id": r.pk, "kind": kind},
                    f"Start today's {kind} bus trip on {r.name}"
                    f"{f' ({r.vehicle.name})' if r.vehicle_id else ''} with {n} child{'ren' if n != 1 else ''}.",
                    [go(reverse("ops:bus_trips"), "Opening today's bus trips"),
                     pick("#route", r.pk, f"Choosing {r.name}"), check(f"input[name=kind][value={kind}]"),
                     point("form .btn-primary", "Ready to start")])


def run_start_trip(m, args, request=None):
    from apps.ops import buses
    from apps.ops.models import Route
    r = Route.objects.get(pk=args["route_id"], school=m.school)
    try:
        trip, _ = buses.start_trip(membership=m, route=r, kind=args["kind"], request=request)
    except buses.BusError as exc:
        raise ToolError(str(exc)) from exc
    return {"message": f"Trip started: {trip}.", "url": reverse("ops:trip", args=[trip.pk])}


@tool("mark_bus_child", "Mark a child on a bus trip that is running today as boarded, dropped off or absent (or "
      "'waiting' to undo a mistake). Parents are told. The user confirms first.",
      {"student": {"type": "string", "description": "name or admission number"},
       "status": {"type": "string", "enum": ["boarded", "dropped", "absent", "waiting"]},
       "kind": {"type": "string", "enum": ["", "morning", "afternoon"],
                "description": "which trip, if both are running"}},
      perm="transport.trips", module="transport", action=True, required=("student", "status"))
def mark_bus_child(m, student, status, kind=""):
    from apps.ops.models import Trip, TripStop
    if status not in STATUS_WORDS:
        raise ToolError("status must be boarded, dropped, absent or waiting.")
    t = str(student).strip()
    qs = TripStop.objects.filter(school=m.school, trip__date=timezone.localdate(), trip__status=Trip.OPEN) \
        .exclude(student_id__in=_hidden(m)).select_related("student", "trip__route")
    if kind:
        qs = qs.filter(trip__kind=kind)
    exact = qs.filter(student__admission_number__iexact=t)
    if not exact.exists():
        q = Q()
        for p in t.split():
            q &= Q(student__first_name__icontains=p) | Q(student__last_name__icontains=p)
        exact = qs.filter(q)
    stop = _one(exact.order_by("-trip__started_at"), "child on a running bus trip", t,
                lambda s: f"{s.student.full_name} ({s.trip})")
    if stop.status == status:
        raise ToolError(f"{stop.student.first_name} is already marked {stop.get_status_display().lower()}.")
    return proposal({"stop_id": stop.pk, "status": status},
                    f"Mark {stop.student.full_name} as {STATUS_WORDS[status]} on {stop.trip}. "
                    f"Their parents will be told." if status != "waiting" else
                    f"Undo {stop.student.full_name}'s mark on {stop.trip} (back to waiting).",
                    [go(reverse("ops:trip", args=[stop.trip_id]), "Opening the trip"),
                     point(f"#stop-{stop.pk}", f"{stop.student.first_name}: now {stop.get_status_display().lower()}"),
                     say("Ready to confirm")])


def run_mark_bus_child(m, args, request=None):
    from apps.ops import buses
    from apps.ops.models import TripStop
    stop = TripStop.objects.select_related("trip").get(pk=args["stop_id"], school=m.school)
    try:
        msg = buses.mark(membership=m, trip=stop.trip, stop=stop, status=args["status"], method="manual",
                         note="Marked through Omega", request=request)
    except buses.BusError as exc:
        raise ToolError(str(exc)) from exc
    return {"message": msg, "url": reverse("ops:trip", args=[stop.trip_id])}


RUNNERS = {"start_trip": run_start_trip, "mark_bus_child": run_mark_bus_child}
