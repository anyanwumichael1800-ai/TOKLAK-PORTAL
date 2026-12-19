"""0.13 Finance: payment verification, payment plans, other income, budgets, ledger, reconciliation, imports.

Fees are never paid through TOKLAK: a parent's claim only tells the bursar to check the school's bank,
and nothing is recorded as paid until the bursar verifies it.
"""
import csv
import datetime
import io
import re
import secrets
from collections import defaultdict

from django.db import transaction
from django.db.models import Sum
from django.urls import reverse
from django.utils import timezone

from apps.core import audit
from apps.core.money import MoneyError, to_kobo
from apps.notifications.services import guardian_users, notify

from .models import (Expense, ExpenseBudget, Income, Instalment, Invoice, JournalEntry, Payment, PaymentClaim,
                     StatementLine)
from .services import FinanceError, _require, record_payment

MAX_ROWS = 2000


# ---------------------------------------------------------------- payment verification
def submit_claim(*, user, school, invoice, amount_kobo, method, reference, paid_on, proof=None, note="", request=None):
    from apps.familylink import access as fam
    link = fam.link_for(user, school, invoice.student_id)
    if not fam.can_view(link, "fees") or invoice.school_id != school.pk:
        raise FinanceError("You can only report payments for your own children's invoices.")
    if invoice.status == Invoice.VOID or invoice.balance_kobo <= 0:
        raise FinanceError("This invoice has nothing left to pay.")
    if amount_kobo <= 0 or amount_kobo > invoice.balance_kobo:
        raise FinanceError(f"Enter an amount up to the balance (₦{invoice.balance_kobo / 100:,.2f}).")
    reference = (reference or "").strip()[:100]
    if not reference:
        raise FinanceError("Enter the transfer or teller reference.")
    if method not in ("transfer", "bank", "pos"):
        raise FinanceError("Choose how you paid.")
    if PaymentClaim.objects.filter(school=school, reference__iexact=reference).exclude(status="rejected").exists() \
            or Payment.objects.filter(school=school, reference__iexact=reference).exists():
        raise FinanceError("This reference has already been reported.")
    c = PaymentClaim.objects.create(school=school, invoice=invoice, amount_kobo=amount_kobo, method=method,
                                    reference=reference, paid_on=paid_on, proof=proof, note=note[:200],
                                    submitted_by=user)
    from apps.accounts.models import Membership
    bursars = [mm.user for mm in Membership.objects.filter(school=school, status="active").select_related("role", "user")
               if mm.has_perm("finance.manage")]
    notify(bursars, school=school, category="account", title=f"Payment to verify: ₦{amount_kobo / 100:,.2f}",
           body=f"{invoice.student.full_name}, {invoice.number}, ref {reference}",
           url=reverse("finance:claims"), dedupe_key=f"claim:{c.pk}")
    audit.record("finance.claim_submitted", request=request, school=school, target=invoice,
                 summary=f"Parent reported ₦{amount_kobo / 100:,.2f} ({method}, ref {reference})")
    return c


@transaction.atomic
def decide_claim(*, membership, claim, verify, note="", request=None):
    _require(membership)
    c = PaymentClaim.objects.select_for_update().get(pk=claim.pk)
    if c.status != PaymentClaim.PENDING:
        raise FinanceError("This has already been decided.")
    if verify:
        p = record_payment(membership=membership, invoice=c.invoice, amount_kobo=c.amount_kobo,
                           method="transfer" if c.method == "bank" else c.method, reference=c.reference,
                           request=request)
        c.payment, c.status = p, PaymentClaim.VERIFIED
    else:
        if not note.strip():
            raise FinanceError("Say why, so the parent knows what to do.")
        c.status = PaymentClaim.REJECTED
        if c.submitted_by_id:
            notify([c.submitted_by], school=c.school, category="account",
                   title=f"Payment not confirmed: ref {c.reference}", body=note[:200],
                   url=reverse("finance:family"), dedupe_key=f"claim:{c.pk}:rejected")
    c.decided_by, c.decision_note = membership.user, note[:200]
    c.save(update_fields=["status", "payment", "decided_by", "decision_note", "updated_at"])
    audit.record("finance.claim_" + c.status, request=request, school=c.school, target=c.invoice,
                 summary=f"Payment report ref {c.reference}: {c.status}")
    return c


# ---------------------------------------------------------------- payment plans
def set_plan(*, membership, invoice, rows, request=None):
    """rows: [(date, amount_kobo)]. Must add up to the invoice balance."""
    _require(membership)
    rows = sorted((d, a) for d, a in rows if a > 0)
    if len(rows) < 2:
        raise FinanceError("A plan needs at least two instalments.")
    if sum(a for _, a in rows) != invoice.balance_kobo:
        raise FinanceError(f"The instalments must add up to the balance (₦{invoice.balance_kobo / 100:,.2f}).")
    with transaction.atomic():
        invoice.instalments.all().delete()
        Instalment.objects.bulk_create([Instalment(school=invoice.school, invoice=invoice, due_on=d, amount_kobo=a,
                                                   created_by=membership.user) for d, a in rows])
    audit.record("finance.plan_set", request=request, school=invoice.school, target=invoice,
                 summary=f"Payment plan: {len(rows)} instalments")
    notify(guardian_users([invoice.student], "fees"), school=invoice.school, category="account",
           title=f"Payment plan agreed for {invoice.student.first_name}",
           body=" · ".join(f"₦{a / 100:,.0f} by {d:%d %b}" for d, a in rows)[:300],
           url=reverse("finance:family"), dedupe_key=f"plan:{invoice.pk}:{timezone.now():%Y%m%d%H%M}")


def plan_status(invoice):
    """Each instalment with how much of it is covered by payments so far (oldest first)."""
    paid_extra = invoice.paid_kobo - (invoice.total_kobo - sum(i.amount_kobo for i in invoice.instalments.all()))
    left = max(0, paid_extra)
    today = timezone.localdate()
    out = []
    for i in invoice.instalments.all():
        covered = min(left, i.amount_kobo)
        left -= covered
        out.append({"i": i, "covered": covered, "due": i.amount_kobo - covered,
                    "late": i.due_on < today and covered < i.amount_kobo})
    return out


# ---------------------------------------------------------------- other income & budgets
def record_income(*, membership, category, description, amount_kobo, received_on, reference="", request=None):
    _require(membership)
    if category not in dict(Income.CATEGORIES) or not description.strip() or amount_kobo <= 0:
        raise FinanceError("Choose a category, describe it and enter an amount.")
    i = Income.objects.create(school=membership.school, category=category, description=description.strip()[:200],
                              amount_kobo=amount_kobo, received_on=received_on, reference=reference.strip()[:100],
                              recorded_by=membership.user)
    audit.record("finance.income", request=request, school=membership.school, target=i,
                 summary=f"Income ₦{amount_kobo / 100:,.2f}: {i.description}")
    return i


def reverse_income(*, membership, income, reason, request=None):
    _require(membership)
    if income.reversed_at or not reason.strip():
        raise FinanceError("Give a reason.")
    income.reversed_at, income.reversal_reason = timezone.now(), reason.strip()[:200]
    income.save(update_fields=["reversed_at", "reversal_reason", "updated_at"])
    audit.record("finance.income_reversed", request=request, school=membership.school, target=income,
                 summary=f"Income reversed: {reason[:80]}")


def budget_report(school, term):
    if term is None:
        return []
    plan = {b.category: b.amount_kobo for b in ExpenseBudget.objects.filter(school=school, term=term)}
    spent = dict(Expense.objects.filter(school=school, reversed_at__isnull=True, spent_on__gte=term.start_date,
                                        spent_on__lte=term.end_date).values("category")
                 .annotate(t=Sum("amount_kobo")).values_list("category", "t"))
    rows = []
    for key, label in Expense.CATEGORIES:
        b, s = plan.get(key, 0), spent.get(key, 0)
        if b or s:
            rows.append({"key": key, "label": label, "budget": b, "spent": s, "left": b - s,
                         "pct": round(100 * s / b) if b else None})
    return rows


def set_budget(*, membership, term, category, amount_kobo, request=None):
    _require(membership)
    if category not in dict(Expense.CATEGORIES) or amount_kobo < 0:
        raise FinanceError("Choose a category and amount.")
    ExpenseBudget.objects.update_or_create(school=membership.school, term=term, category=category,
                                           defaults={"amount_kobo": amount_kobo})
    audit.record("finance.budget_set", request=request, school=membership.school,
                 summary=f"Budget {category} for {term}: ₦{amount_kobo / 100:,.2f}")


# ---------------------------------------------------------------- ledger (accounting entries)
def ledger(school, start, end):
    """Every money movement in date order with a running balance: fee payments, other income, expenses,
    reversals and manual journal entries."""
    rows = []
    for p in Payment.objects.filter(school=school, created_at__date__gte=start, created_at__date__lte=end) \
            .select_related("invoice__student"):
        d = timezone.localtime(p.created_at).date()
        rows.append((d, f"Fees: {p.invoice.student.full_name} ({p.receipt_number})", p.get_method_display(),
                     p.amount_kobo, 0, "payment"))
        if p.reversed_at:
            rows.append((timezone.localtime(p.reversed_at).date(), f"Reversed {p.receipt_number}: {p.reversal_reason}",
                         p.get_method_display(), 0, p.amount_kobo, "reversal"))
    for i in Income.objects.filter(school=school, received_on__gte=start, received_on__lte=end):
        rows.append((i.received_on, f"{i.get_category_display()}: {i.description}", "", i.amount_kobo, 0, "income"))
        if i.reversed_at:
            rows.append((timezone.localtime(i.reversed_at).date(), f"Reversed income: {i.reversal_reason}", "", 0,
                         i.amount_kobo, "reversal"))
    for e in Expense.objects.filter(school=school, spent_on__gte=start, spent_on__lte=end):
        rows.append((e.spent_on, f"{e.get_category_display()}: {e.description}", e.reference, 0, e.amount_kobo,
                     "expense"))
        if e.reversed_at:
            rows.append((timezone.localtime(e.reversed_at).date(), f"Reversed expense: {e.reversal_reason}", "",
                         e.amount_kobo, 0, "reversal"))
    for j in JournalEntry.objects.filter(school=school, entry_date__gte=start, entry_date__lte=end):
        rows.append((j.entry_date, f"Journal: {j.description}", j.account,
                     j.amount_kobo if j.direction == "in" else 0, j.amount_kobo if j.direction == "out" else 0,
                     "journal"))
    rows.sort(key=lambda r: r[0])
    bal, out = 0, []
    for d, desc, acct, money_in, money_out, kind in rows:
        bal += money_in - money_out
        out.append({"date": d, "description": desc, "account": acct, "in": money_in, "out": money_out,
                    "balance": bal, "kind": kind})
    return out


def add_journal(*, membership, entry_date, direction, account, description, amount_kobo, request=None):
    _require(membership)
    if direction not in ("in", "out") or not description.strip() or amount_kobo <= 0:
        raise FinanceError("Choose in or out, describe it and enter an amount.")
    j = JournalEntry.objects.create(school=membership.school, entry_date=entry_date, direction=direction,
                                    account=(account or "Bank").strip()[:60], description=description.strip()[:200],
                                    amount_kobo=amount_kobo, recorded_by=membership.user)
    audit.record("finance.journal", request=request, school=membership.school, target=j,
                 summary=f"Journal {direction} ₦{amount_kobo / 100:,.2f}: {j.description}")
    return j


# ---------------------------------------------------------------- CSV helpers
def _rows(upload):
    raw = upload.read(2_000_000)
    for enc in ("utf-8-sig", "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    reader = csv.reader(io.StringIO(text))
    rows = [r for r in reader if any(c.strip() for c in r)]
    if len(rows) < 2:
        raise FinanceError("The file has no data rows.")
    if len(rows) > MAX_ROWS + 1:
        raise FinanceError(f"Up to {MAX_ROWS} rows at a time, please.")
    return rows[0], rows[1:]


def _col(header, *names):
    h = [c.strip().lower() for c in header]
    for n in names:
        for i, c in enumerate(h):
            if n in c:
                return i
    return None


def _date(v):
    v = v.strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d/%m/%y", "%d-%b-%Y", "%d %b %Y", "%d-%b-%y"):
        try:
            return datetime.datetime.strptime(v, fmt).date()
        except ValueError:
            continue
    raise FinanceError(f"Couldn't read the date “{v}”. Use 2026-12-19 or 19/12/2026.")


def _amount(v):
    v = re.sub(r"[₦,\s]", "", v or "")
    if not v or v in ("-", "0", "0.00"):
        return 0
    try:
        return to_kobo(v)
    except MoneyError:
        raise FinanceError(f"Couldn't read the amount “{v}”.")


# ---------------------------------------------------------------- reconciliation
def upload_statement(*, membership, upload, request=None):
    """Bank statement CSV (date, description/narration, reference, credit). Credits are matched to payments by
    reference, or else by the same amount within 3 days; matches are suggestions the bursar can see."""
    _require(membership)
    header, data = _rows(upload)
    ci_date = _col(header, "date")
    ci_desc = _col(header, "narration", "description", "details", "remark")
    ci_ref = _col(header, "reference", "ref")
    ci_amt = _col(header, "credit", "deposit", "amount", "money in")
    if ci_date is None or ci_amt is None:
        raise FinanceError("The file needs a Date column and a Credit (or Amount) column.")
    batch = secrets.token_hex(4)
    lines = []
    for r in data:
        amt = _amount(r[ci_amt] if ci_amt < len(r) else "")
        if amt <= 0:
            continue  # debits and empty rows aren't fees coming in
        lines.append(StatementLine(school=membership.school, batch=batch, line_date=_date(r[ci_date]),
                                   description=(r[ci_desc] if ci_desc is not None and ci_desc < len(r) else "")[:300],
                                   reference=(r[ci_ref] if ci_ref is not None and ci_ref < len(r) else "")[:120],
                                   amount_kobo=amt, uploaded_by=membership.user))
    StatementLine.objects.bulk_create(lines)
    matched = auto_match(membership.school, batch)
    audit.record("finance.statement_uploaded", request=request, school=membership.school,
                 summary=f"Bank statement: {len(lines)} credits, {matched} matched")
    return batch, len(lines), matched


def auto_match(school, batch):
    used_pay = set(StatementLine.objects.filter(school=school, payment__isnull=False).values_list("payment_id", flat=True))
    used_inc = set(StatementLine.objects.filter(school=school, income__isnull=False).values_list("income_id", flat=True))
    pays = list(Payment.objects.filter(school=school, status=Payment.CONFIRMED).exclude(method="cash")
                .exclude(pk__in=used_pay))
    incs = list(Income.objects.filter(school=school, reversed_at__isnull=True).exclude(pk__in=used_inc))
    n = 0
    for line in StatementLine.objects.filter(school=school, batch=batch, payment=None, income=None):
        text = f"{line.reference} {line.description}".upper()
        hit = next((p for p in pays if p.reference and len(p.reference) >= 5 and p.reference.upper() in text
                    and p.amount_kobo == line.amount_kobo), None)
        if hit is None:
            hit = next((p for p in pays if p.amount_kobo == line.amount_kobo and abs(
                (timezone.localtime(p.created_at).date() - line.line_date).days) <= 3), None)
        if hit is not None:
            line.payment = hit
            pays.remove(hit)
        else:
            inc = next((i for i in incs if i.amount_kobo == line.amount_kobo and abs(
                (i.received_on - line.line_date).days) <= 3), None)
            if inc is None:
                continue
            line.income = inc
            incs.remove(inc)
        line.save(update_fields=["payment", "income", "updated_at"])
        n += 1
    return n


def unreconciled_payments(school, start, end):
    """Non-cash payments recorded in TOKLAK that no statement line has matched (check these at the bank)."""
    used = StatementLine.objects.filter(school=school, payment__isnull=False).values_list("payment_id", flat=True)
    return (Payment.objects.filter(school=school, status=Payment.CONFIRMED, created_at__date__gte=start,
                                   created_at__date__lte=end).exclude(method="cash").exclude(pk__in=used)
            .select_related("invoice__student"))


# ---------------------------------------------------------------- imports
def import_payments(*, membership, upload, request=None):
    """CSV of payments already received (e.g. from an old system or a bank list):
    invoice number, amount, method (cash/transfer/pos), reference. Each row is recorded like a normal payment."""
    _require(membership)
    header, data = _rows(upload)
    ci_inv, ci_amt = _col(header, "invoice"), _col(header, "amount")
    ci_method, ci_ref = _col(header, "method"), _col(header, "reference", "ref")
    if None in (ci_inv, ci_amt, ci_ref):
        raise FinanceError("The file needs Invoice, Amount and Reference columns (Method is optional).")
    done, errors = 0, []
    for n, r in enumerate(data, start=2):
        try:
            number = r[ci_inv].strip()
            inv = Invoice.objects.filter(school=membership.school, number__iexact=number).first()
            if inv is None:
                raise FinanceError(f"no invoice {number}")
            method = (r[ci_method].strip().lower() if ci_method is not None and ci_method < len(r) else "transfer")
            method = {"bank": "transfer", "bank transfer": "transfer", "card": "pos"}.get(method, method)
            with transaction.atomic():
                record_payment(membership=membership, invoice=inv, amount_kobo=_amount(r[ci_amt]), method=method,
                               reference=r[ci_ref], request=request)
            done += 1
        except (FinanceError, IndexError) as exc:
            errors.append(f"Row {n}: {exc}")
    audit.record("finance.payments_imported", request=request, school=membership.school,
                 summary=f"Imported {done} payment(s), {len(errors)} skipped")
    return done, errors


def import_expenses(*, membership, upload, request=None):
    """CSV: date, category, description, amount, reference (optional)."""
    _require(membership)
    from .services import record_expense
    header, data = _rows(upload)
    ci_date, ci_cat = _col(header, "date"), _col(header, "category")
    ci_desc, ci_amt, ci_ref = _col(header, "description", "details"), _col(header, "amount"), _col(header, "reference")
    if None in (ci_date, ci_desc, ci_amt):
        raise FinanceError("The file needs Date, Description and Amount columns (Category is optional).")
    cats = {v.lower(): k for k, v in Expense.CATEGORIES} | {k: k for k, _ in Expense.CATEGORIES}
    done, errors = 0, []
    for n, r in enumerate(data, start=2):
        try:
            cat = cats.get((r[ci_cat].strip().lower() if ci_cat is not None and ci_cat < len(r) else ""), "other")
            record_expense(membership=membership, category=cat, description=r[ci_desc], amount_kobo=_amount(r[ci_amt]),
                           spent_on=_date(r[ci_date]),
                           reference=r[ci_ref] if ci_ref is not None and ci_ref < len(r) else "", request=request)
            done += 1
        except (FinanceError, IndexError) as exc:
            errors.append(f"Row {n}: {exc}")
    return done, errors


def monthly_totals(rows):
    out = defaultdict(lambda: [0, 0])
    for r in rows:
        k = r["date"].strftime("%Y-%m")
        out[k][0] += r["in"]
        out[k][1] += r["out"]
    return sorted(out.items())
