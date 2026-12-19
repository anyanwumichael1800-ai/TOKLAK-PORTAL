"""A small declarative framework for the Phase H operations modules.

Each module (library, hr, …) has sections (books, loans, …). A section says
which model it lists, which fields its "add" form has, who may see and add
records, how non-managers are scoped (e.g. "only my own requests"), and which
row actions exist. Permissions are always `<module>.view` / `<module>.manage`,
checked server-side in views.py; actions re-check in services.py.
"""
import datetime
from dataclasses import dataclass, field

from django.conf import settings
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html

from apps.core.templatetags.money import naira

from . import models as M
from . import services as S

VIEW, MANAGE, STAFF = "view", "manage", "staff"


@dataclass
class Action:
    name: str
    label: str
    fn: object                      # fn(membership, obj, note) -> message
    who: str = MANAGE               # MANAGE or "owner"
    when: object = lambda o: True   # shown/allowed only if when(obj)
    note: str = ""                  # if set, a text box with this placeholder is required
    danger: bool = False


@dataclass
class Section:
    key: str
    title: str
    model: object
    fields: tuple
    columns: tuple                  # ((label, fn(obj) -> str|html), ...)
    see: str = VIEW                 # VIEW: anyone with module.view; MANAGE: managers only
    add: str = MANAGE               # MANAGE / VIEW / STAFF
    scope: object = None            # fn(membership, qs) -> qs for non-managers (None = see all)
    owner_field: str = ""           # set to the user on create; also used for "owner" actions
    on_create: object = None        # fn(membership, obj) -> obj (validate/fill; may raise OpsError)
    actions: tuple = ()
    help: str = ""
    add_label: str = "Add"
    select_related: tuple = ()
    labels: dict = field(default_factory=dict)
    editable: bool = True           # managers may correct records (audited)


def _who(u):
    return (u.full_name or u.email) if u else "—"


def _d(d):
    return d.strftime("%d %b %Y") if d else "—"


def _dt(d):
    return timezone.localtime(d).strftime("%d %b %Y %H:%M") if d else "—"


def _badge(text, kind=""):
    return format_html('<span class="badge {}">{}</span>', f"badge-{kind}" if kind else "", text)


def _status(o):
    kinds = {"pending": "warn", "submitted": "warn", "open": "warn", "in_review": "info", "in_progress": "info",
             "approved": "ok", "resolved": "ok", "done": "ok", "received": "ok", "ordered": "info",
             "rejected": "bad", "cancelled": "", "closed": ""}
    return _badge(o.status.replace("_", " ").capitalize(), kinds.get(o.status, ""))


def _student(o):
    return f"{o.student.full_name} ({o.student.admission_number})" if o.student_id else "—"


def own(field_name):
    return lambda m, qs: qs.filter(**{field_name: m.user})


def fine_per_day():
    return int(getattr(settings, "LIBRARY_FINE_PER_DAY_KOBO", 5000))


# ================================================================ module definitions

MODULE_SECTIONS = {
    "library": [
        Section("books", "Catalogue", M.Book, ("title", "author", "isbn", "category", "shelf", "copies"),
                (("Title", lambda o: o.title), ("Author", lambda o: o.author), ("Category", lambda o: o.category),
                 ("Shelf", lambda o: o.shelf), ("Available", lambda o: f"{o.available} of {o.copies}")),
                add_label="Add book"),
        Section("loans", "Loans & returns", M.Loan, ("book", "student", "borrower", "due_on"),
                (("Book", lambda o: o.book.title), ("Borrower", lambda o: _student(o) if o.student_id else _who(o.borrower)),
                 ("Borrowed", lambda o: _d(o.borrowed_on)),
                 ("Due", lambda o: format_html("{} {}", _d(o.due_on), _badge("Overdue", "bad"))
                  if not o.returned_on and o.due_on < timezone.localdate() else _d(o.due_on)),
                 ("Returned", lambda o: _d(o.returned_on)),
                 ("Fine", lambda o: (naira(o.fine_kobo) + (" (paid)" if o.fine_paid else "")) if o.fine_kobo else "")),
                see=MANAGE, on_create=S.new_loan, select_related=("book", "student", "borrower"),
                actions=(Action("return", "Mark returned", S.return_book, when=lambda o: not o.returned_on),
                         Action("fine_paid", "Fine paid", S.fine_paid,
                                when=lambda o: o.fine_kobo and not o.fine_paid)),
                help="Due date defaults to 14 days. Overdue fines are worked out automatically on return.",
                add_label="Lend a book", labels={"due_on": "Due back (optional)"}),
    ],
    "transport": [
        Section("routes", "Routes", M.Route, ("name", "vehicle", "stops", "morning_departure"),
                (("Route", lambda o: o.name), ("Vehicle", lambda o: str(o.vehicle) if o.vehicle else "—"),
                 ("Departs", lambda o: o.morning_departure.strftime("%H:%M") if o.morning_departure else "—"),
                 ("Stops", lambda o: " → ".join(s.strip() for s in o.stops.splitlines() if s.strip())),
                 ("Students", lambda o: o.assignments.filter(active=True).count()),
                 ("Map", lambda o: format_html('<a href="{}">Map</a>', reverse("ops:route_map", args=[o.pk]))
                  if o.stops.strip() else "")),
                select_related=("vehicle",), add_label="Add route"),
        Section("vehicles", "Vehicles & drivers", M.Vehicle,
                ("name", "plate_number", "capacity", "driver_name", "driver_phone"),
                (("Vehicle", lambda o: o.name), ("Plate", lambda o: o.plate_number), ("Seats", lambda o: o.capacity),
                 ("Driver", lambda o: f"{o.driver_name} {o.driver_phone}".strip() or "—")),
                see=MANAGE, add_label="Add vehicle"),
        Section("riders", "Student assignments", M.TransportAssignment, ("student", "route", "pickup_point"),
                (("Student", _student), ("Route", lambda o: o.route.name), ("Pickup", lambda o: o.pickup_point),
                 ("Status", lambda o: _badge("Active", "ok") if o.active else _badge("Ended"))),
                see=MANAGE, on_create=S.new_rider, select_related=("student", "route"),
                actions=(Action("end", "End", S.end_rider, when=lambda o: o.active),), add_label="Assign student"),
    ],
    "boarding": [
        Section("rooms", "Houses & rooms", M.Room, ("house", "name", "beds"),
                (("House", lambda o: o.house.name), ("Room", lambda o: o.name),
                 ("Beds", lambda o: f"{o.occupied} of {o.beds} used")),
                see=MANAGE, select_related=("house",), add_label="Add room"),
        Section("houses", "Houses", M.House, ("name", "gender", "housemaster"),
                (("House", lambda o: o.name), ("For", lambda o: o.get_gender_display()),
                 ("Housemaster", lambda o: _who(o.housemaster))),
                see=MANAGE, add_label="Add house"),
        Section("beds", "Bed assignments", M.BedAssignment, ("student", "room"),
                (("Student", _student), ("Room", lambda o: str(o.room)), ("Since", lambda o: _d(o.started_on)),
                 ("Until", lambda o: _d(o.ended_on))),
                see=MANAGE, on_create=S.new_bed, select_related=("student", "room__house"),
                actions=(Action("checkout", "Check out", S.end_bed, when=lambda o: not o.ended_on),),
                add_label="Assign bed"),
    ],
    "health": [
        Section("visits", "Sick bay visits", M.ClinicVisit, ("student", "complaint", "action_taken", "sent_home"),
                (("When", lambda o: _dt(o.visited_at)), ("Student", _student), ("Complaint", lambda o: o.complaint),
                 ("Action", lambda o: o.action_taken), ("Sent home", lambda o: "Yes" if o.sent_home else ""),
                 ("By", lambda o: _who(o.recorded_by))),
                see=MANAGE, owner_field="recorded_by", on_create=S.new_visit,
                select_related=("student", "recorded_by"), add_label="Record visit",
                help="Restricted: only staff with Health management permission can see these records. If a "
                     "student is sent home, their verified guardians get a short notice (no medical details)."),
        Section("profiles", "Health profiles", M.HealthProfile,
                ("student", "blood_group", "genotype", "allergies", "conditions", "medication", "emergency_contact"),
                (("Student", _student), ("Blood group", lambda o: o.blood_group), ("Genotype", lambda o: o.genotype),
                 ("Allergies", lambda o: o.allergies), ("Conditions", lambda o: o.conditions),
                 ("Emergency contact", lambda o: o.emergency_contact)),
                see=MANAGE, on_create=S.upsert_health_profile, select_related=("student",),
                add_label="Save profile", help="Saving a profile for a student who already has one updates it."),
    ],
    "hr": [
        Section("leave", "Leave", M.LeaveRequest, ("kind", "start_date", "end_date", "reason"),
                (("Staff", lambda o: _who(o.user)), ("Type", lambda o: o.get_kind_display()),
                 ("From", lambda o: _d(o.start_date)), ("To", lambda o: _d(o.end_date)),
                 ("Days", lambda o: (o.end_date - o.start_date).days + 1), ("Reason", lambda o: o.reason),
                 ("Status", _status), ("Note", lambda o: o.note)),
                add=STAFF, scope=own("user"), owner_field="user", on_create=S.new_leave, select_related=("user",),
                actions=(Action("approve", "Approve", S.decide_leave, when=lambda o: o.status == "pending", note="Note (optional)"),
                         Action("reject", "Decline", S.decide_leave, when=lambda o: o.status == "pending",
                                note="Reason", danger=True),
                         Action("cancel", "Withdraw", S.cancel_leave, who="owner",
                                when=lambda o: o.status == "pending")),
                add_label="Request leave", help="Staff see their own requests; HR sees and decides all of them."),
    ],
    "procurement": [
        Section("requests", "Purchase requests", M.PurchaseRequest, ("title", "items", "supplier", "estimated_kobo"),
                (("Request", lambda o: o.title), ("Items", lambda o: o.items), ("Supplier", lambda o: o.supplier),
                 ("Estimate", lambda o: naira(o.estimated_kobo)), ("By", lambda o: _who(o.requested_by)),
                 ("Status", _status), ("Note", lambda o: o.note)),
                add=VIEW, scope=own("requested_by"), owner_field="requested_by", select_related=("requested_by",),
                actions=(Action("approve", "Approve", S.decide_purchase, when=lambda o: o.status == "submitted",
                                note="Note (optional)"),
                         Action("reject", "Decline", S.decide_purchase, when=lambda o: o.status == "submitted",
                                note="Reason", danger=True),
                         Action("ordered", "Mark ordered", S.advance_purchase, when=lambda o: o.status == "approved"),
                         Action("received", "Mark received", S.advance_purchase, when=lambda o: o.status == "ordered")),
                add_label="New request", labels={"estimated_kobo": "Estimated cost (₦)"},
                help="Nobody can approve their own request."),
    ],
    "facilities": [
        Section("tickets", "Maintenance requests", M.MaintenanceTicket, ("title", "location", "priority", "description"),
                (("Issue", lambda o: o.title), ("Where", lambda o: o.location),
                 ("Priority", lambda o: _badge(o.get_priority_display(), "bad") if o.priority == "urgent"
                  else o.get_priority_display()),
                 ("Reported", lambda o: f"{_who(o.reported_by)}, {_d(o.created_at)}"), ("Status", _status),
                 ("Note", lambda o: o.note)),
                add=VIEW, scope=own("reported_by"), owner_field="reported_by", select_related=("reported_by",),
                actions=(Action("start", "Start work", S.ticket_status, when=lambda o: o.status == "open"),
                         Action("done", "Mark fixed", S.ticket_status, when=lambda o: o.status != "done",
                                note="What was done")),
                add_label="Report an issue"),
    ],
    "security": [
        Section("visitors", "Visitors", M.Visitor, ("name", "phone", "purpose", "host", "badge"),
                (("Visitor", lambda o: o.name), ("Phone", lambda o: o.phone), ("Purpose", lambda o: o.purpose),
                 ("Visiting", lambda o: o.host), ("Badge", lambda o: o.badge), ("In", lambda o: _dt(o.checked_in_at)),
                 ("Out", lambda o: _dt(o.checked_out_at) if o.checked_out_at else _badge("On site", "warn"))),
                see=MANAGE, owner_field="recorded_by", on_create=S.new_visitor,
                actions=(Action("checkout", "Check out", S.visitor_out, when=lambda o: not o.checked_out_at),),
                add_label="Check visitor in",
                help="Approved pickup contacts and the child-pickup check are under Gate: child pickup; student "
                     "and staff gate arrivals and departures (access logs) are under Gate Clocking."),
    ],
    "clubs": [
        Section("clubs", "Clubs & teams", M.Club, ("name", "kind", "patron", "meets", "description"),
                (("Name", lambda o: o.name), ("Type", lambda o: o.get_kind_display()),
                 ("Patron / coach", lambda o: _who(o.patron)), ("Meets", lambda o: o.meets),
                 ("Members", lambda o: o.members.count()), ("About", lambda o: o.description)),
                select_related=("patron",), add_label="Add club"),
        Section("members", "Memberships", M.ClubMembership, ("club", "student", "position"),
                (("Club", lambda o: o.club.name), ("Student", _student), ("Position", lambda o: o.position),
                 ("Joined", lambda o: _d(o.created_at))),
                see=MANAGE, on_create=S.new_club_member, select_related=("club", "student"),
                actions=(Action("remove", "Remove", S.remove_member, danger=True),), add_label="Add member"),
    ],
    "certificates": [
        Section("certificates", "Certificates", M.Certificate, ("student", "kind", "title", "issued_on"),
                (("Student", _student), ("Type", lambda o: o.get_kind_display()), ("Title", lambda o: o.title),
                 ("Issued", lambda o: _d(o.issued_on)),
                 ("Verify", lambda o: format_html('<a class="mono" href="{}" target="_blank">{}</a>',
                                                  reverse("verify_certificate", args=[o.code]), o.code)),
                 ("Status", lambda o: _badge("Revoked", "bad") if o.revoked_at else _badge("Valid", "ok")),
                 ("Print", lambda o: "" if o.revoked_at else format_html(
                     '<a href="{}" target="_blank">Print</a>', reverse("ops:certificate_print", args=[o.pk])))),
                see=MANAGE, owner_field="issued_by", on_create=S.new_certificate, select_related=("student",),
                actions=(Action("revoke", "Revoke", S.revoke_certificate, when=lambda o: not o.revoked_at,
                                note="Reason", danger=True),),
                add_label="Issue certificate", editable=False,
                help="Each certificate gets a code. Anyone can check it at /verify/<code>/; the page shows only "
                     "the school, the student's name, the title, the date and whether it is valid."),
    ],
    "complaints": [
        Section("complaints", "Complaints & requests", M.Complaint, ("subject", "category", "body", "hide_name"),
                (("Subject", lambda o: o.subject), ("Category", lambda o: o.get_category_display()),
                 ("Details", lambda o: o.body), ("From", None), ("Filed", lambda o: _d(o.created_at)),
                 ("Status", _status), ("Response", lambda o: o.response)),
                add=VIEW, scope=own("filed_by"), owner_field="filed_by",
                actions=(Action("review", "Start review", S.complaint_review, when=lambda o: o.status == "open"),
                         Action("resolve", "Resolve", S.complaint_resolve, when=lambda o: o.status in ("open", "in_review"),
                                note="Response to the person who raised it"),
                         Action("close", "Close", S.complaint_close, who="owner",
                                when=lambda o: o.status in ("open", "in_review", "resolved"))),
                add_label="Raise a complaint or request", editable=False,
                help="You see the ones you raised. The school's handlers see all; if you hide your name, they "
                     "won't see it (it is still kept in the audit trail)."),
    ],
}


def complaint_from(o, manager):
    if o.hide_name and manager:
        return "Name hidden"
    return _who(o.filed_by)


def today():
    return timezone.localdate()


def default_due():
    return today() + datetime.timedelta(days=14)


# ================================================================ 0.12: completing the operations modules
def _staff(field):
    return lambda o: _who(getattr(o, field))


def _money(field):
    return lambda o: naira(getattr(o, field)) if getattr(o, field) else "—"


def _due(d):
    if not d:
        return "—"
    return format_html("{} {}", _d(d), _badge("Due", "bad")) if d <= timezone.localdate() else _d(d)


def _steps(o):
    from django.utils.html import escape
    from django.utils.safestring import mark_safe
    items = "".join(f"<li>{escape(x.strip())}</li>" for x in o.steps.splitlines() if x.strip())
    return mark_safe(f"<ol style='margin:0;padding-left:1.1rem'>{items}</ol>")


def _link(url):
    return format_html('<a href="{}" target="_blank" rel="noopener">Open</a>', url) if url else ""


MODULE_SECTIONS["library"] += [
    Section("reservations", "Reservations", M.Reservation, ("book", "student"),
            (("Book", lambda o: o.book.title), ("Student", _student), ("Since", lambda o: _d(o.created_at)),
             ("Status", lambda o: _badge(o.status.capitalize(), {"ready": "ok", "waiting": "warn"}.get(o.status, "")))),
            see=MANAGE, owner_field="reserved_by", on_create=S.new_reservation, select_related=("book", "student"),
            actions=(Action("ready", "Ready to collect", S.reservation_ready, when=lambda o: o.status == "waiting"),
                     Action("collected", "Collected", S.reservation_status, when=lambda o: o.status == "ready"),
                     Action("cancel", "Cancel", S.reservation_status,
                            when=lambda o: o.status in ("waiting", "ready"), danger=False)),
            add_label="Reserve a book", help="Reserve a book that's out on loan; the student is told when it's ready."),
    Section("digital", "Digital resources", M.DigitalResource,
            ("title", "kind", "link", "subject", "for_classes", "description"),
            (("Title", lambda o: o.title), ("Type", lambda o: o.get_kind_display()), ("Subject", lambda o: o.subject),
             ("For", lambda o: o.for_classes), ("About", lambda o: o.description), ("Link", lambda o: _link(o.link))),
            add_label="Add resource", help="E-books, videos, past questions and websites for students and staff."),
    Section("members", "Members & cards", M.LibraryCard, ("student", "staff", "max_loans"),
            (("Card", lambda o: o.number), ("Member", lambda o: _student(o) if o.student_id else _who(o.staff)),
             ("Books at a time", lambda o: o.max_loans),
             ("Status", lambda o: _badge("Active", "ok") if o.active else _badge("Stopped"))),
            see=MANAGE, on_create=S.new_card, select_related=("student", "staff"),
            actions=(Action("toggle", "Stop / restart", S.card_toggle),), add_label="Issue card"),
]

MODULE_SECTIONS["transport"] += [
    Section("maintenance", "Maintenance", M.VehicleService,
            ("vehicle", "kind", "done_on", "next_due", "garage", "cost_kobo", "notes"),
            (("Vehicle", lambda o: str(o.vehicle)), ("Work", lambda o: o.get_kind_display()),
             ("Done", lambda o: _d(o.done_on)), ("Next due", lambda o: _due(o.next_due)),
             ("Garage", lambda o: o.garage), ("Cost", _money("cost_kobo")), ("Notes", lambda o: o.notes)),
            see=MANAGE, select_related=("vehicle",), add_label="Record work", labels={"cost_kobo": "Cost (₦)"}),
    Section("fees", "Transport fees", M.TransportFee, ("route", "amount_kobo"),
            (("Route", lambda o: o.route.name), ("Per term", _money("amount_kobo")),
             ("Riders", lambda o: o.route.assignments.filter(active=True).count()),
             ("Last billed", lambda o: str(o.last_billed_term) if o.last_billed_term_id else "—")),
            see=MANAGE, select_related=("route", "last_billed_term"),
            actions=(Action("bill", "Add to this term's invoices", S.bill_transport),),
            add_label="Set route fee", labels={"amount_kobo": "Fee per term (₦)"},
            help="Adds the fee to each rider's invoice for the current term (once per term). Needs Finance "
                 "permission too. Generate the term's invoices first."),
]

MODULE_SECTIONS["boarding"] += [
    Section("exeats", "Exeat (check-out / check-in)", M.Exeat,
            ("student", "leaving_on", "returning_on", "reason", "collected_by"),
            (("Student", _student), ("Leaves", lambda o: _d(o.leaving_on)), ("Returns", lambda o: _d(o.returning_on)),
             ("Reason", lambda o: o.reason), ("Collected by", lambda o: o.collected_by),
             ("Status", lambda o: _badge({"out": "Out", "returned": "Back"}.get(o.status, o.status.capitalize()),
                                         {"out": "warn", "returned": "ok", "rejected": "bad"}.get(o.status, "info")))),
            see=MANAGE, owner_field="recorded_by", on_create=S.new_exeat, select_related=("student",),
            actions=(Action("approve", "Approve", S.exeat_step, when=lambda o: o.status == "requested"),
                     Action("reject", "Decline", S.exeat_step, when=lambda o: o.status == "requested", danger=True,
                            note="Reason"),
                     Action("out", "Check out", S.exeat_step, when=lambda o: o.status == "approved"),
                     Action("in", "Check in", S.exeat_step, when=lambda o: o.status == "out")),
            add_label="New exeat", help="Parents are told when their child checks out and back in."),
    Section("visits", "Visitors", M.BoardingVisit, ("student", "visitor_name", "relationship", "phone"),
            (("Student", _student), ("Visitor", lambda o: o.visitor_name), ("Relationship", lambda o: o.relationship),
             ("Arrived", lambda o: _dt(o.arrived_at)),
             ("Left", lambda o: _dt(o.left_at) if o.left_at else _badge("Here", "warn"))),
            see=MANAGE, owner_field="recorded_by", on_create=S.new_boarding_visit, select_related=("student",),
            actions=(Action("out", "Sign out", S.boarding_visit_out, when=lambda o: not o.left_at),),
            add_label="Sign visitor in"),
    Section("welfare", "Welfare", M.BoardingWelfare, ("student", "concern", "action", "follow_up_on"),
            (("Student", _student), ("Concern", lambda o: o.concern), ("Action", lambda o: o.action),
             ("Follow up", lambda o: _due(o.follow_up_on) if not o.closed_at else "—"),
             ("Status", lambda o: _badge("Closed") if o.closed_at else _badge("Open", "warn"))),
            see=MANAGE, owner_field="recorded_by", select_related=("student",),
            actions=(Action("close", "Close", S.close_welfare, when=lambda o: not o.closed_at, note="Outcome"),),
            add_label="Record concern"),
    Section("fees", "Boarding fees", M.BoardingFee, ("house", "amount_kobo"),
            (("House", lambda o: o.house.name), ("Per term", _money("amount_kobo")),
             ("Last billed", lambda o: str(o.last_billed_term) if o.last_billed_term_id else "—")),
            see=MANAGE, select_related=("house", "last_billed_term"),
            actions=(Action("bill", "Add to this term's invoices", S.bill_boarding),),
            add_label="Set house fee", labels={"amount_kobo": "Fee per term (₦)"},
            help="Adds the fee to each boarder's invoice for the current term (once per term). Needs Finance "
                 "permission too."),
]

MODULE_SECTIONS["facilities"] += [
    Section("buildings", "Buildings", M.Building, ("name", "kind", "floors", "notes"),
            (("Building", lambda o: o.name), ("Type", lambda o: o.get_kind_display()), ("Floors", lambda o: o.floors),
             ("Rooms", lambda o: o.spaces.count()), ("Notes", lambda o: o.notes)), add_label="Add building"),
    Section("rooms", "Classrooms & rooms", M.Space, ("building", "name", "kind", "capacity"),
            (("Building", lambda o: o.building.name), ("Room", lambda o: o.name), ("Type", lambda o: o.get_kind_display()),
             ("Seats", lambda o: o.capacity or "—"), ("Assets", lambda o: o.assets.count())),
            select_related=("building",), add_label="Add room"),
    Section("assets", "Assets & equipment", M.Asset,
            ("name", "category", "location", "quantity", "condition", "purchased_on", "cost_kobo", "custodian"),
            (("Tag", lambda o: o.tag), ("Item", lambda o: o.name), ("Category", lambda o: o.get_category_display()),
             ("Where", lambda o: str(o.location) if o.location_id else "—"), ("Qty", lambda o: o.quantity),
             ("Condition", lambda o: _badge(o.get_condition_display(), {"poor": "warn", "broken": "bad"}.get(o.condition, "")
                                            ) if o.condition in ("poor", "broken") else o.get_condition_display()),
             ("Value", _money("cost_kobo")), ("Custodian", _staff("custodian"))),
            see=MANAGE, select_related=("location__building", "custodian"), add_label="Add asset",
            labels={"cost_kobo": "Cost (₦)"}),
    Section("preventive", "Preventive maintenance", M.PreventiveTask,
            ("title", "asset", "every_days", "next_due", "assigned_to"),
            (("Task", lambda o: o.title), ("Asset", lambda o: str(o.asset) if o.asset_id else "—"),
             ("Every", lambda o: f"{o.every_days} days"), ("Next due", lambda o: _due(o.next_due)),
             ("Last done", lambda o: _d(o.last_done)), ("Who", _staff("assigned_to"))),
            see=MANAGE, select_related=("asset", "assigned_to"),
            actions=(Action("done", "Done today", S.preventive_done),), add_label="Add schedule"),
    Section("inspections", "Inspections", M.Inspection, ("area", "inspected_on", "rating", "findings"),
            (("Area", lambda o: o.area), ("Date", lambda o: _d(o.inspected_on)),
             ("Rating", lambda o: _badge(o.get_rating_display(), {"unsafe": "bad", "attention": "warn"}.get(o.rating, "ok"))),
             ("Findings", lambda o: o.findings), ("By", _staff("inspector")),
             ("Status", lambda o: _badge("Resolved", "ok") if o.resolved_at else ("" if o.rating == "good" else _badge("Open", "warn")))),
            see=MANAGE, owner_field="inspector", on_create=S.new_inspection, select_related=("inspector",),
            actions=(Action("resolve", "Resolved", S.inspection_resolved,
                            when=lambda o: not o.resolved_at and o.rating != "good", note="What was done"),),
            add_label="Record inspection", help="An Unsafe rating alerts the Head Admin straight away."),
]

MODULE_SECTIONS["health"] += [
    Section("medication", "Medication given", M.MedicationGiven, ("student", "medicine", "dose", "parent_consent", "notes"),
            (("When", lambda o: _dt(o.given_at)), ("Student", _student), ("Medicine", lambda o: o.medicine),
             ("Dose", lambda o: o.dose), ("Consent", lambda o: "Yes" if o.parent_consent else _badge("No", "warn")),
             ("By", _staff("given_by"))),
            see=MANAGE, owner_field="given_by", on_create=S.new_medication, select_related=("student", "given_by"),
            add_label="Record medication", editable=False),
    Section("notes", "Nurse notes", M.NurseNote, ("student", "note"),
            (("When", lambda o: _dt(o.created_at)), ("Student", _student), ("Note", lambda o: o.note),
             ("By", _staff("by"))),
            see=MANAGE, owner_field="by", select_related=("student", "by"), add_label="Add note", editable=False),
    Section("welfare", "Welfare cases", M.WelfareCase, ("student", "category", "concern", "plan", "lead"),
            (("Student", _student), ("Type", lambda o: o.get_category_display()), ("Concern", lambda o: o.concern),
             ("Plan", lambda o: o.plan), ("Lead", _staff("lead")),
             ("Status", lambda o: _badge(o.status.capitalize(), {"open": "warn", "monitoring": "info"}.get(o.status, "")))),
            see=MANAGE, owner_field="opened_by", select_related=("student", "lead"),
            actions=(Action("monitor", "Monitoring", S.welfare_case_step, when=lambda o: o.status == "open",
                            note="Update (optional)"),
                     Action("close", "Close", S.welfare_case_step, when=lambda o: o.status != "closed", note="Outcome"),
                     Action("reopen", "Reopen", S.welfare_case_step, when=lambda o: o.status == "closed")),
            add_label="Open a case"),
    Section("plans", "Support plans", M.SupportPlan, ("student", "need", "plan", "review_on"),
            (("Student", _student), ("Need", lambda o: o.need), ("Plan", lambda o: o.plan),
             ("Review", lambda o: _due(o.review_on)), ("By", _staff("written_by"))),
            see=MANAGE, owner_field="written_by", select_related=("student", "written_by"), add_label="Write a plan"),
]

MODULE_SECTIONS["security"] += [
    Section("incidents", "Incident reports", M.Incident,
            ("title", "kind", "occurred_at", "location", "description", "people_involved", "action_taken"),
            (("When", lambda o: _dt(o.occurred_at)), ("Incident", lambda o: o.title), ("Type", lambda o: o.get_kind_display()),
             ("Where", lambda o: o.location), ("People", lambda o: o.people_involved),
             ("Action", lambda o: o.action_taken), ("By", _staff("reported_by")),
             ("Status", lambda o: _badge("Closed") if o.status == "closed" else _badge("Open", "warn"))),
            see=MANAGE, owner_field="reported_by", on_create=S.new_incident, select_related=("reported_by",),
            actions=(Action("close", "Close", S.close_incident, when=lambda o: o.status != "closed", note="Outcome"),),
            add_label="Report incident", labels={"occurred_at": "When (leave empty for now)"}),
    Section("procedures", "Emergency procedures", M.EmergencyProcedure,
            ("title", "kind", "steps", "assembly_point", "contacts", "last_drill_on"),
            (("Procedure", lambda o: o.title), ("Type", lambda o: o.get_kind_display()),
             ("Steps", _steps),
             ("Assembly point", lambda o: o.assembly_point), ("Numbers", lambda o: o.contacts),
             ("Last drill", lambda o: _d(o.last_drill_on))),
            actions=(Action("drill", "Drill done today", S.drill_done),), add_label="Add procedure",
            help="Everyone who can open Security sees these. Practise each one at least once a term."),
]

MODULE_SECTIONS["hr"] += [
    Section("vacancies", "Recruitment: vacancies", M.JobOpening, ("title", "department", "description", "closes_on"),
            (("Vacancy", lambda o: o.title), ("Department", lambda o: o.department), ("Closes", lambda o: _d(o.closes_on)),
             ("Applicants", lambda o: o.applicants.count()),
             ("Status", lambda o: _badge("Open", "ok") if o.status == "open" else _badge("Closed"))),
            see=MANAGE, actions=(Action("close", "Close", S.close_opening, when=lambda o: o.status == "open"),),
            add_label="Add vacancy"),
    Section("applicants", "Recruitment: applicants", M.Applicant,
            ("opening", "name", "phone", "email", "qualifications", "notes"),
            (("Vacancy", lambda o: o.opening.title), ("Name", lambda o: o.name),
             ("Contact", lambda o: " ".join(x for x in (o.phone, o.email) if x)),
             ("Qualifications", lambda o: o.qualifications),
             ("Stage", lambda o: _badge(o.get_stage_display(), {"hired": "ok", "rejected": "bad"}.get(o.stage, "info"))),
             ("Notes", lambda o: o.notes)),
            see=MANAGE, select_related=("opening",),
            actions=(Action("next", "Next stage", S.applicant_stage,
                            when=lambda o: o.stage not in ("hired", "rejected"), note="Note (optional)"),
                     Action("reject", "Not successful", S.applicant_stage,
                            when=lambda o: o.stage not in ("hired", "rejected"))),
            add_label="Add applicant"),
    Section("contracts", "Contracts", M.Contract, ("staff", "kind", "job_title", "start_date", "end_date", "notes"),
            (("Staff", _staff("staff")), ("Type", lambda o: o.get_kind_display()), ("Job", lambda o: o.job_title),
             ("Start", lambda o: _d(o.start_date)),
             ("End", lambda o: _due(o.end_date) if o.end_date and (o.end_date - timezone.localdate()).days <= 30
              else _d(o.end_date))), see=MANAGE, select_related=("staff",), add_label="Add contract",
            help="Contracts ending within 30 days are marked Due."),
    Section("benefits", "Benefits", M.Benefit, ("staff", "name", "value_kobo", "notes"),
            (("Staff", _staff("staff")), ("Benefit", lambda o: o.name), ("Value / month", _money("value_kobo")),
             ("Notes", lambda o: o.notes)), see=MANAGE, select_related=("staff",), add_label="Add benefit",
            labels={"value_kobo": "Value per month (₦)"}),
    Section("reviews", "Performance reviews", M.PerformanceReview,
            ("staff", "period", "rating", "strengths", "improvements", "goals"),
            (("Staff", _staff("staff")), ("Period", lambda o: o.period), ("Rating", lambda o: f"{o.rating} / 5"),
             ("Strengths", lambda o: o.strengths), ("To improve", lambda o: o.improvements),
             ("Goals", lambda o: o.goals), ("Reviewer", _staff("reviewer"))),
            scope=own("staff"), owner_field="reviewer", on_create=S.new_review, select_related=("staff", "reviewer"),
            add_label="Write review", editable=False,
            help="Staff see their own reviews here; HR sees all. The staff member is told when a review is ready."),
    Section("training", "Training", M.Training, ("staff", "title", "provider", "attended_on", "hours", "certificate"),
            (("Staff", _staff("staff")), ("Training", lambda o: o.title), ("Provider", lambda o: o.provider),
             ("Date", lambda o: _d(o.attended_on)), ("Hours", lambda o: o.hours),
             ("Certificate", lambda o: o.certificate)),
            scope=own("staff"), select_related=("staff",), add_label="Record training"),
]

MODULE_SECTIONS["procurement"] += [
    Section("suppliers", "Suppliers", M.Supplier, ("name", "contact_person", "phone", "email", "supplies", "address"),
            (("Supplier", lambda o: o.name), ("Contact", lambda o: o.contact_person), ("Phone", lambda o: o.phone),
             ("Email", lambda o: o.email), ("Supplies", lambda o: o.supplies)), add_label="Add supplier"),
    Section("budgets", "Budgets", M.Budget, ("name", "period", "amount_kobo"),
            (("Budget", lambda o: o.name), ("Period", lambda o: o.period), ("Amount", _money("amount_kobo")),
             ("Committed", lambda o: naira(S.budget_committed(o))),
             ("Left", lambda o: format_html("{}", naira(o.amount_kobo - S.budget_committed(o)))
              if o.amount_kobo - S.budget_committed(o) >= 0
              else _badge("Over by " + naira(S.budget_committed(o) - o.amount_kobo), "bad"))),
            see=MANAGE, add_label="Add budget", labels={"amount_kobo": "Budget (₦)"},
            help="Committed = approved, ordered and received purchase requests that name this budget."),
]
for _s in MODULE_SECTIONS["procurement"]:
    if _s.key == "requests":
        _s.fields = _s.fields + ("budget",)

MODULE_SECTIONS["clubs"] += [
    Section("schedule", "Schedule & training", M.ClubSession, ("club", "kind", "date", "start_time", "venue", "notes"),
            (("Date", lambda o: _d(o.date)), ("Time", lambda o: o.start_time.strftime("%H:%M") if o.start_time else ""),
             ("Club", lambda o: o.club.name), ("What", lambda o: o.get_kind_display()), ("Venue", lambda o: o.venue),
             ("Notes", lambda o: o.notes)), select_related=("club",), add_label="Add session"),
    Section("competitions", "Competitions", M.Competition, ("club", "name", "date", "venue", "opponent", "result"),
            (("Date", lambda o: _d(o.date)), ("Club / team", lambda o: o.club.name), ("Competition", lambda o: o.name),
             ("Opponent", lambda o: o.opponent), ("Venue", lambda o: o.venue), ("Result", lambda o: o.result)),
            select_related=("club",), add_label="Add competition"),
    Section("achievements", "Achievements", M.Achievement, ("club", "student", "title", "level", "date"),
            (("Date", lambda o: _d(o.date)), ("Achievement", lambda o: o.title),
             ("Who", lambda o: _student(o) if o.student_id else (o.club.name if o.club_id else "—")),
             ("Level", lambda o: o.get_level_display())), select_related=("club", "student"),
            add_label="Add achievement"),
]

MODULE_SECTIONS["certificates"] += [
    Section("alumni", "Alumni directory", M.AlumniProfile,
            ("student", "graduation_year", "email", "phone", "now_doing", "may_contact"),
            (("Name", _student), ("Class of", lambda o: o.graduation_year), ("Now", lambda o: o.now_doing),
             ("Contact", lambda o: " ".join(x for x in (o.phone, o.email) if x) if o.may_contact else "Not shared"),
             ("May contact", lambda o: "Yes" if o.may_contact else "No")),
            see=MANAGE, select_related=("student",), add_label="Add alumnus",
            help="Graduation records: graduated students and their class year. Contact details show only when "
                 "the person agreed. Use Email alumni (top of this page) to write to those who agreed."),
    Section("alumni_events", "Alumni events", M.AlumniEvent, ("title", "date", "venue", "details"),
            (("Date", lambda o: _d(o.date)), ("Event", lambda o: o.title), ("Venue", lambda o: o.venue),
             ("Details", lambda o: o.details)), see=MANAGE, add_label="Add event"),
]

for _s in MODULE_SECTIONS["complaints"]:
    if _s.key == "complaints":
        _s.columns = _s.columns + (("Assigned", lambda o: _who(o.assigned_to) if o.assigned_to_id else "—"),
                                   ("Escalated", lambda o: _badge("Escalated", "bad") if o.escalated_at else ""))
        _s.select_related = ("assigned_to",)
        _s.actions = _s.actions + (
            Action("assign", "Assign to me", S.complaint_assign_me,
                   when=lambda o: o.status in ("open", "in_review")),
            Action("escalate", "Escalate to Head", S.complaint_escalate,
                   when=lambda o: o.status in ("open", "in_review") and not o.escalated_at, note="Why (optional)"))
