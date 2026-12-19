"""Phase H operations modules: Library, Transport, Boarding, Health, HR,
Procurement, Facilities, Security/Visitors, Clubs, Certificates, Complaints.
Every record belongs to one school (TenantScopedModel)."""
import secrets

from django.conf import settings
from django.db import models

from apps.core.models import TenantScopedModel

USER = settings.AUTH_USER_MODEL
STUDENT = "students.Student"


# ---------------------------------------------------------------- Library
class Book(TenantScopedModel):
    title = models.CharField(max_length=200)
    author = models.CharField(max_length=160, blank=True)
    isbn = models.CharField("ISBN", max_length=20, blank=True)
    category = models.CharField(max_length=60, blank=True)
    shelf = models.CharField(max_length=40, blank=True)
    copies = models.PositiveIntegerField(default=1)

    class Meta:
        ordering = ["title"]

    def __str__(self):
        return self.title

    @property
    def available(self):
        return self.copies - self.loans.filter(returned_on__isnull=True).count()


class Loan(TenantScopedModel):
    book = models.ForeignKey(Book, on_delete=models.PROTECT, related_name="loans")
    student = models.ForeignKey(STUDENT, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    borrower = models.ForeignKey(USER, null=True, blank=True, on_delete=models.PROTECT, related_name="+",
                                 help_text="A staff member (leave empty when lending to a student)")
    borrowed_on = models.DateField()
    due_on = models.DateField(blank=True)  # filled with a default by services.new_loan
    returned_on = models.DateField(null=True, blank=True)
    fine_kobo = models.BigIntegerField(default=0)
    fine_paid = models.BooleanField(default=False)
    issued_by = models.ForeignKey(USER, null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["returned_on", "due_on"]

    def __str__(self):
        return f"{self.book} → {self.student or self.borrower}"


# ---------------------------------------------------------------- Transport
class Vehicle(TenantScopedModel):
    name = models.CharField(max_length=80)
    plate_number = models.CharField(max_length=20)
    capacity = models.PositiveIntegerField(default=18)
    driver_name = models.CharField(max_length=120, blank=True)
    driver_phone = models.CharField(max_length=20, blank=True)

    def __str__(self):
        return f"{self.name} ({self.plate_number})"


class Route(TenantScopedModel):
    name = models.CharField(max_length=80)
    vehicle = models.ForeignKey(Vehicle, null=True, blank=True, on_delete=models.SET_NULL, related_name="routes")
    stops = models.TextField(blank=True, help_text="One stop per line, in order")
    morning_departure = models.TimeField(null=True, blank=True)

    def __str__(self):
        return self.name


class TransportAssignment(TenantScopedModel):
    student = models.ForeignKey(STUDENT, on_delete=models.CASCADE, related_name="+")
    route = models.ForeignKey(Route, on_delete=models.CASCADE, related_name="assignments")
    pickup_point = models.CharField(max_length=120, blank=True)
    active = models.BooleanField(default=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["student"], condition=models.Q(active=True),
                                               name="one_active_route_per_student",
                                               violation_error_message="This student is already on a route. "
                                                                       "End that first.")]


# ---------------------------------------------------------------- Bus trips
class Trip(TenantScopedModel):
    """One run of a route on one day: the morning run (home → school) or the
    afternoon run (school → home)."""
    MORNING, AFTERNOON = "morning", "afternoon"
    KINDS = [(MORNING, "Morning (home to school)"), (AFTERNOON, "Afternoon (school to home)")]
    OPEN, CLOSED = "open", "closed"
    route = models.ForeignKey(Route, on_delete=models.PROTECT, related_name="trips")
    date = models.DateField()
    kind = models.CharField(max_length=10, choices=KINDS)
    status = models.CharField(max_length=10, choices=[(OPEN, "Running"), (CLOSED, "Closed")], default=OPEN)
    started_by = models.ForeignKey(USER, null=True, on_delete=models.SET_NULL, related_name="+")
    started_at = models.DateTimeField()
    closed_by = models.ForeignKey(USER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    closed_at = models.DateTimeField(null=True, blank=True)
    on_board_at_close = models.PositiveIntegerField(default=0)
    close_note = models.CharField(max_length=500, blank=True)

    class Meta:
        ordering = ["-date", "-started_at"]
        constraints = [models.UniqueConstraint(fields=["route", "date", "kind"], name="one_trip_per_route_day_kind",
                                               violation_error_message="This route already has that trip today.")]

    def __str__(self):
        return f"{self.route} · {self.get_kind_display().split(' (')[0]} · {self.date:%d %b %Y}"

    @property
    def is_morning(self):
        return self.kind == self.MORNING


class TripStop(TenantScopedModel):
    """One child on one trip: waiting → boarded → dropped off (or absent)."""
    WAITING, BOARDED, DROPPED, ABSENT = "waiting", "boarded", "dropped", "absent"
    STATUSES = [(WAITING, "Waiting"), (BOARDED, "On the bus"), (DROPPED, "Dropped off"), (ABSENT, "Absent")]
    METHODS = [("scan", "Scanned parent's pass"), ("code", "Typed parent's code"), ("manual", "Marked by hand")]
    trip = models.ForeignKey(Trip, on_delete=models.CASCADE, related_name="stops")
    student = models.ForeignKey(STUDENT, on_delete=models.CASCADE, related_name="+")
    location = models.CharField(max_length=120, blank=True, help_text="Pickup / drop-off point")
    status = models.CharField(max_length=10, choices=STATUSES, default=WAITING)
    boarded_at = models.DateTimeField(null=True, blank=True)
    dropped_at = models.DateTimeField(null=True, blank=True)
    method = models.CharField(max_length=10, choices=METHODS, blank=True)
    recorded_by = models.ForeignKey(USER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    note = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["location", "student__last_name", "student__first_name"]
        constraints = [models.UniqueConstraint(fields=["trip", "student"], name="one_stop_per_trip_student")]


def _pass_token():
    return secrets.token_urlsafe(24)


PASS_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no 0/O, 1/I/L: easy to read out and type


def _short_code():
    return "".join(secrets.choice(PASS_ALPHABET) for _ in range(8))


class FamilyTransportPass(TenantScopedModel):
    """A family's bus pass (QR code + short code). One per FamilyLink family; a
    parent with no family record gets their own. The children it covers are
    worked out live (apps/ops/buses.py: pass_children), so a new custody
    restriction or ended link takes effect at once."""
    family = models.ForeignKey("familylink.Family", null=True, blank=True, on_delete=models.CASCADE, related_name="+")
    guardian = models.ForeignKey("familylink.Guardian", null=True, blank=True, on_delete=models.CASCADE,
                                 related_name="+")
    token = models.CharField(max_length=64, unique=True, default=_pass_token, editable=False)
    short_code = models.CharField(max_length=8, unique=True, default=_short_code, editable=False)
    active = models.BooleanField(default=True)
    rotated_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["family"], condition=models.Q(active=True, family__isnull=False),
                                    name="one_active_pass_per_family"),
            models.UniqueConstraint(fields=["guardian"], condition=models.Q(active=True, family__isnull=True,
                                                                            guardian__isnull=False),
                                    name="one_active_pass_per_lone_guardian"),
            models.CheckConstraint(condition=models.Q(family__isnull=False) | models.Q(guardian__isnull=False),
                                   name="pass_has_family_or_guardian"),
        ]

    def __str__(self):
        return f"Bus pass {self.display_code}"

    @property
    def display_code(self):
        return f"{self.short_code[:4]}-{self.short_code[4:]}"


# ---------------------------------------------------------------- Boarding
class House(TenantScopedModel):
    name = models.CharField(max_length=80)
    gender = models.CharField(max_length=10, choices=[("female", "Girls"), ("male", "Boys"), ("mixed", "Mixed")],
                              default="mixed")
    housemaster = models.ForeignKey(USER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    def __str__(self):
        return self.name


class Room(TenantScopedModel):
    house = models.ForeignKey(House, on_delete=models.CASCADE, related_name="rooms")
    name = models.CharField(max_length=40)
    beds = models.PositiveIntegerField(default=4)

    def __str__(self):
        return f"{self.house} · {self.name}"

    @property
    def occupied(self):
        return self.assignments.filter(ended_on__isnull=True).count()


class BedAssignment(TenantScopedModel):
    student = models.ForeignKey(STUDENT, on_delete=models.CASCADE, related_name="+")
    room = models.ForeignKey(Room, on_delete=models.CASCADE, related_name="assignments")
    started_on = models.DateField()
    ended_on = models.DateField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["student"], condition=models.Q(ended_on__isnull=True),
                                               name="one_bed_per_student",
                                               violation_error_message="This student already has a bed. "
                                                                       "Check them out first.")]


# ---------------------------------------------------------------- Health (restricted)
class HealthProfile(TenantScopedModel):
    student = models.OneToOneField(STUDENT, on_delete=models.CASCADE, related_name="+")
    blood_group = models.CharField(max_length=5, blank=True)
    genotype = models.CharField(max_length=5, blank=True)
    allergies = models.TextField(blank=True)
    conditions = models.TextField("Medical conditions", blank=True)
    medication = models.TextField("Regular medication", blank=True)
    emergency_contact = models.CharField(max_length=160, blank=True)


class ClinicVisit(TenantScopedModel):
    student = models.ForeignKey(STUDENT, on_delete=models.CASCADE, related_name="+")
    visited_at = models.DateTimeField()
    complaint = models.CharField(max_length=200)
    action_taken = models.TextField(blank=True)
    sent_home = models.BooleanField(default=False)
    recorded_by = models.ForeignKey(USER, null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-visited_at"]


# ---------------------------------------------------------------- HR
class LeaveRequest(TenantScopedModel):
    PENDING, APPROVED, REJECTED, CANCELLED = "pending", "approved", "rejected", "cancelled"
    KINDS = [("annual", "Annual"), ("sick", "Sick"), ("maternity", "Maternity"), ("paternity", "Paternity"),
             ("study", "Study"), ("compassionate", "Compassionate"), ("other", "Other")]
    user = models.ForeignKey(USER, on_delete=models.CASCADE, related_name="+")
    kind = models.CharField(max_length=15, choices=KINDS)
    start_date = models.DateField()
    end_date = models.DateField()
    reason = models.CharField(max_length=300, blank=True)
    status = models.CharField(max_length=10, default=PENDING)
    decided_by = models.ForeignKey(USER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    note = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-created_at"]


# ---------------------------------------------------------------- Procurement
class PurchaseRequest(TenantScopedModel):
    SUBMITTED, APPROVED, REJECTED, ORDERED, RECEIVED = "submitted", "approved", "rejected", "ordered", "received"
    title = models.CharField(max_length=160)
    items = models.TextField(help_text="What is needed, quantities")
    supplier = models.CharField(max_length=160, blank=True)
    estimated_kobo = models.BigIntegerField("Estimated cost (kobo)", default=0)
    requested_by = models.ForeignKey(USER, null=True, on_delete=models.SET_NULL, related_name="+")
    status = models.CharField(max_length=10, default=SUBMITTED)
    decided_by = models.ForeignKey(USER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    note = models.CharField(max_length=300, blank=True)
    budget = models.ForeignKey("Budget", null=True, blank=True, on_delete=models.SET_NULL, related_name="requests",
                               help_text="Which budget pays for it (optional)")

    class Meta:
        ordering = ["-created_at"]


# ---------------------------------------------------------------- Facilities
class MaintenanceTicket(TenantScopedModel):
    OPEN, IN_PROGRESS, DONE = "open", "in_progress", "done"
    PRIORITIES = [("low", "Low"), ("normal", "Normal"), ("urgent", "Urgent (safety risk)")]
    title = models.CharField(max_length=160)
    location = models.CharField(max_length=120)
    description = models.TextField(blank=True)
    priority = models.CharField(max_length=10, choices=PRIORITIES, default="normal")
    status = models.CharField(max_length=12, default=OPEN)
    reported_by = models.ForeignKey(USER, null=True, on_delete=models.SET_NULL, related_name="+")
    note = models.CharField(max_length=300, blank=True)
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["status", "-created_at"]


# ---------------------------------------------------------------- Security
class Visitor(TenantScopedModel):
    name = models.CharField(max_length=120)
    phone = models.CharField(max_length=20, blank=True)
    purpose = models.CharField(max_length=200)
    host = models.CharField("Visiting", max_length=120, blank=True)
    badge = models.CharField(max_length=20, blank=True)
    checked_in_at = models.DateTimeField()
    checked_out_at = models.DateTimeField(null=True, blank=True)
    recorded_by = models.ForeignKey(USER, null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["checked_out_at", "-checked_in_at"]


# ---------------------------------------------------------------- Clubs
class Club(TenantScopedModel):
    KINDS = [("club", "Club"), ("sport", "Sport / team"), ("society", "Society")]
    name = models.CharField(max_length=100)
    kind = models.CharField(max_length=10, choices=KINDS, default="club")
    patron = models.ForeignKey(USER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    meets = models.CharField("When it meets", max_length=120, blank=True)
    description = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class ClubMembership(TenantScopedModel):
    club = models.ForeignKey(Club, on_delete=models.CASCADE, related_name="members")
    student = models.ForeignKey(STUDENT, on_delete=models.CASCADE, related_name="+")
    position = models.CharField(max_length=60, blank=True, help_text="e.g. Captain, Secretary")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["club", "student"], name="uniq_club_member",
                                               violation_error_message="This student is already in this club.")]


# ---------------------------------------------------------------- Certificates
def _cert_code():
    return secrets.token_hex(6).upper()


class Certificate(TenantScopedModel):
    KINDS = [("completion", "Completion"), ("award", "Award / prize"), ("testimonial", "Testimonial"),
             ("transfer", "Transfer"), ("participation", "Participation")]
    student = models.ForeignKey(STUDENT, on_delete=models.PROTECT, related_name="+")
    kind = models.CharField(max_length=15, choices=KINDS)
    title = models.CharField(max_length=160)
    issued_on = models.DateField()
    code = models.CharField(max_length=12, unique=True, default=_cert_code, editable=False)
    issued_by = models.ForeignKey(USER, null=True, on_delete=models.SET_NULL, related_name="+")
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoke_reason = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-issued_on"]


# ---------------------------------------------------------------- Complaints
class Complaint(TenantScopedModel):
    OPEN, IN_REVIEW, RESOLVED, CLOSED = "open", "in_review", "resolved", "closed"
    CATEGORIES = [("academic", "Academic"), ("welfare", "Welfare / safety"), ("fees", "Fees & payments"),
                  ("facilities", "Facilities"), ("staff", "Staff conduct"), ("other", "Other")]
    subject = models.CharField(max_length=160)
    category = models.CharField(max_length=12, choices=CATEGORIES)
    body = models.TextField("Details")
    hide_name = models.BooleanField("Hide my name from the people handling it", default=False)
    filed_by = models.ForeignKey(USER, null=True, on_delete=models.SET_NULL, related_name="+")
    status = models.CharField(max_length=10, default=OPEN)
    response = models.TextField(blank=True)
    handled_by = models.ForeignKey(USER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    resolved_at = models.DateTimeField(null=True, blank=True)
    assigned_to = models.ForeignKey(USER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    escalated_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["status", "-created_at"]


# ================================================================ 0.12: completing the operations modules
def _tag():
    return secrets.token_hex(3).upper()


# ---------------------------------------------------------------- Library
class Reservation(TenantScopedModel):
    WAITING, READY, COLLECTED, CANCELLED = "waiting", "ready", "collected", "cancelled"
    book = models.ForeignKey(Book, on_delete=models.CASCADE, related_name="reservations")
    student = models.ForeignKey(STUDENT, null=True, blank=True, on_delete=models.CASCADE, related_name="+")
    reserved_by = models.ForeignKey(USER, null=True, on_delete=models.SET_NULL, related_name="+")
    status = models.CharField(max_length=10, default=WAITING)

    class Meta:
        ordering = ["status", "created_at"]


class DigitalResource(TenantScopedModel):
    KINDS = [("ebook", "E-book / PDF"), ("video", "Video"), ("website", "Website"), ("past", "Past questions"),
             ("audio", "Audio"), ("other", "Other")]
    title = models.CharField(max_length=200)
    kind = models.CharField(max_length=8, choices=KINDS, default="ebook")
    link = models.URLField(max_length=500)
    subject = models.CharField(max_length=80, blank=True)
    for_classes = models.CharField("For classes", max_length=120, blank=True, help_text="e.g. SS 1–SS 3")
    description = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["subject", "title"]


class LibraryCard(TenantScopedModel):
    student = models.ForeignKey(STUDENT, null=True, blank=True, on_delete=models.CASCADE, related_name="+")
    staff = models.ForeignKey(USER, null=True, blank=True, on_delete=models.CASCADE, related_name="+",
                              help_text="A staff member (leave empty for a student)")
    number = models.CharField(max_length=12, default=_tag, editable=False)
    max_loans = models.PositiveSmallIntegerField("Books at a time", default=3)
    active = models.BooleanField(default=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["school", "number"], name="uniq_library_card")]


# ---------------------------------------------------------------- Transport
class VehicleService(TenantScopedModel):
    KINDS = [("service", "Routine service"), ("repair", "Repair"), ("inspection", "Inspection / roadworthiness"),
             ("licence", "Licence / insurance renewal"), ("tyres", "Tyres"), ("other", "Other")]
    vehicle = models.ForeignKey(Vehicle, on_delete=models.CASCADE, related_name="services")
    kind = models.CharField(max_length=10, choices=KINDS)
    done_on = models.DateField()
    next_due = models.DateField(null=True, blank=True)
    garage = models.CharField(max_length=120, blank=True)
    cost_kobo = models.BigIntegerField(default=0)
    notes = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-done_on"]


class TransportFee(TenantScopedModel):
    route = models.OneToOneField(Route, on_delete=models.CASCADE, related_name="fee")
    amount_kobo = models.BigIntegerField("Fee per term (₦)")
    last_billed_term = models.ForeignKey("academics.Term", null=True, blank=True, on_delete=models.SET_NULL,
                                         related_name="+", editable=False)


# ---------------------------------------------------------------- Boarding
class Exeat(TenantScopedModel):
    REQUESTED, APPROVED, OUT, RETURNED, REJECTED = "requested", "approved", "out", "returned", "rejected"
    student = models.ForeignKey(STUDENT, on_delete=models.CASCADE, related_name="+")
    leaving_on = models.DateField()
    returning_on = models.DateField()
    reason = models.CharField(max_length=200)
    collected_by = models.CharField("Who is collecting", max_length=120, blank=True)
    status = models.CharField(max_length=10, default=REQUESTED)
    left_at = models.DateTimeField(null=True, blank=True)
    returned_at = models.DateTimeField(null=True, blank=True)
    recorded_by = models.ForeignKey(USER, null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-leaving_on"]


class BoardingVisit(TenantScopedModel):
    student = models.ForeignKey(STUDENT, on_delete=models.CASCADE, related_name="+")
    visitor_name = models.CharField(max_length=120)
    relationship = models.CharField(max_length=60, blank=True)
    phone = models.CharField(max_length=20, blank=True)
    arrived_at = models.DateTimeField(null=True, blank=True)
    left_at = models.DateTimeField(null=True, blank=True)
    recorded_by = models.ForeignKey(USER, null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["left_at", "-arrived_at"]


class BoardingWelfare(TenantScopedModel):
    student = models.ForeignKey(STUDENT, on_delete=models.CASCADE, related_name="+")
    concern = models.CharField(max_length=300)
    action = models.CharField("Action taken", max_length=300, blank=True)
    follow_up_on = models.DateField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    recorded_by = models.ForeignKey(USER, null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["closed_at", "-created_at"]


class BoardingFee(TenantScopedModel):
    house = models.OneToOneField(House, on_delete=models.CASCADE, related_name="fee")
    amount_kobo = models.BigIntegerField("Fee per term (₦)")
    last_billed_term = models.ForeignKey("academics.Term", null=True, blank=True, on_delete=models.SET_NULL,
                                         related_name="+", editable=False)


# ---------------------------------------------------------------- Facilities
class Building(TenantScopedModel):
    KINDS = [("classroom", "Classroom block"), ("lab", "Laboratory"), ("hostel", "Hostel"), ("office", "Offices"),
             ("hall", "Hall"), ("library", "Library"), ("sports", "Sports"), ("other", "Other")]
    name = models.CharField(max_length=100)
    kind = models.CharField(max_length=10, choices=KINDS, default="classroom")
    floors = models.PositiveSmallIntegerField(default=1)
    notes = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class Space(TenantScopedModel):
    KINDS = [("classroom", "Classroom"), ("lab", "Laboratory"), ("office", "Office"), ("store", "Store room"),
             ("toilet", "Toilet"), ("other", "Other")]
    building = models.ForeignKey(Building, on_delete=models.CASCADE, related_name="spaces")
    name = models.CharField(max_length=80)
    kind = models.CharField(max_length=10, choices=KINDS, default="classroom")
    capacity = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["building__name", "name"]

    def __str__(self):
        return f"{self.building.name} · {self.name}"


class Asset(TenantScopedModel):
    CATEGORIES = [("equipment", "Equipment"), ("furniture", "Furniture"), ("ict", "Computers & ICT"),
                  ("lab", "Lab equipment"), ("sports", "Sports equipment"), ("generator", "Generator / power"),
                  ("vehicle", "Vehicle"), ("other", "Other")]
    CONDITIONS = [("good", "Good"), ("fair", "Fair"), ("poor", "Poor"), ("broken", "Broken"),
                  ("disposed", "Disposed")]
    name = models.CharField(max_length=120)
    tag = models.CharField("Asset tag", max_length=12, default=_tag, editable=False)
    category = models.CharField(max_length=10, choices=CATEGORIES, default="equipment")
    location = models.ForeignKey(Space, null=True, blank=True, on_delete=models.SET_NULL, related_name="assets")
    quantity = models.PositiveIntegerField(default=1)
    condition = models.CharField(max_length=9, choices=CONDITIONS, default="good")
    purchased_on = models.DateField(null=True, blank=True)
    cost_kobo = models.BigIntegerField(default=0)
    custodian = models.ForeignKey(USER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["category", "name"]
        constraints = [models.UniqueConstraint(fields=["school", "tag"], name="uniq_asset_tag")]

    def __str__(self):
        return f"{self.name} ({self.tag})"


class PreventiveTask(TenantScopedModel):
    title = models.CharField(max_length=160, help_text="e.g. Service the generator")
    asset = models.ForeignKey(Asset, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    every_days = models.PositiveSmallIntegerField("Every (days)", default=90)
    next_due = models.DateField()
    last_done = models.DateField(null=True, blank=True, editable=False)
    assigned_to = models.ForeignKey(USER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["next_due"]


class Inspection(TenantScopedModel):
    RATINGS = [("good", "Good"), ("attention", "Needs attention"), ("unsafe", "Unsafe")]
    area = models.CharField(max_length=160, help_text="e.g. Science lab, fire extinguishers, kitchen")
    inspected_on = models.DateField()
    rating = models.CharField(max_length=10, choices=RATINGS, default="good")
    findings = models.TextField(blank=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
    inspector = models.ForeignKey(USER, null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-inspected_on"]


# ---------------------------------------------------------------- Health (restricted)
class MedicationGiven(TenantScopedModel):
    student = models.ForeignKey(STUDENT, on_delete=models.CASCADE, related_name="+")
    medicine = models.CharField(max_length=120)
    dose = models.CharField(max_length=60)
    given_at = models.DateTimeField(null=True, blank=True)
    parent_consent = models.BooleanField("Parent's consent on file", default=False)
    notes = models.CharField(max_length=200, blank=True)
    given_by = models.ForeignKey(USER, null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-given_at"]


class NurseNote(TenantScopedModel):
    student = models.ForeignKey(STUDENT, on_delete=models.CASCADE, related_name="+")
    note = models.TextField()
    by = models.ForeignKey(USER, null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-created_at"]


class WelfareCase(TenantScopedModel):
    OPEN, MONITORING, CLOSED = "open", "monitoring", "closed"
    CATEGORIES = [("wellbeing", "Wellbeing"), ("family", "Family circumstances"), ("attendance", "Attendance"),
                  ("bullying", "Bullying"), ("health", "Health"), ("other", "Other")]
    student = models.ForeignKey(STUDENT, on_delete=models.CASCADE, related_name="+")
    category = models.CharField(max_length=10, choices=CATEGORIES)
    concern = models.TextField()
    plan = models.TextField("Plan / next steps", blank=True)
    lead = models.ForeignKey(USER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    status = models.CharField(max_length=10, default=OPEN)
    opened_by = models.ForeignKey(USER, null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["status", "-created_at"]


class SupportPlan(TenantScopedModel):
    student = models.ForeignKey(STUDENT, on_delete=models.CASCADE, related_name="+")
    need = models.CharField("Need / condition", max_length=200)
    plan = models.TextField("What staff should do")
    review_on = models.DateField(null=True, blank=True)
    written_by = models.ForeignKey(USER, null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["review_on"]


# ---------------------------------------------------------------- Security
class Incident(TenantScopedModel):
    KINDS = [("accident", "Accident / injury"), ("fight", "Fight"), ("theft", "Theft / loss"),
             ("trespass", "Trespass / intruder"), ("damage", "Damage"), ("fire", "Fire"), ("other", "Other")]
    title = models.CharField(max_length=160)
    kind = models.CharField(max_length=10, choices=KINDS)
    occurred_at = models.DateTimeField(null=True, blank=True)
    location = models.CharField(max_length=120, blank=True)
    description = models.TextField()
    people_involved = models.CharField(max_length=300, blank=True)
    action_taken = models.TextField(blank=True)
    status = models.CharField(max_length=8, default="open")
    reported_by = models.ForeignKey(USER, null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["status", "-occurred_at"]


class EmergencyProcedure(TenantScopedModel):
    KINDS = [("fire", "Fire"), ("evacuation", "Evacuation"), ("lockdown", "Lockdown / intruder"),
             ("medical", "Medical emergency"), ("weather", "Storm / flood"), ("other", "Other")]
    title = models.CharField(max_length=160)
    kind = models.CharField(max_length=10, choices=KINDS)
    steps = models.TextField(help_text="One step per line")
    assembly_point = models.CharField(max_length=120, blank=True)
    contacts = models.CharField("Emergency numbers", max_length=200, blank=True)
    last_drill_on = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ["kind", "title"]


# ---------------------------------------------------------------- HR
class JobOpening(TenantScopedModel):
    title = models.CharField(max_length=160)
    department = models.CharField(max_length=80, blank=True)
    description = models.TextField(blank=True)
    closes_on = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=8, default="open")

    class Meta:
        ordering = ["status", "-created_at"]

    def __str__(self):
        return self.title


class Applicant(TenantScopedModel):
    STAGES = [("applied", "Applied"), ("shortlisted", "Shortlisted"), ("interview", "Interview"),
              ("offered", "Offered"), ("hired", "Hired"), ("rejected", "Not successful")]
    opening = models.ForeignKey(JobOpening, on_delete=models.CASCADE, related_name="applicants")
    name = models.CharField(max_length=120)
    phone = models.CharField(max_length=20, blank=True)
    email = models.EmailField(blank=True)
    qualifications = models.CharField(max_length=300, blank=True)
    stage = models.CharField(max_length=12, choices=STAGES, default="applied")
    notes = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["opening", "stage", "name"]


class Contract(TenantScopedModel):
    KINDS = [("permanent", "Permanent"), ("contract", "Fixed-term contract"), ("part_time", "Part-time"),
             ("probation", "Probation"), ("nysc", "NYSC corps member"), ("intern", "Intern")]
    staff = models.ForeignKey(USER, on_delete=models.CASCADE, related_name="+")
    kind = models.CharField(max_length=10, choices=KINDS)
    job_title = models.CharField(max_length=120)
    start_date = models.DateField()
    end_date = models.DateField(null=True, blank=True)
    notes = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["end_date"]


class Benefit(TenantScopedModel):
    staff = models.ForeignKey(USER, on_delete=models.CASCADE, related_name="+")
    name = models.CharField(max_length=120, help_text="e.g. Health insurance (HMO), housing, free tuition for a child")
    value_kobo = models.BigIntegerField("Value per month (₦)", default=0)
    notes = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["staff__full_name", "name"]


class PerformanceReview(TenantScopedModel):
    staff = models.ForeignKey(USER, on_delete=models.CASCADE, related_name="+")
    period = models.CharField(max_length=60, help_text="e.g. First term 2026/2027")
    rating = models.PositiveSmallIntegerField("Overall rating (1–5)", default=3)
    strengths = models.TextField(blank=True)
    improvements = models.TextField("Areas to improve", blank=True)
    goals = models.TextField("Goals for next period", blank=True)
    reviewer = models.ForeignKey(USER, null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-created_at"]


class Training(TenantScopedModel):
    staff = models.ForeignKey(USER, on_delete=models.CASCADE, related_name="+")
    title = models.CharField(max_length=160)
    provider = models.CharField(max_length=120, blank=True)
    attended_on = models.DateField()
    hours = models.PositiveSmallIntegerField(default=0)
    certificate = models.CharField("Certificate / reference", max_length=120, blank=True)

    class Meta:
        ordering = ["-attended_on"]


# ---------------------------------------------------------------- Procurement
class Supplier(TenantScopedModel):
    name = models.CharField(max_length=140)
    contact_person = models.CharField(max_length=120, blank=True)
    phone = models.CharField(max_length=20, blank=True)
    email = models.EmailField(blank=True)
    supplies = models.CharField("What they supply", max_length=200, blank=True)
    address = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class Budget(TenantScopedModel):
    name = models.CharField(max_length=120, help_text="e.g. Science lab, ICT, Sports")
    period = models.CharField(max_length=60, help_text="e.g. 2026/2027 session")
    amount_kobo = models.BigIntegerField("Budget (₦)")

    class Meta:
        ordering = ["period", "name"]

    def __str__(self):
        return f"{self.name} ({self.period})"


# ---------------------------------------------------------------- Clubs
class ClubSession(TenantScopedModel):
    KINDS = [("training", "Training / practice"), ("meeting", "Meeting"), ("match", "Match / game"),
             ("trip", "Trip / outing")]
    club = models.ForeignKey(Club, on_delete=models.CASCADE, related_name="sessions")
    kind = models.CharField(max_length=8, choices=KINDS, default="training")
    date = models.DateField()
    start_time = models.TimeField(null=True, blank=True)
    venue = models.CharField(max_length=120, blank=True)
    notes = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-date"]


class Competition(TenantScopedModel):
    club = models.ForeignKey(Club, on_delete=models.CASCADE, related_name="competitions")
    name = models.CharField(max_length=160)
    date = models.DateField()
    venue = models.CharField(max_length=120, blank=True)
    opponent = models.CharField("Opponent(s)", max_length=160, blank=True)
    result = models.CharField(max_length=120, blank=True, help_text="e.g. Won 2–1, 3rd place")

    class Meta:
        ordering = ["-date"]


class Achievement(TenantScopedModel):
    LEVELS = [("school", "School"), ("local", "Local government"), ("state", "State"), ("national", "National"),
              ("international", "International")]
    club = models.ForeignKey(Club, null=True, blank=True, on_delete=models.SET_NULL, related_name="achievements")
    student = models.ForeignKey(STUDENT, null=True, blank=True, on_delete=models.CASCADE, related_name="+",
                                help_text="Leave empty for a team achievement")
    title = models.CharField(max_length=160)
    level = models.CharField(max_length=14, choices=LEVELS, default="school")
    date = models.DateField()

    class Meta:
        ordering = ["-date"]


# ---------------------------------------------------------------- Certificates & alumni
class AlumniProfile(TenantScopedModel):
    student = models.OneToOneField(STUDENT, on_delete=models.CASCADE, related_name="alumni_profile")
    graduation_year = models.PositiveSmallIntegerField()
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=20, blank=True)
    now_doing = models.CharField("Now studying / working at", max_length=160, blank=True)
    may_contact = models.BooleanField("Agrees to be contacted by the school", default=False)

    class Meta:
        ordering = ["-graduation_year"]


class AlumniEvent(TenantScopedModel):
    title = models.CharField(max_length=160)
    date = models.DateField()
    venue = models.CharField(max_length=160, blank=True)
    details = models.TextField(blank=True)

    class Meta:
        ordering = ["-date"]
