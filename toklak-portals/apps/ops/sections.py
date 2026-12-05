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
                add_label="Check visitor in"),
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
                 ("Status", lambda o: _badge("Revoked", "bad") if o.revoked_at else _badge("Valid", "ok"))),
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
