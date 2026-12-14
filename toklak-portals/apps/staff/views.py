import csv
from decimal import Decimal, InvalidOperation

from django import forms
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpResponse
from django.views.decorators.http import require_POST
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from apps.accounts.decorators import require_perm, school_required

from apps.core.money import MoneyError, to_kobo

from . import services
from .models import PayrollRun, Payslip, StaffProfile

MONEY = ("basic_kobo", "housing_kobo", "transport_kobo", "other_allowance_kobo")


class ProfileForm(forms.ModelForm):
    account_number = forms.CharField(required=False, max_length=10, label="Bank account number (NUBAN)",
                                     help_text="Stored encrypted. Leave blank to keep the current one.")
    pension_pin = forms.CharField(required=False, max_length=20, label="Pension RSA PIN",
                                  help_text="Stored encrypted. Leave blank to keep.")
    tax_id = forms.CharField(required=False, max_length=20, label="Tax ID", help_text="Stored encrypted. Leave blank to keep.")

    class Meta:
        model = StaffProfile
        fields = ["staff_number", "job_title", "department", "employment_type", "date_employed", "qualifications",
                  "next_of_kin", "bank_name", "pension_administrator", *MONEY, "is_active"]
        widgets = {"date_employed": forms.DateInput(attrs={"type": "date"}),
                   "qualifications": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for f in MONEY:
            old = self.fields[f]
            self.fields[f] = forms.CharField(label=f"{old.label} (₦)", required=False,
                                             initial=(getattr(self.instance, f) or 0) / 100)

    def clean(self):
        data = super().clean()
        for f in MONEY:
            try:
                data[f] = to_kobo(str(data.get(f) or "0"))
            except MoneyError as exc:
                self.add_error(f, str(exc))
        if data.get("account_number") and not (data["account_number"].isdigit() and len(data["account_number"]) == 10):
            self.add_error("account_number", "A NUBAN account number has 10 digits.")
        return data


@require_perm("teachers_staff.view")
def home(request):
    members = list(services.staff_members(request.school))
    profiles = {p.user_id: p for p in StaffProfile.objects.filter(school=request.school)}
    return render(request, "staff/home.html", {"rows": [(m, profiles.get(m.user_id)) for m in members],
                                               "hr": request.membership.has_perm("hr.manage"),
                                               "payroll": request.membership.has_perm("payroll.manage")})


@require_perm("hr.manage")
@require_POST
def photo(request, user_id):
    """HR can add or change a staff member's picture (e.g. for ID cards)."""
    from apps.core import photos
    from apps.core.files import FileRejected
    m = get_object_or_404(services.staff_members(request.school), user_id=user_id)
    try:
        if request.POST.get("remove"):
            photos.remove_photo(m.user, purpose="avatar", school=request.school, request=request)
        else:
            photos.set_photo(m.user, request.FILES.get("photo"), purpose="avatar", school=request.school,
                             by=request.user, request=request)
        messages.success(request, "Picture saved.")
    except FileRejected as exc:
        messages.error(request, str(exc))
    return redirect("staff:edit", user_id=user_id)


@require_perm("hr.manage")
def edit(request, user_id):
    m = get_object_or_404(services.staff_members(request.school), user_id=user_id)
    profile = services.profile_for(request.school, m.user)
    form = ProfileForm(request.POST or None, instance=profile)
    if request.method == "POST" and form.is_valid():
        data = {k: form.cleaned_data[k] for k in ProfileForm.Meta.fields}
        try:
            services.save_profile(membership=request.membership, profile=profile, data=data, request=request,
                                  secrets={k: form.cleaned_data.get(k) for k in ("account_number", "pension_pin", "tax_id")})
        except services.StaffError as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, "Staff record saved.")
            return redirect("staff:home")
    return render(request, "staff/edit.html", {"form": form, "m": m, "profile": profile})


@school_required
def me(request):
    if request.membership.role.key in services.NON_STAFF:
        raise PermissionDenied
    profile = StaffProfile.objects.filter(school=request.school, user=request.user).first()
    slips = Payslip.objects.filter(school=request.school, staff__user=request.user, run__status=PayrollRun.APPROVED) \
        .select_related("run")
    return render(request, "staff/me.html", {"p": profile, "slips": slips})


def _bands_from(text):
    bands = []
    for line in text.replace(",", "\n").splitlines():
        if not line.strip():
            continue
        try:
            upper, rate = [x.strip() for x in line.split(":")]
            bands.append([None if upper.lower() in ("", "rest", "above") else float(upper.replace("₦", "")),
                          float(rate.rstrip("%"))])
        except (ValueError, InvalidOperation) as exc:
            raise services.StaffError(f"Can't read band “{line.strip()}”. Use upper:rate, e.g. 800000:0") from exc
    return bands


@require_perm("payroll.manage")
def payroll(request):
    ps = services.settings_for(request.school)
    if request.method == "POST":
        try:
            if request.POST.get("action") == "settings":
                ps.pension_employee_pct = Decimal(request.POST.get("pension_employee_pct") or "8")
                ps.pension_employer_pct = Decimal(request.POST.get("pension_employer_pct") or "10")
                ps.nhf_pct = Decimal(request.POST.get("nhf_pct") or "0")
                ps.paye_bands = _bands_from(request.POST.get("paye_bands", ""))
                ps.save()
                from apps.core import audit
                audit.record("payroll.settings", request=request, school=request.school, summary="Payroll rates updated")
                messages.success(request, "Payroll rates saved.")
            else:
                run = services.prepare_run(membership=request.membership,
                                           month=services.first_of_month(request.POST.get("month", "")), request=request)
                return redirect("staff:run", pk=run.pk)
        except (services.StaffError, InvalidOperation) as exc:
            messages.error(request, str(exc))
        return redirect("staff:payroll")
    bands_text = "\n".join(f"{'rest' if u is None else int(u)}:{r:g}" for u, r in ps.paye_bands)
    return render(request, "staff/payroll.html", {"ps": ps, "bands_text": bands_text,
                                                  "runs": PayrollRun.objects.filter(school=request.school),
                                                  "this_month": timezone.localdate().strftime("%Y-%m")})


@require_perm("payroll.manage")
def run(request, pk):
    r = get_object_or_404(PayrollRun, pk=pk, school=request.school)
    if request.method == "POST":
        try:
            if request.POST.get("action") == "approve":
                services.approve(membership=request.membership, run=r, request=request)
                messages.success(request, "Payroll approved. Staff can now see their payslips.")
            elif request.POST.get("action") == "adjust":
                services.adjust(membership=request.membership,
                                payslip=get_object_or_404(Payslip, pk=request.POST.get("slip"), run=r),
                                amount_kobo=to_kobo(request.POST.get("amount") or "0"),
                                note=request.POST.get("note", ""), request=request)
                messages.success(request, "Payslip updated.")
        except (services.StaffError, MoneyError) as exc:
            messages.error(request, str(exc))
        return redirect("staff:run", pk=pk)
    if request.GET.get("export") == "bank":
        from apps.core import audit
        audit.record("payroll.bank_schedule_exported", request=request, school=request.school, target=r,
                     summary=f"Bank schedule downloaded for {r.month:%B %Y}")
        resp = HttpResponse(content_type="text/csv; charset=utf-8")
        resp["Content-Disposition"] = f'attachment; filename="bank-schedule-{r.month:%Y-%m}.csv"'
        resp.write("﻿")
        w = csv.writer(resp)
        w.writerow(["Staff", "Bank", "Account number", "Net pay (NGN)"])
        for p in r.payslips.select_related("staff__user"):
            w.writerow([p.staff.user.full_name or p.staff.user.email, p.staff.bank_name, p.staff.account_number,
                        f"{p.net_kobo / 100:.2f}"])
        return resp
    slips = list(r.payslips.select_related("staff__user"))
    clock_info = _clock_info(request.school, r.month, slips)
    totals = {k: sum(getattr(p, k) for p in slips) for k in ("gross_kobo", "pension_kobo", "employer_pension_kobo",
                                                             "paye_kobo", "nhf_kobo", "other_deductions_kobo", "net_kobo")}
    return render(request, "staff/run.html", {"r": r, "slips": slips, "totals": totals, "clock_info": clock_info,
                                              "no_bands": not services.settings_for(request.school).paye_bands})


@school_required
def payslip(request, pk):
    p = get_object_or_404(Payslip.objects.select_related("run", "staff__user"), pk=pk, school=request.school)
    manager = request.membership.has_perm("payroll.manage")
    if not manager and (p.staff.user_id != request.user.pk or p.run.status != PayrollRun.APPROVED):
        raise Http404
    _clock_info(request.school, p.run.month, [p])
    return render(request, "staff/payslip.html", {"p": p})


def _clock_info(school, month, slips):
    """For information only: each payslip's days absent and late arrivals that month from
    gate clocking (sets `slip.clock`). Nothing is deducted automatically."""
    from apps.billing.services import entitled
    if not slips or not entitled(school, "clocking"):
        return False
    from apps.clocking import services as clocking
    if not clocking.in_use(school):
        return False
    data = clocking.month_summary(school, month, user_ids=[p.staff.user_id for p in slips])
    for p in slips:
        p.clock = data.get(p.staff.user_id)
    return True


