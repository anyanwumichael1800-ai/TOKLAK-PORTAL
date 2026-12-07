"""School bus trips and family bus passes.

Rules
-----
* A trip is one run of a route on one day: MORNING (home → school) or AFTERNOON
  (school → home). Only members with `transport.trips` start, run and close trips.
* Each family has ONE bus pass (QR code + 8-character short code). It covers the
  children of every verified guardian in the FamilyLink family, through ACTIVE
  links. A child is left off the pass when ANY guardian in the family is
  custody-restricted from that child, so a blocked guardian can never use the
  shared pass for them. A parent with no family record gets their own pass for
  their own linked children. Coverage is worked out live on every scan.
* Scanning a pass (or typing its short code) on a MORNING trip marks the
  family's children on THIS route as boarded; on an AFTERNOON trip, as dropped
  off. The driver sees who will be marked and can untick a child first.
* Wrong codes are rate-limited per driver, like the gate pickup codes.
* Every change is audited; guardians allowed to get notices are told at once
  (category "transport": in-app, plus WhatsApp/SMS/push/email by preference).
* Closing a trip with children still on board is recorded and the transport
  managers are alerted.
"""
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone

from apps.core import audit
from apps.notifications.services import guardian_users, members_with_perm, notify

from .models import PASS_ALPHABET, FamilyTransportPass, Route, TransportAssignment, Trip, TripStop, _pass_token, \
    _short_code

QR_PREFIX = "TOKLAK-BUS:"
FAIL_LIMIT, FAIL_WINDOW = 10, 600       # wrong codes per driver per 10 minutes
TOTAL_LIMIT, TOTAL_WINDOW = 120, 600    # any code checks per driver per 10 minutes


class BusError(Exception):
    pass


def can_run(m):
    return m is not None and m.has_perm("transport.trips")


def can_view(m):
    return m is not None and (m.has_perm("transport.view") or m.has_perm("transport.trips"))


def _need_runner(m, trip=None):
    if not can_run(m):
        raise BusError("Only bus drivers, escorts and transport staff can do that.")
    if trip is not None and trip.school_id != m.school_id:
        raise BusError("Unknown trip.")


def clock(dt):
    """7:05am / 3:42pm in the school's local time."""
    t = timezone.localtime(dt)
    return f"{t.hour % 12 or 12}:{t.minute:02d}{'am' if t.hour < 12 else 'pm'}"


def bus_name(route):
    return route.vehicle.name if route.vehicle_id else "the school bus"


def cap(text):
    return text[:1].upper() + text[1:]


def default_kind():
    return Trip.MORNING if timezone.localtime().hour < 12 else Trip.AFTERNOON


# ================================================================ passes

def _guardian_for(user, school):
    from apps.familylink.access import guardian_record
    g = guardian_record(user, school)
    return g if g is not None and g.is_verified else None


def pass_children(p):
    """Active students this pass covers (see module docstring for the rule)."""
    from apps.familylink.models import Guardian, GuardianRelationship
    from apps.students.models import Student
    if not p.active:
        return Student.objects.none()
    if p.family_id:
        family_guardians = Guardian.objects.filter(school=p.school_id, family_id=p.family_id)
    else:
        family_guardians = Guardian.objects.filter(school=p.school_id, pk=p.guardian_id)
    links = GuardianRelationship.objects.filter(school=p.school_id, guardian__in=family_guardians,
                                                status=GuardianRelationship.ACTIVE)
    blocked = set(links.filter(custody_restricted=True).values_list("student_id", flat=True))
    ok = set(links.filter(custody_restricted=False, guardian__verification_status=Guardian.VERIFIED)
             .values_list("student_id", flat=True))
    return Student.objects.filter(school=p.school_id, pk__in=ok - blocked, status=Student.ACTIVE) \
        .order_by("first_name", "last_name")


def pass_for(user, school, create=True):
    """The signed-in parent's bus pass (their family's, or their own if they have no
    family record). None if they aren't a verified guardian here."""
    g = _guardian_for(user, school)
    if g is None:
        return None
    if g.family_id:
        lookup = {"family_id": g.family_id}
    else:
        lookup = {"guardian": g, "family__isnull": True}
    p = FamilyTransportPass.objects.filter(school=school, active=True, **lookup).first()
    if p is None and create:
        data = {"family_id": g.family_id} if g.family_id else {"guardian": g}
        try:
            with transaction.atomic():
                p = FamilyTransportPass.objects.create(school=school, **data)
        except IntegrityError:  # created at the same moment by another guardian of the family
            p = FamilyTransportPass.objects.filter(school=school, active=True, **lookup).first()
        else:
            audit.record("transport.pass_created", actor=user, school=school, target=p,
                         summary=f"Bus pass created for {g.family or g.full_name}")
    return p


@transaction.atomic
def rotate_pass(*, user, school, request=None):
    """Give the family a new QR code and short code. The old ones stop working at once."""
    p = pass_for(user, school, create=False)
    if p is None:
        raise BusError("You don't have a bus pass yet.")
    p = FamilyTransportPass.objects.select_for_update().get(pk=p.pk)
    p.token, p.short_code, p.rotated_at = _pass_token(), _short_code(), timezone.now()
    p.save(update_fields=["token", "short_code", "rotated_at", "updated_at"])
    audit.record("transport.pass_rotated", request=request, actor=user, school=school, target=p,
                 summary="Bus pass replaced with a new code; the old QR code and short code no longer work")
    return p


def qr_payload(p):
    return QR_PREFIX + p.token


def qr_svg(p):
    import segno
    return segno.make(qr_payload(p), error="m").svg_inline(scale=6, dark="#0B1220", light="#FFFFFF", border=3)


def _normal_code(text):
    return "".join(ch for ch in str(text or "").upper() if ch.isalnum())[:8]


def _throttle_key(m, kind):
    return f"buscode:{kind}:{m.school_id}:{m.user_id}"


def find_pass(m, code):
    """Look up a scanned QR payload or a typed short code for this driver's school.
    Returns (pass, method). Raises BusError for anything wrong; wrong codes count
    towards a per-driver limit."""
    _need_runner(m)
    if cache.get(_throttle_key(m, "fail"), 0) >= FAIL_LIMIT:
        raise BusError("Too many wrong codes. Wait 10 minutes, or mark the children by hand.")
    total = cache.get(_throttle_key(m, "all"), 0)
    if total >= TOTAL_LIMIT:
        raise BusError("Too many code checks in a short time. Wait a few minutes.")
    cache.set(_throttle_key(m, "all"), total + 1, TOTAL_WINDOW)
    raw = str(code or "").strip()
    p = None
    if raw.upper().startswith(QR_PREFIX):
        token, method = raw[len(QR_PREFIX):].strip(), "scan"
        if token:
            p = FamilyTransportPass.objects.filter(token=token).first()
    else:
        short, method = _normal_code(raw), "code"
        if len(short) == 8 and all(ch in PASS_ALPHABET for ch in short):
            p = FamilyTransportPass.objects.filter(short_code=short).first()
    if p is None or not p.active or p.school_id != m.school_id:
        key = _throttle_key(m, "fail")
        cache.set(key, cache.get(key, 0) + 1, FAIL_WINDOW)
        raise BusError("That pass isn't valid. It may be an old code (the parent got a new one), from another "
                       "school, or mistyped.")
    return p, method


# ================================================================ trips

def _ensure_stops(trip):
    """Every child actively assigned to the route has a stop on an open trip (also
    picks up children added to the route after the trip started)."""
    from apps.students.models import Student
    if trip.status != Trip.OPEN:
        return
    have = set(trip.stops.values_list("student_id", flat=True))
    new = [TripStop(school_id=trip.school_id, trip=trip, student_id=a.student_id, location=a.pickup_point)
           for a in TransportAssignment.objects.filter(route=trip.route, active=True,
                                                       student__status=Student.ACTIVE)
           if a.student_id not in have]
    if new:
        TripStop.objects.bulk_create(new, ignore_conflicts=True)


def route_for(m, route_id):
    r = Route.objects.select_related("vehicle").filter(pk=route_id, school=m.school).first()
    if r is None:
        raise BusError("Choose a route.")
    return r


@transaction.atomic
def start_trip(*, membership, route, kind, request=None):
    m = membership
    _need_runner(m)
    if route.school_id != m.school_id:
        raise BusError("Unknown route.")
    if kind not in (Trip.MORNING, Trip.AFTERNOON):
        raise BusError("Choose morning or afternoon.")
    today = timezone.localdate()
    trip = Trip.objects.select_for_update().filter(route=route, date=today, kind=kind).first()
    if trip is not None:
        if trip.status == Trip.CLOSED:
            raise BusError(f"Today's {kind} trip on {route.name} has already been closed.")
        _ensure_stops(trip)
        return trip, False
    if not TransportAssignment.objects.filter(route=route, active=True).exists():
        raise BusError(f"No children are assigned to {route.name}. Assign them under Transport → Student "
                       "assignments first.")
    trip = Trip.objects.create(school=m.school, route=route, date=today, kind=kind, started_by=m.user,
                               started_at=timezone.now())
    _ensure_stops(trip)
    audit.record("transport.trip_started", request=request, school=m.school, target=trip,
                 summary=f"Started {trip} ({trip.stops.count()} children)")
    return trip, True


def _notify(stop, trip):
    s = stop.student
    route = trip.route
    if stop.status == TripStop.BOARDED:
        title = f"{s.first_name} boarded {bus_name(route)} ({route.name}) at {clock(stop.boarded_at)}"
        body = f"{'Picked up at ' + stop.location + '. ' if stop.location and trip.is_morning else ''}" \
               f"{'On the way to school.' if trip.is_morning else 'On the way home.'}"
    elif stop.status == TripStop.DROPPED:
        where = stop.location if trip.kind == Trip.AFTERNOON and stop.location else \
            ("school" if trip.is_morning else "home")
        title = f"{s.first_name} was dropped off at {where} at {clock(stop.dropped_at)}"
        body = f"{cap(bus_name(route))} ({route.name})."
    elif stop.status == TripStop.ABSENT:
        title = f"{s.first_name} was marked absent from the {trip.kind} bus"
        body = f"{route.name}. If this is wrong, please contact the school."
    else:
        return 0
    return notify(guardian_users([s]), school=trip.school, category="transport", title=title, body=body,
                  url=reverse("familylink:bus_pass"), dedupe_key=f"bus:{stop.pk}:{stop.status}")


MARKS = {"boarded", "dropped", "absent", "waiting"}


@transaction.atomic
def mark(*, membership, trip, stop, status, method="manual", note="", request=None):
    """Move one child along. Returns a short message for the driver."""
    m = membership
    _need_runner(m, trip)
    trip = Trip.objects.select_for_update().get(pk=trip.pk)
    stop = TripStop.objects.select_for_update().select_related("student").get(pk=stop.pk)
    if stop.trip_id != trip.pk:
        raise BusError("That child isn't on this trip.")
    if trip.status != Trip.OPEN:
        raise BusError("This trip is closed.")
    if status not in MARKS:
        raise BusError("Unknown status.")
    if method not in dict(TripStop.METHODS):
        method = "manual"
    name, now, old = stop.student.first_name, timezone.now(), stop.status
    if status == old:
        raise BusError(f"{name} is already marked {stop.get_status_display().lower()}.")
    if status == TripStop.BOARDED:
        if old == TripStop.DROPPED:
            raise BusError(f"{name} has already been dropped off.")
        stop.boarded_at = now
        msg = f"{name} is on the bus."
    elif status == TripStop.DROPPED:
        if old == TripStop.ABSENT:
            raise BusError(f"{name} is marked absent. Mark them boarded first if they're on the bus.")
        if old == TripStop.WAITING:
            note = note or "Dropped off without a boarding record"
        stop.dropped_at = now
        msg = f"{name} has been dropped off."
    elif status == TripStop.ABSENT:
        if old != TripStop.WAITING:
            raise BusError(f"{name} is already {'on the bus' if old == TripStop.BOARDED else 'dropped off'}. "
                           "Use Undo if that was a mistake.")
        msg = f"{name} is marked absent."
    else:  # waiting = undo a mistake
        stop.boarded_at = stop.dropped_at = None
        note = note or f"Undone (was {stop.get_status_display().lower()})"
        msg = f"{name} is back to waiting."
    stop.status, stop.method, stop.recorded_by = status, method, m.user
    stop.note = note[:200]
    stop.save(update_fields=["status", "boarded_at", "dropped_at", "method", "recorded_by", "note", "updated_at"])
    audit.record(f"transport.child_{status}", request=request, school=m.school, target=stop,
                 summary=f"{trip}: {stop.student.full_name} {old} → {status} ({method})"
                         f"{f' — {stop.note}' if stop.note else ''}")
    _notify(stop, trip)
    return msg


def scan_action(trip):
    return TripStop.BOARDED if trip.is_morning else TripStop.DROPPED


def preview_scan(*, membership, trip, code):
    """What a scan/typed code would do on this trip, without changing anything."""
    m = membership
    _need_runner(m, trip)
    if trip.status != Trip.OPEN:
        raise BusError("This trip is closed.")
    p, method = find_pass(m, code)
    _ensure_stops(trip)
    kids = list(pass_children(p))
    stops = {s.student_id: s for s in trip.stops.select_related("student").filter(student__in=kids)}
    action = scan_action(trip)
    rows, others = [], []
    for k in kids:
        s = stops.get(k.pk)
        if s is None:
            others.append(k.first_name)
            continue
        ok, why = True, ""
        if s.status == action:
            ok, why = False, "already " + ("on the bus" if action == TripStop.BOARDED else "dropped off")
        elif action == TripStop.BOARDED and s.status == TripStop.DROPPED:
            ok, why = False, "already dropped off"
        elif action == TripStop.DROPPED and s.status == TripStop.ABSENT:
            ok, why = False, "marked absent"
        rows.append({"stop": s, "ok": ok, "why": why,
                     "warn": action == TripStop.DROPPED and s.status == TripStop.WAITING})
    return {"pass": p, "method": method, "rows": rows, "others": others, "action": action,
            "any_ok": any(r["ok"] for r in rows),
            "family": p.family.name if p.family_id else (p.guardian.full_name if p.guardian_id else "")}


@transaction.atomic
def confirm_scan(*, membership, trip, code, student_ids, request=None):
    """Mark the ticked children. The pass is checked again and only children it covers
    who are on THIS trip can be marked."""
    m = membership
    preview = preview_scan(membership=m, trip=trip, code=code)
    wanted = {int(x) for x in student_ids if str(x).isdigit()}
    done, skipped = [], []
    for r in preview["rows"]:
        s = r["stop"]
        if s.student_id not in wanted:
            continue
        if not r["ok"]:
            skipped.append(f"{s.student.first_name} ({r['why']})")
            continue
        mark(membership=m, trip=trip, stop=s, status=preview["action"], method=preview["method"], request=request)
        done.append(s.student.first_name)
    if not done and not skipped:
        raise BusError("No children were ticked, so nothing was marked.")
    return done, skipped, preview["action"]


def on_board(trip):
    return list(trip.stops.filter(status=TripStop.BOARDED).select_related("student"))


@transaction.atomic
def close_trip(*, membership, trip, request=None):
    m = membership
    _need_runner(m, trip)
    trip = Trip.objects.select_for_update().select_related("route").get(pk=trip.pk)
    if trip.status != Trip.OPEN:
        raise BusError("This trip is already closed.")
    still = on_board(trip)
    trip.status, trip.closed_at, trip.closed_by = Trip.CLOSED, timezone.now(), m.user
    trip.on_board_at_close = len(still)
    names = ", ".join(s.student.full_name for s in still)
    trip.close_note = (f"Closed with {len(still)} still on board: {names}" if still else "")[:500]
    trip.save(update_fields=["status", "closed_at", "closed_by", "on_board_at_close", "close_note", "updated_at"])
    audit.record("transport.trip_closed", request=request, school=m.school, target=trip,
                 summary=f"Closed {trip}" + (f" — WARNING {len(still)} child(ren) still on board: {names}"[:300]
                                             if still else ""))
    if still:
        managers = [u for u in members_with_perm(m.school, "transport.manage") if u.pk != m.user_id]
        notify(managers, school=m.school, category="transport",
               title=f"Check the bus: {len(still)} child{'ren' if len(still) != 1 else ''} not dropped off on "
                     f"{trip.route.name}",
               body=f"{trip} was closed by {m.user.full_name or m.user.email} with {names} still marked on board.",
               url=reverse("ops:trip", args=[trip.pk]), dedupe_key=f"busclose:{trip.pk}")
    return trip, still


# ================================================================ views of the day

def counts(trip):
    c = {k: 0 for k, _ in TripStop.STATUSES}
    for st in trip.stops.values_list("status", flat=True):
        c[st] += 1
    c["total"] = sum(c.values())
    return c


def today_panel(school):
    today = timezone.localdate()
    trips = list(Trip.objects.filter(school=school, date=today).select_related("route__vehicle", "started_by")
                 .order_by("route__name", "kind"))
    out = []
    for t in trips:
        out.append({"trip": t, "c": counts(t),
                    "on_board": on_board(t) if t.status == Trip.OPEN else [],
                    "left_on": t.close_note if t.on_board_at_close else ""})
    return out


def child_events_today(student_ids):
    """student_id → [plain-English lines about today's bus trips], oldest first."""
    today = timezone.localdate()
    out = {sid: [] for sid in student_ids}
    stops = TripStop.objects.filter(student_id__in=student_ids, trip__date=today) \
        .select_related("trip__route__vehicle").order_by("trip__started_at")
    for s in stops:
        t = s.trip
        bus = cap(bus_name(t.route))
        lines = out.setdefault(s.student_id, [])
        if s.boarded_at:
            lines.append(("ok", f"Boarded {bus} ({t.route.name}) at {clock(s.boarded_at)}"))
        if s.status == TripStop.DROPPED and s.dropped_at:
            where = s.location if not t.is_morning and s.location else ("school" if t.is_morning else "home")
            lines.append(("ok", f"Dropped off at {where} at {clock(s.dropped_at)}"))
        elif s.status == TripStop.ABSENT:
            lines.append(("warn", f"Marked absent from the {t.kind} bus"))
        elif s.status == TripStop.WAITING and t.status == Trip.OPEN:
            lines.append(("", f"Waiting for the {t.kind} bus ({t.route.name})"))
        elif s.status == TripStop.BOARDED and t.status == Trip.OPEN:
            lines.append(("info", "On the bus now"))
    return out
