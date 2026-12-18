import secrets

from django.core.validators import RegexValidator
from django.db import models

from apps.core.models import TimeStampedModel

hex_color = RegexValidator(r"^#[0-9a-fA-F]{6}$", "Use a hex colour like #1E40AF.")


def new_teacher_code():
    # 8 uppercase characters, no ambiguous letters — easy to read aloud in a staff meeting.
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "".join(secrets.choice(alphabet) for _ in range(8))


def new_referral_code():
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "R" + "".join(secrets.choice(alphabet) for _ in range(7))


def new_invite_token():
    return secrets.token_urlsafe(24)


class School(TimeStampedModel):
    """A tenant. Every school-owned record points here."""

    ACTIVE = "active"
    SUSPENDED = "suspended"
    STATUS_CHOICES = [(ACTIVE, "Active"), (SUSPENDED, "Suspended")]

    name = models.CharField(max_length=200)
    slug = models.SlugField(max_length=80, unique=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=ACTIVE, db_index=True)

    # School profile
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=30, blank=True)
    address = models.CharField(max_length=255, blank=True)
    state = models.CharField(max_length=60, blank=True)
    country = models.CharField(max_length=60, default="Nigeria")

    # Configuration
    currency = models.CharField(max_length=3, default="NGN")
    timezone = models.CharField(max_length=64, default="Africa/Lagos")
    primary_color = models.CharField(max_length=7, default="#1E40AF", validators=[hex_color])
    motto = models.CharField(max_length=200, blank=True)
    logo = models.ForeignKey("core.StoredFile", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    # Admission numbers: "<prefix><year>/<seq>", e.g. "KMC/2026/0001". Sequence is
    # incremented under a row lock so two registrations never get the same number.
    admission_number_prefix = models.CharField(max_length=20, blank=True)
    next_admission_seq = models.PositiveIntegerField(default=1)
    # How many days back teachers may still change a register (managers are exempt).
    require_money_2fa = models.BooleanField(
        "Require two-step sign-in for staff who handle money", default=False,
        help_text="Finance and Campus Store staff must turn on two-step sign-in before opening those pages.")
    attendance_edit_days = models.PositiveSmallIntegerField(
        default=7, help_text="Teachers can change registers up to this many days back. Administrators can always correct them.")

    # Join credentials (rotatable; never written to logs)
    teacher_join_code = models.CharField(max_length=12, unique=True, default=new_teacher_code)
    admin_invite_token = models.CharField(max_length=64, unique=True, default=new_invite_token)

    # Growth: demo schools never send real messages; referrals earn a free month.
    is_demo = models.BooleanField(default=False, db_index=True)
    referral_code = models.CharField(max_length=12, unique=True, default=new_referral_code)
    referred_by = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="referred_schools")
    setup_dismissed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

    @property
    def is_active(self):
        return self.status == self.ACTIVE

    def rotate_teacher_code(self):
        self.teacher_join_code = new_teacher_code()
        self.save(update_fields=["teacher_join_code", "updated_at"])

    def rotate_admin_invite(self):
        self.admin_invite_token = new_invite_token()
        self.save(update_fields=["admin_invite_token", "updated_at"])
