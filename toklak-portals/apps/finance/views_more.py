import csv
import datetime

from django.contrib import messages
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from apps.academics.access import current_term
from apps.academics.models import Term
from apps.accounts.decorators import require_perm
from apps.core.money import MoneyError, to_kobo

from . import more
from .models import Expense, Income, JournalEntry, PaymentClaim, StatementLine
from .services import FinanceError


def _d(v, default):
    try:
        return datetime.date.fromisoformat(v) if v else default
    except ValueError:
        return default


@require_perm("finance.manage")
def claims(request):
    if request.method == "POST":
        c = get_object_or_404(PaymentClaim, pk=request.POST.get("claim"), school=request.school)
        try:
            more.decide_claim(membership=request.membership, claim=c, verify=request.POST.get("action") == "verify",
                              note=request.POST.get("note", ""), request=request)
            messages.success(request, "Payment confirmed and receipt sent." if c.status != "pending" and
                             request.POST.get("action") == "verify" else "Saved.")
        except FinanceError as exc:
            messages.error(request, str(exc))
        return redirect("finance:claims")
    qs = PaymentClaim.objects.filter(school=request.school).select_related("invoice__student", "submitted_by", "proof")
    return render(request, "finance/claims.html", {"tab": "claims", "pending": qs.filter(status="pending"),
                                                   "done": qs.exclude(status="pending")[:40]})


@require_perm("finance.manage")
def income(request):
    if request.method == "POST":
        try:
            if request.POST.get("action") == "reverse":
                i = get_object_or_404(Income, pk=request.POST.get("income"), school=request.school)
                more.reverse_income(membership=request.membership, income=i, reason=request.POST.get("reason", ""),
                                    request=request)
            else:
                more.record_income(membership=request.membership, category=request.POST.get("category", ""),
                                   description=request.POST.get("description", ""),
                                   amount_kobo=to_kobo(request.POST.get("amount", "")),
                                   received_on=_d(request.POST.get("received_on"), timezone.localdate()),
                                   reference=request.POST.get("reference", ""), request=request)
            messages.success(request, "Saved.")
        except (FinanceError, MoneyError) as exc:
            messages.error(request, str(exc))
        return redirect("finance:income")
    return render(request, "finance/income.html", {"tab": "income", "items": Income.objects.filter(
        school=request.school)[:100], "categories": Income.CATEGORIES, "today": timezone.localdate()})


@require_perm("finance.manage")
def budgets(request):
    terms = Term.objects.filter(school=request.school).select_related("academic_year").order_by(
        "-academic_year__start_date", "-order")
    term = terms.filter(pk=request.GET.get("term") or request.POST.get("term") or 0).first() or current_term(request.school)
    if request.method == "POST" and term:
        try:
            more.set_budget(membership=request.membership, term=term, category=request.POST.get("category", ""),
                            amount_kobo=to_kobo(request.POST.get("amount", "0")), request=request)
            messages.success(request, "Budget saved.")
        except (FinanceError, MoneyError) as exc:
            messages.error(request, str(exc))
        return redirect(f"{request.path}?term={term.pk}")
    return render(request, "finance/budgets.html", {"tab": "budgets", "terms": terms, "term": term,
                                                    "rows": more.budget_report(request.school, term),
                                                    "categories": Expense.CATEGORIES})


@require_perm("finance.manage")
def ledger(request):
    today = timezone.localdate()
    start = _d(request.GET.get("from"), today.replace(day=1) - datetime.timedelta(days=90))
    end = _d(request.GET.get("to"), today)
    if request.method == "POST":
        try:
            more.add_journal(membership=request.membership, entry_date=_d(request.POST.get("entry_date"), today),
                             direction=request.POST.get("direction", ""), account=request.POST.get("account", ""),
                             description=request.POST.get("description", ""),
                             amount_kobo=to_kobo(request.POST.get("amount", "")), request=request)
            messages.success(request, "Journal entry saved.")
        except (FinanceError, MoneyError) as exc:
            messages.error(request, str(exc))
        return redirect(f"{request.path}?from={start}&to={end}")
    rows = more.ledger(request.school, start, end)
    if request.GET.get("export") == "csv":
        resp = HttpResponse(content_type="text/csv; charset=utf-8")
        resp["Content-Disposition"] = f'attachment; filename="ledger-{start}-{end}.csv"'
        resp.write("\ufeff")
        w = csv.writer(resp)
        w.writerow(["Date", "Description", "Account / method", "Money in (₦)", "Money out (₦)", "Running balance (₦)"])
        for r in rows:
            w.writerow([r["date"].isoformat(), r["description"], r["account"], f"{r['in'] / 100:.2f}",
                        f"{r['out'] / 100:.2f}", f"{r['balance'] / 100:.2f}"])
        return resp
    return render(request, "finance/ledger.html", {
        "tab": "ledger", "rows": rows[-300:], "start": start, "end": end, "today": today,
        "total_in": sum(r["in"] for r in rows), "total_out": sum(r["out"] for r in rows),
        "months": more.monthly_totals(rows)})


@require_perm("finance.manage")
def reconcile(request):
    if request.method == "POST":
        a = request.POST.get("action")
        try:
            if a == "upload":
                if not request.FILES.get("file"):
                    raise FinanceError("Choose the bank statement file (CSV).")
                _, n, matched = more.upload_statement(membership=request.membership, upload=request.FILES["file"],
                                                      request=request)
                messages.success(request, f"{n} credits read; {matched} matched to payments or income.")
            elif a == "ignore":
                StatementLine.objects.filter(school=request.school, pk=request.POST.get("line")).update(ignored=True)
            elif a == "unmatch":
                StatementLine.objects.filter(school=request.school, pk=request.POST.get("line")).update(
                    payment=None, income=None)
        except FinanceError as exc:
            messages.error(request, str(exc))
        return redirect("finance:reconcile")
    lines = StatementLine.objects.filter(school=request.school).select_related("payment__invoice__student", "income") \
        .order_by("-line_date")[:300]
    today = timezone.localdate()
    return render(request, "finance/reconcile.html", {
        "tab": "reconcile", "lines": lines,
        "unmatched_lines": [l for l in lines if not l.payment_id and not l.income_id and not l.ignored],
        "missing": more.unreconciled_payments(request.school, today - datetime.timedelta(days=60), today)[:100]})


@require_perm("finance.manage")
def imports(request):
    result = None
    if request.method == "POST":
        kind = request.POST.get("kind")
        try:
            if not request.FILES.get("file"):
                raise FinanceError("Choose a CSV file.")
            fn = more.import_payments if kind == "payments" else more.import_expenses
            done, errors = fn(membership=request.membership, upload=request.FILES["file"], request=request)
            result = {"kind": kind, "done": done, "errors": errors[:50]}
        except FinanceError as exc:
            messages.error(request, str(exc))
    return render(request, "finance/imports.html", {"tab": "imports", "result": result})
