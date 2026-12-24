import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.db import models
from django.utils import timezone

from apps.core.models import TimeStampedModel


class UserManager(BaseUserManager):
    use_in_migrations = True

    def _create_user(self, email, password, **extra):
        if not email:
            raise ValueError("Email is required")
        email = self.normalize_email(email).lower()
        user = self.model(email=email, **extra)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(self, email, password=None, **extra):
        extra.setdefault("is_staff", False)
        extra.setdefault("is_superuser", False)
        return self._create_user(email, password, **extra)

    def create_superuser(self, email, password=None, **extra):
        extra.setdefault("is_staff", True)
        extra.setdefault("is_superuser", True)
        extra.setdefault("is_platform_admin", True)
        from django.utils import timezone
        extra.setdefault("email_verified_at", timezone.now())  # created by the operator on the server
        return self._create_user(email, password, **extra)


class User(AbstractUser):
    """A person. One user can belong to several schools through Membership."""

    username = None
    email = models.EmailField(unique=True)
    full_name = models.CharField(max_length=150)
    phone = models.CharField(max_length=30, blank=True)
    photo = models.ForeignKey("core.StoredFile", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    language = models.CharField("Language", max_length=5, default="en",
                                choices=[("en", "English"), ("yo", "Yorùbá"), ("ig", "Igbo"), ("ha", "Hausa")])
    # Platform (Super Admin Console) access. Never granted through school roles.
    is_platform_admin = models.BooleanField(default=False)
    email_verified_at = models.DateTimeField(null=True, blank=True)
    # Two-step sign-in (TOTP). Secret is encrypted at rest (see accounts/twofactor.py).
    totp_secret_enc = models.TextField(blank=True)
    totp_enabled_at = models.DateTimeField(null=True, blank=True)
    recovery_code_hashes = models.JSONField(default=list, blank=True)
    last_seen_at = models.DateTimeField(null=True, blank=True, db_index=True)

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["full_name"]

    objects = UserManager()

    def __str__(self):
        return self.full_name or self.email

    @property
    def has_2fa(self):
        return self.totp_enabled_at is not None

    @property
    def is_platform_owner(self):
        owner = settings.PLATFORM_OWNER_EMAIL
        return bool(owner) and self.is_platform_admin and self.email.lower() == owner


class Permission(models.Model):
    """A permission code such as "finance.view" or "users.manage". Seeded from the
    navigation registry; assigned to roles in the database."""

    code = models.CharField(max_length=80, unique=True)
    description = models.CharField(max_length=200)

    class Meta:
        ordering = ["code"]

    def __str__(self):
        return self.code


class Role(TimeStampedModel):
    """A school-scoped role. System roles are created from templates when a
    school is provisioned; schools may later add custom roles."""

    school = models.ForeignKey("tenants.School", on_delete=models.CASCADE, related_name="roles")
    key = models.SlugField(max_length=50)
    name = models.CharField(max_length=80)
    is_system = models.BooleanField(default=False)
    permissions = models.ManyToManyField(Permission, blank=True, related_name="roles")
    # Template permission codes this role has already been offered by updates.
    # A code the school removes stays here, so later deploys never re-add it.
    offered_codes = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["school", "key"], name="uniq_role_key_per_school")]

    def __str__(self):
        return f"{self.name} ({self.school})"


class Membership(TimeStampedModel):
    """Links a user to a school with exactly one role."""

    ACTIVE = "active"
    REMOVED = "removed"
    # Joined with a staff join code that needs approval. A pending member has NO
    # access: TenantMiddleware and every other check only accept ACTIVE.
    PENDING = "pending"
    STATUS_CHOICES = [(ACTIVE, "Active"), (REMOVED, "Removed"), (PENDING, "Waiting for approval")]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="memberships")
    school = models.ForeignKey("tenants.School", on_delete=models.CASCADE, related_name="memberships")
    role = models.ForeignKey(Role, on_delete=models.PROTECT, related_name="memberships")
    # The single protected owner of the school. Cannot be removed or demoted.
    is_head = models.BooleanField(default=False)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=ACTIVE, db_index=True)
    # The staff join code this person used (for "how many joined with it").
    joined_with = models.ForeignKey("accounts.StaffJoinCode", null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="memberships")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "school"], name="uniq_membership_user_school"),
            models.UniqueConstraint(
                fields=["school"], condition=models.Q(is_head=True), name="one_head_per_school"
            ),
        ]

    def __str__(self):
        return f"{self.user} @ {self.school} ({self.role.name})"

    def permission_codes(self):
        if not hasattr(self, "_perm_cache"):
            self._perm_cache = frozenset(self.role.permissions.values_list("code", flat=True))
        return self._perm_cache

    def has_perm(self, code):
        return code in self.permission_codes()


def _invite_token():
    return secrets.token_urlsafe(32)


def _invite_expiry():
    return timezone.now() + timedelta(days=7)


class Invitation(TimeStampedModel):
    """Single-use, email-bound invitation into a school with a given role.
    Used for parents now (FamilyLink in Phase B adds guardian verification on top)
    and for any role an admin chooses."""

    school = models.ForeignKey("tenants.School", on_delete=models.CASCADE, related_name="invitations")
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=30, blank=True, help_text="For invitations sent by SMS/WhatsApp")
    role = models.ForeignKey(Role, on_delete=models.CASCADE, related_name="invitations")
    token = models.CharField(max_length=64, unique=True, default=_invite_token)
    invited_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    # When set, accepting the invitation links the new login to this record.
    guardian = models.ForeignKey("familylink.Guardian", null=True, blank=True, on_delete=models.CASCADE,
                                 related_name="invitations")
    student = models.ForeignKey("students.Student", null=True, blank=True, on_delete=models.CASCADE,
                                related_name="invitations")
    expires_at = models.DateTimeField(default=_invite_expiry)
    accepted_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Invite {self.contact} → {self.school} as {self.role.name}"

    @property
    def contact(self):
        return self.email or self.phone

    @property
    def is_usable(self):
        return self.accepted_at is None and self.revoked_at is None and self.expires_at > timezone.now()


class StaffJoinCode(TimeStampedModel):
    """A school's sign-up code for one staff role, e.g. DRV-7K2P for Bus Driver.

    Codes are unique across the platform, so the code alone identifies the school
    and the role. One per role, created the first time it is needed (off by
    default). The Teacher role's code value stays in School.teacher_join_code
    (so existing teachers' instructions keep working); its row here only holds the
    switches, and `code` is left empty. Never written to logs."""

    school = models.ForeignKey("tenants.School", on_delete=models.CASCADE, related_name="staff_join_codes")
    role = models.OneToOneField(Role, on_delete=models.CASCADE, related_name="join_code")
    code = models.CharField(max_length=12, unique=True, null=True, blank=True)
    active = models.BooleanField(default=False)
    requires_approval = models.BooleanField(default=True)
    rotated_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")

    class Meta:
        ordering = ["role__name"]

    def __str__(self):
        return f"Join code for {self.role.name} ({self.school})"

    @property
    def is_teacher(self):
        return self.role.key == "teacher"

    @property
    def value(self):
        """The code people type."""
        return self.school.teacher_join_code if self.is_teacher else (self.code or "")


class DataErasure(models.Model):
    """A school's request to clear its data ('start over') or close its account, carried out after a waiting
    period so anyone with admin rights can cancel it. Kept after the school is gone, as a record."""
    START_OVER, CLOSE = "start_over", "close"
    KINDS = [(START_OVER, "Start over (clear data, keep the account)"), (CLOSE, "Close the school account")]
    school = models.ForeignKey("tenants.School", null=True, on_delete=models.SET_NULL, related_name="erasures")
    school_name = models.CharField(max_length=200)
    kind = models.CharField(max_length=12, choices=KINDS)
    keep_staff = models.BooleanField(default=True)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    run_after = models.DateTimeField()
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancelled_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name="+")
    done_at = models.DateTimeField(null=True, blank=True)
    result = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    @property
    def pending(self):
        return self.cancelled_at is None and self.done_at is None
