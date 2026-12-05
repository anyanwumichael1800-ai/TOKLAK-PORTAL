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

    class Meta:
        ordering = ["status", "-created_at"]
