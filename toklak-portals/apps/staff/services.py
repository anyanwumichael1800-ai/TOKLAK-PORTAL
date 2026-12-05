"""Staff records and payroll calculations (records only).

Pension (Pension Reform Act 2014 default minimums: employee 8%, employer 10%) is
worked on monthly emoluments = basic + housing + transport. PAYE uses the
school's own annual tax bands (set with their accountant; Nigeria's rules
changed in 2025/2026), applied to (gross − employee pension − NHF) × 12.
If no bands are set, PAYE is 0 and the payroll page says so.
"""
import datetime
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.urls import reverse

from apps.accounts.models import Membership
from apps.core import audit
from apps.notifications.services import notify

from .models import PayrollRun, PayrollSettings, Payslip, StaffProfile, seal

NON_STAFF = ("parent", "student")


class StaffError(Exception):
    pass


def settings_for(school):
    obj, _ = PayrollSettings.objects.get_or_create(school=school)
    return obj


def staff_members(school):
    return Membership.objects.filter(school=school, status=Membership.ACTIVE).exclude(
        role__key__in=NON_STAFF).select_related("user", "role").order_by("user__full_name")


def profile_for(school, user):
    p, _ = StaffProfile.objects.get_or_create(school=school, user=user)
    return p


@transaction.atomic
def save_profile(*, membership, profile, data, secrets=None, request=None):
    if not membership.has_perm("hr.manage") or profile.school_id != membership.school_id:
        raise StaffError("Only HR can edit staff records.")
    for k, v in data.items():
        setattr(profile, k, v)
    for field, value in (secrets or {}).items():  # account number, pension PIN, tax ID
        if value is not None and value != "":
            setattr(profile, f"{field}_sealed", seal(str(value).strip()[:40]))
    profile.save()
    changed_secret = any(v for v in (secrets or {}).values())
    audit.record("staff.profile_saved", request=request, school=profile.school, target=profile,
                 summary=f"Staff record updated: {profile.user.full_name or profile.user.email}"
                         f"{' (bank/pension/tax details changed)' if changed_secret else ''}")
    return profile


def _k(v):
    return int(Decimal(v).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def annual_tax(taxable_naira, bands):
    """Progressive tax on an annual amount (naira) with bands [[upper or None, rate%], ...]."""
    tax, lower = Decimal(0), Decimal(0)
    for upper, rate in bands:
        if taxable_naira <= lower:
            break
        top = Decimal(str(upper)) if upper is not None else taxable_naira
        portion = min(taxable_naira, top) - lower
        if portion > 0:
            tax += portion * Decimal(str(rate)) / 100
        if upper is None:
            break
        lower = top
    return tax


def compute(profile, ps):
    basic, housing, transport, other = (Decimal(x) for x in (profile.basic_kobo, profile.housing_kobo,
                                                              profile.transport_kobo, profile.other_allowance_kobo))
    gross = basic + housing + transport + other
    emoluments = basic + housing + transport
    pension = emoluments * ps.pension_employee_pct / 100
    employer = emoluments * ps.pension_employer_pct / 100
    nhf = basic * ps.nhf_pct / 100
    taxable_annual_naira = max(Decimal(0), (gross - pension - nhf) * 12 / 100)
    paye = annual_tax(taxable_annual_naira, ps.paye_bands or []) * 100 / 12 if ps.paye_bands else Decimal(0)
    return {"basic_kobo": _k(basic), "allowances_kobo": _k(housing + transport + other), "gross_kobo": _k(gross),
            "pension_kobo": _k(pension), "employer_pension_kobo": _k(employer), "nhf_kobo": _k(nhf),
            "paye_kobo": _k(paye), "net_kobo": _k(gross - pension - nhf - paye)}


def _require(m):
    if not m.has_perm("payroll.manage"):
        raise StaffError("You can't manage payroll.")


@transaction.atomic
def prepare_run(*, membership, month, request=None):
    _require(membership)
    month = month.replace(day=1)
    if PayrollRun.objects.filter(school=membership.school, month=month).exists():
        raise StaffError(f"Payroll for {month:%B %Y} already exists.")
    ps = settings_for(membership.school)
    run = PayrollRun.objects.create(school=membership.school, month=month, created_by=membership.user)
    n = 0
    for p in StaffProfile.objects.filter(school=membership.school, is_active=True, basic_kobo__gt=0):
        Payslip.objects.create(school=run.school, run=run, staff=p, **compute(p, ps))
        n += 1
    audit.record("payroll.prepared", request=request, school=run.school, target=run,
                 summary=f"Payroll {month:%B %Y} prepared for {n} staff")
    return run


@transaction.atomic
def adjust(*, membership, payslip, amount_kobo, note, request=None):
    _require(membership)
    p = Payslip.objects.select_for_update().select_related("run").get(pk=payslip.pk, school=membership.school)
    if p.run.status != PayrollRun.DRAFT:
        raise StaffError("This payroll is approved; it can't change.")
    if amount_kobo < 0 or not note.strip():
        raise StaffError("Enter a deduction (₦0 or more) and a reason, e.g. salary advance.")
    p.other_deductions_kobo, p.deduction_note = amount_kobo, note.strip()[:200]
    p.net_kobo = p.gross_kobo - p.pension_kobo - p.nhf_kobo - p.paye_kobo - amount_kobo
    if p.net_kobo < 0:
        raise StaffError("Deductions can't be more than pay.")
    p.save(update_fields=["other_deductions_kobo", "deduction_note", "net_kobo", "updated_at"])
    audit.record("payroll.adjusted", request=request, school=p.school, target=p,
                 summary=f"{p.staff.user.email}: other deductions ₦{amount_kobo / 100:,.2f} ({note[:60]})")


@transaction.atomic
def approve(*, membership, run, request=None):
    _require(membership)
    run = PayrollRun.objects.select_for_update().get(pk=run.pk, school=membership.school)
    if run.status != PayrollRun.DRAFT:
        raise StaffError("Already approved.")
    if run.created_by_id == membership.user_id and Membership.objects.filter(
            school=run.school, status=Membership.ACTIVE).exclude(user=membership.user).filter(
            role__permissions__code="payroll.manage").exists():
        raise StaffError("Someone other than the person who prepared it must approve the payroll.")
    run.status, run.approved_by = PayrollRun.APPROVED, membership.user
    run.save(update_fields=["status", "approved_by", "updated_at"])
    for p in run.payslips.select_related("staff__user"):
        notify([p.staff.user], school=run.school, category="account", title=f"Payslip ready: {run.month:%B %Y}",
               body="Open TOKLAK to view it.", url=reverse("staff:payslip", args=[p.pk]),
               dedupe_key=f"payslip:{p.pk}")
    audit.record("payroll.approved", request=request, school=run.school, target=run,
                 summary=f"Payroll {run.month:%B %Y} approved ({run.payslips.count()} payslips)")
    return run


def first_of_month(text):
    try:
        return datetime.date.fromisoformat(f"{text}-01" if len(text) == 7 else text).replace(day=1)
    except ValueError as exc:
        raise StaffError("Month must look like 2026-12.") from exc
