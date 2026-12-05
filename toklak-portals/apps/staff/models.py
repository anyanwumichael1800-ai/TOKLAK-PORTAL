"""Staff records and payroll RECORDS (payslips). TOKLAK doesn't move money:
schools pay salaries through their bank and record the run here."""
import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.db import models

from apps.core.models import TenantScopedModel

USER = settings.AUTH_USER_MODEL


def _fernet():
    key = hashlib.sha256(("toklak-staff:" + settings.SECRET_KEY).encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def seal(text):
    return _fernet().encrypt(text.encode()).decode() if text else ""


def unseal(token):
    if not token:
        return ""
    try:
        return _fernet().decrypt(token.encode()).decode()
    except (InvalidToken, ValueError):
        return ""


class StaffProfile(TenantScopedModel):
    TYPES = [("full_time", "Full-time"), ("part_time", "Part-time"), ("contract", "Contract"),
             ("nysc", "NYSC corps member"), ("volunteer", "Volunteer")]
    user = models.ForeignKey(USER, on_delete=models.CASCADE, related_name="staff_profiles")
    staff_number = models.CharField(max_length=30, blank=True)
    job_title = models.CharField(max_length=80, blank=True)
    department = models.CharField(max_length=80, blank=True)
    employment_type = models.CharField(max_length=10, choices=TYPES, default="full_time")
    date_employed = models.DateField(null=True, blank=True)
    qualifications = models.TextField(blank=True)
    next_of_kin = models.CharField(max_length=160, blank=True)
    bank_name = models.CharField(max_length=60, blank=True)
    account_number_sealed = models.TextField(blank=True)  # encrypted at rest
    pension_pin_sealed = models.TextField(blank=True)     # encrypted at rest
    pension_administrator = models.CharField("Pension fund administrator", max_length=80, blank=True)
    tax_id_sealed = models.TextField(blank=True)          # encrypted at rest
    basic_kobo = models.BigIntegerField("Basic salary (monthly)", default=0)
    housing_kobo = models.BigIntegerField("Housing allowance", default=0)
    transport_kobo = models.BigIntegerField("Transport allowance", default=0)
    other_allowance_kobo = models.BigIntegerField("Other allowances", default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["school", "user"], name="one_staff_profile_per_school")]

    @property
    def account_number(self):
        return unseal(self.account_number_sealed)

    @property
    def account_masked(self):
        n = self.account_number
        return f"••••••{n[-4:]}" if n else ""


class PayrollSettings(TenantScopedModel):
    """Rates are the school's responsibility; confirm with an accountant."""
    pension_employee_pct = models.DecimalField(max_digits=5, decimal_places=2, default=8)
    pension_employer_pct = models.DecimalField(max_digits=5, decimal_places=2, default=10)
    nhf_pct = models.DecimalField("National Housing Fund % of basic", max_digits=5, decimal_places=2, default=0)
    paye_bands = models.JSONField(default=list, blank=True,
                                  help_text='Annual bands: [[upper limit in naira or null, rate %], ...]')


class PayrollRun(TenantScopedModel):
    DRAFT, APPROVED = "draft", "approved"
    month = models.DateField(help_text="First day of the month")
    status = models.CharField(max_length=10, default=DRAFT)
    created_by = models.ForeignKey(USER, null=True, on_delete=models.SET_NULL, related_name="+")
    approved_by = models.ForeignKey(USER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    note = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-month"]
        constraints = [models.UniqueConstraint(fields=["school", "month"], name="one_payroll_per_month")]


class Payslip(TenantScopedModel):
    run = models.ForeignKey(PayrollRun, on_delete=models.CASCADE, related_name="payslips")
    staff = models.ForeignKey(StaffProfile, on_delete=models.PROTECT, related_name="payslips")
    basic_kobo = models.BigIntegerField()
    allowances_kobo = models.BigIntegerField()
    gross_kobo = models.BigIntegerField()
    pension_kobo = models.BigIntegerField()
    employer_pension_kobo = models.BigIntegerField(default=0)
    nhf_kobo = models.BigIntegerField(default=0)
    paye_kobo = models.BigIntegerField()
    other_deductions_kobo = models.BigIntegerField(default=0)
    deduction_note = models.CharField(max_length=200, blank=True)
    net_kobo = models.BigIntegerField()

    class Meta:
        ordering = ["staff__user__full_name"]
