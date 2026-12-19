"""Fees, invoices, payments, expenses and Paystack settlement."""
from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.urls import reverse
from django.utils import timezone

from apps.academics.models import Enrollment
from apps.core import audit
from apps.notifications.services import guardian_users, notify

from . import paystack
from .models import (Expense, FeeItem, FinanceSettings, Invoice, InvoiceLine, Payment, PaystackTransaction,
                     WebhookEvent)


class FinanceError(Exception):
    pass


def _require(membership, code="finance.manage"):
    if membership is None or not membership.has_perm(code):
        raise FinanceError("You don't have permission to do that.")


def settings_for(school):
    obj, _ = FinanceSettings.objects.get_or_create(school=school)
    return obj


def _next_number(school, kind):
    fs = FinanceSettings.objects.select_for_update().get(pk=settings_for(school).pk)
    year = timezone.localdate().year
    if kind == "invoice":
        n, fs.next_invoice = fs.next_invoice, fs.next_invoice + 1
        number = f"{fs.invoice_prefix}/{year}/{n:05d}"
    else:
        n, fs.next_receipt = fs.next_receipt, fs.next_receipt + 1
        number = f"{fs.receipt_prefix}/{year}/{n:05d}"
    fs.save()
    return number


def recompute(invoice):
    inv = Invoice.objects.select_for_update().get(pk=invoice.pk)
    inv.total_kobo = inv.lines.aggregate(t=Sum("amount_kobo"))["t"] or 0
    inv.paid_kobo = inv.payments.filter(status=Payment.CONFIRMED).aggregate(t=Sum("amount_kobo"))["t"] or 0
    if inv.status != Invoice.VOID:
        if inv.total_kobo > 0 and inv.paid_kobo >= inv.total_kobo:
            inv.status = Invoice.PAID
        elif inv.paid_kobo > 0:
            inv.status = Invoice.PART_PAID
        else:
            inv.status = Invoice.ISSUED
    inv.save(update_fields=["total_kobo", "paid_kobo", "status", "updated_at"])
    return inv


# ================================================================ fee structure & invoices

@transaction.atomic
def add_fee_item(*, membership, term, name, amount_kobo, classes=(), is_optional=False, request=None):
    _require(membership)
    if term.school_id != membership.school_id:
        raise FinanceError("Unknown term.")
    if amount_kobo <= 0 or not name.strip():
        raise FinanceError("Give the fee a name and an amount above ₦0.")
    item = FeeItem.objects.create(school=membership.school, term=term, name=name.strip()[:120],
                                  amount_kobo=amount_kobo, is_optional=is_optional)
    item.classes.set([c for c in classes if c.school_id == membership.school_id])
    audit.record("finance.fee_item_added", request=request, target=item, school=membership.school,
                 summary=f"Fee “{item.name}” ₦{amount_kobo / 100:,.2f} for {term}")
    return item


@transaction.atomic
def generate_invoices(*, membership, term, request=None):
    """One invoice per actively enrolled student for the term (skips students who
    already have one). Safe to run again after adding students."""
    _require(membership)
    items = list(FeeItem.objects.filter(term=term, is_optional=False).prefetch_related("classes"))
    if not items:
        raise FinanceError("Add the term's fees first.")
    created = 0
    enrollments = Enrollment.objects.filter(academic_year=term.academic_year, status=Enrollment.ACTIVE,
                                            school=membership.school).select_related("student", "school_class")
    have = set(Invoice.objects.filter(term=term).exclude(status=Invoice.VOID).values_list("student_id", flat=True))
    for e in enrollments:
        if e.student_id in have:
            continue
        lines = [i for i in items if not i.classes.exists() or e.school_class_id in {c.pk for c in i.classes.all()}]
        if not lines:
            continue
        inv = Invoice.objects.create(school=membership.school, student=e.student, term=term,
                                     school_class=e.school_class, number=_next_number(membership.school, "invoice"),
                                     due_date=max(term.start_date, timezone.localdate()) + timezone.timedelta(days=14))
        for i in lines:
            InvoiceLine.objects.create(school=membership.school, invoice=inv, kind="fee", description=i.name,
                                       amount_kobo=i.amount_kobo, fee_item=i, created_by=membership.user)
        recompute(inv)
        created += 1
    audit.record("finance.invoices_generated", request=request, school=membership.school,
                 summary=f"Generated {created} invoice(s) for {term}")
    return created


@transaction.atomic
def add_line(*, membership, invoice, kind, description, amount_kobo, request=None):
    """Discounts and scholarships reduce the bill; adjustments can add or subtract."""
    _require(membership)
    invoice = Invoice.objects.select_for_update().get(pk=invoice.pk)  # fresh totals, no lost updates
    if invoice.school_id != membership.school_id or invoice.status == Invoice.VOID:
        raise FinanceError("This invoice can't be changed.")
    if kind not in dict(InvoiceLine.KINDS) or not description.strip() or amount_kobo == 0:
        raise FinanceError("Describe the line and give a non-zero amount.")
    if kind in ("discount", "scholarship"):
        amount_kobo = -abs(amount_kobo)
    new_total = invoice.total_kobo + amount_kobo
    if new_total < invoice.paid_kobo or new_total < 0:
        raise FinanceError("That would make the bill smaller than what's already been paid. Reverse a payment first.")
    InvoiceLine.objects.create(school=invoice.school, invoice=invoice, kind=kind, description=description.strip()[:160],
                               amount_kobo=amount_kobo, created_by=membership.user)
    inv = recompute(invoice)
    audit.record(f"finance.{kind}", request=request, target=inv, school=inv.school,
                 summary=f"{inv.number}: {kind} {description.strip()[:60]} ({amount_kobo / 100:,.2f})")
    return inv


@transaction.atomic
def void_invoice(*, membership, invoice, reason, request=None):
    _require(membership)
    inv = Invoice.objects.select_for_update().get(pk=invoice.pk)
    if inv.payments.filter(status=Payment.CONFIRMED).exists():
        raise FinanceError("Reverse the payments on this invoice before voiding it.")
    if not reason.strip():
        raise FinanceError("Give a reason.")
    inv.status, inv.void_reason = Invoice.VOID, reason.strip()[:200]
    inv.save(update_fields=["status", "void_reason", "updated_at"])
    audit.record("finance.invoice_voided", request=request, target=inv, school=inv.school,
                 summary=f"Voided {inv.number}: {reason[:80]}")


# ================================================================ payments

@transaction.atomic
def record_payment(*, membership, invoice, amount_kobo, method, reference, request=None, _system=False):
    if not _system:
        _require(membership)
    inv = Invoice.objects.select_for_update().get(pk=invoice.pk)
    if inv.status == Invoice.VOID:
        raise FinanceError("This invoice is void.")
    if amount_kobo <= 0:
        raise FinanceError("Enter an amount above ₦0.")
    if amount_kobo > inv.balance_kobo:
        raise FinanceError(f"That's more than the balance (₦{inv.balance_kobo / 100:,.2f}).")
    if method not in dict(Payment.METHODS) or (method == "paystack" and not _system):
        raise FinanceError("Choose how it was paid.")
    reference = (reference or "").strip()
    if not reference:
        raise FinanceError("Enter the payment reference (teller, transfer or POS reference) so it can't be recorded twice.")
    try:
        with transaction.atomic():
            p = Payment.objects.create(school=inv.school, invoice=inv, amount_kobo=amount_kobo, method=method,
                                       reference=reference[:100], receipt_number=_next_number(inv.school, "receipt"),
                                       received_by=membership.user if membership else None)
    except IntegrityError as exc:
        raise FinanceError("A payment with this reference has already been recorded.") from exc
    inv = recompute(inv)
    audit.record("finance.payment", request=request, target=inv, school=inv.school,
                 summary=f"{p.receipt_number}: ₦{amount_kobo / 100:,.2f} ({p.get_method_display()}) on {inv.number}")
    notify(guardian_users([inv.student], "fees"), school=inv.school, category="account",
           title=f"Payment received: ₦{amount_kobo / 100:,.2f}",
           body=f"{inv.student.full_name}, {inv.term.name}. Receipt {p.receipt_number}. Balance ₦{inv.balance_kobo / 100:,.2f}.",
           url=reverse("finance:receipt", args=[p.pk]), dedupe_key=f"pay:{p.pk}")
    return p


@transaction.atomic
def reverse_payment(*, membership, payment, reason, request=None):
    _require(membership)
    p = Payment.objects.select_for_update().get(pk=payment.pk)
    if p.school_id != membership.school_id or p.status != Payment.CONFIRMED:
        raise FinanceError("This payment can't be reversed.")
    if not reason.strip():
        raise FinanceError("Give a reason for the reversal.")
    p.status, p.reversed_at, p.reversed_by, p.reversal_reason = (Payment.REVERSED, timezone.now(), membership.user,
                                                                  reason.strip()[:200])
    p.save(update_fields=["status", "reversed_at", "reversed_by", "reversal_reason", "updated_at"])
    recompute(p.invoice)
    audit.record("finance.payment_reversed", request=request, target=p.invoice, school=p.school,
                 summary=f"Reversed {p.receipt_number} (₦{p.amount_kobo / 100:,.2f}): {reason[:80]}")


@transaction.atomic
def record_expense(*, membership, category, description, amount_kobo, spent_on, reference="", request=None):
    _require(membership)
    if amount_kobo <= 0 or not description.strip() or category not in dict(Expense.CATEGORIES):
        raise FinanceError("Fill in the category, description and an amount above ₦0.")
    e = Expense.objects.create(school=membership.school, category=category, description=description.strip()[:200],
                               amount_kobo=amount_kobo, spent_on=spent_on, reference=reference[:100],
                               recorded_by=membership.user)
    audit.record("finance.expense", request=request, target=e, school=e.school,
                 summary=f"Expense ₦{amount_kobo / 100:,.2f}: {description[:60]}")
    return e


@transaction.atomic
def reverse_expense(*, membership, expense, reason, request=None):
    _require(membership)
    if expense.reversed_at or not reason.strip():
        raise FinanceError("Give a reason (and the expense mustn't already be reversed).")
    expense.reversed_at, expense.reversal_reason = timezone.now(), reason.strip()[:200]
    expense.save(update_fields=["reversed_at", "reversal_reason", "updated_at"])
    audit.record("finance.expense_reversed", request=request, target=expense, school=expense.school,
                 summary=f"Reversed expense {expense.description[:60]}: {reason[:60]}")


def summary(school, term=None):
    inv = Invoice.objects.filter(school=school).exclude(status=Invoice.VOID)
    pay = Payment.objects.filter(school=school, status=Payment.CONFIRMED)
    exp = Expense.objects.filter(school=school, reversed_at__isnull=True)
    if term is not None:
        inv, pay = inv.filter(term=term), pay.filter(invoice__term=term)
        exp = exp.filter(spent_on__gte=term.start_date, spent_on__lte=term.end_date)
    billed = inv.aggregate(t=Sum("total_kobo"))["t"] or 0
    collected = pay.aggregate(t=Sum("amount_kobo"))["t"] or 0
    spent = exp.aggregate(t=Sum("amount_kobo"))["t"] or 0
    return {"billed": billed, "collected": collected, "outstanding": billed - collected, "expenses": spent,
            "net": collected - spent, "rate": round(100 * collected / billed) if billed else None,
            "unpaid": inv.filter(status__in=[Invoice.ISSUED, Invoice.PART_PAID]).count()}


# ================================================================ Paystack

@transaction.atomic
def settle(reference):
    """Verify with Paystack and apply once. Returns the PaystackTransaction."""
    txn = PaystackTransaction.objects.select_for_update().filter(reference=reference).first()
    if txn is None:
        raise FinanceError("Unknown payment reference.")
    if txn.applied_at:
        return txn  # already applied: idempotent
    try:
        data = paystack.verify(reference)
    except paystack.PaystackError as exc:
        raise FinanceError(str(exc)) from exc
    txn.gateway_response = str(data.get("gateway_response", ""))[:200]
    if data.get("status") != "success":
        txn.status = "failed"
        txn.save(update_fields=["status", "gateway_response"])
        return txn
    if int(data.get("amount", -1)) != txn.amount_kobo or data.get("currency") != "NGN":
        txn.status = "mismatch"  # never apply a payment that doesn't match what we asked for
        txn.save(update_fields=["status", "gateway_response"])
        audit.record("finance.paystack_mismatch", school=txn.school,
                     summary=f"Paystack amount/currency mismatch on {reference}")
        return txn
    if txn.purpose not in ("subscription", "individual", "addon"):
        # School fees are never paid online in TOKLAK (client decision): nothing to apply.
        txn.status = "rejected"
        txn.save(update_fields=["status", "gateway_response"])
        return txn
    txn.status = "success"
    from apps.billing.services import apply_paid_subscription
    apply_paid_subscription(txn)
    txn.applied_at = timezone.now()
    txn.save(update_fields=["status", "gateway_response", "applied_at"])
    return txn


def handle_webhook(raw_body, signature):
    """Returns True if accepted. Never trusts the payload's amount: re-verifies."""
    import hashlib
    import json
    from apps.core.integration_health import log_webhook
    if not paystack.valid_signature(raw_body, signature):
        log_webhook("paystack", False, "Bad signature: refused")
        return False
    digest = hashlib.sha256(raw_body).hexdigest()
    try:
        payload = json.loads(raw_body)
    except ValueError:
        return False
    try:
        with transaction.atomic():
            evt = WebhookEvent.objects.create(event=str(payload.get("event", ""))[:60], payload_hash=digest,
                                              reference=str((payload.get("data") or {}).get("reference", ""))[:100])
    except IntegrityError:
        log_webhook("paystack", True, "Repeat delivery (already handled)")
        return True  # replayed delivery: already handled
    log_webhook("paystack", True, f"Event {evt.event}")
    if evt.event == "charge.success" and evt.reference:
        try:
            settle(evt.reference)
            evt.processed = True
            evt.save(update_fields=["processed"])
        except FinanceError:
            pass
    return True
