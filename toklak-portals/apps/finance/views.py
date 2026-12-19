from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import Http404, HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from apps.academics.access import current_term
from apps.academics.models import SchoolClass, Term
from apps.accounts.decorators import require_perm, school_required
from apps.core.money import MoneyError, to_kobo
from apps.familylink import access as fam_access

from . import services
from .models import Expense, FeeItem, Invoice, InvoiceLine, Payment


def can_view_invoice(request, invoice):
    m = request.membership
    if invoice.school_id != request.school.pk:
        return False
    if m.has_perm("finance.manage"):
        return True
    link = fam_access.link_for(request.user, request.school, invoice.student_id)
    if fam_access.can_view(link, "fees"):
        return True
    own = fam_access.own_student_record(request.user, request.school)
    return own is not None and own.pk == invoice.student_id


def _term(request):
    t = request.GET.get("term") or request.POST.get("term")
    if t:
        return get_object_or_404(Term, pk=t, school=request.school)
    return current_term(request.school)


@require_perm("finance.view")
def home(request):
    if not request.membership.has_perm("finance.manage"):
        return redirect("finance:family")
    term = _term(request)
    return render(request, "finance/home.html", {
        "term": term, "terms": Term.objects.filter(school=request.school).select_related("academic_year"),
        "s": services.summary(request.school, term),
        "recent": Payment.objects.filter(school=request.school).select_related("invoice__student")[:10],
        "trend_chart": _trend_chart(request.membership),
    })


def _trend_chart(m):
    """Small 'fees collected by month' chart from Reports (empty string if not available)."""
    from apps.reports import charts as rch
    from apps.reports import services as rep
    data = rep.get(m, "income_expenses")
    return rch.from_dataset(data, compact=True) if data and rch.has_data(data) else ""


@require_perm("finance.manage")
def fees(request):
    term = _term(request)
    if term is None:
        messages.error(request, "Set up a term in Academics first.")
        return redirect("finance:home")
    if request.method == "POST":
        try:
            if request.POST.get("action") == "settings":
                fs = services.settings_for(request.school)
                fs.bank_details = request.POST.get("bank_details", "")[:1000]
                fs.save(update_fields=["bank_details"])
                messages.success(request, "Payment details saved.")
            elif request.POST.get("action") == "generate":
                n = services.generate_invoices(membership=request.membership, term=term, request=request)
                messages.success(request, f"Created {n} invoice(s).")
            else:
                classes = SchoolClass.objects.filter(school=request.school,
                                                     pk__in=[int(x) for x in request.POST.getlist("classes") if x.isdigit()])
                services.add_fee_item(membership=request.membership, term=term, name=request.POST.get("name", ""),
                                      amount_kobo=to_kobo(request.POST.get("amount", "")), classes=list(classes),
                                      is_optional=request.POST.get("is_optional") == "on", request=request)
                messages.success(request, "Fee added.")
        except (services.FinanceError, MoneyError) as exc:
            messages.error(request, str(exc))
        return redirect(f"{request.path}?term={term.pk}")
    return render(request, "finance/fees.html", {
        "term": term, "terms": Term.objects.filter(school=request.school).select_related("academic_year"),
        "items": FeeItem.objects.filter(term=term).prefetch_related("classes"),
        "classes": SchoolClass.objects.filter(school=request.school, is_active=True),
        "invoiced": Invoice.objects.filter(term=term).exclude(status=Invoice.VOID).count(),
        "fs": services.settings_for(request.school),
    })


@require_perm("finance.manage")
def invoices(request):
    qs = Invoice.objects.filter(school=request.school).select_related("student", "term", "school_class")
    status, q = request.GET.get("status", ""), request.GET.get("q", "").strip()
    if status:
        qs = qs.filter(status=status)
    if q:
        qs = qs.filter(Q(number__icontains=q) | Q(student__first_name__icontains=q) | Q(student__last_name__icontains=q)
                       | Q(student__admission_number__icontains=q))
    return render(request, "finance/invoices.html", {"page": Paginator(qs, 30).get_page(request.GET.get("page")),
                                                     "status": status, "q": q, "statuses": Invoice.STATUS_CHOICES})


@school_required
def invoice(request, pk):
    inv = get_object_or_404(Invoice.objects.select_related("student", "term", "school_class"), pk=pk,
                            school=request.school)
    if not can_view_invoice(request, inv):
        raise Http404
    manage = request.membership.has_perm("finance.manage")
    if request.method == "POST":
        a = request.POST.get("action")
        if a == "claim" and not manage:
            from . import more
            from apps.core.files import FileRejected, store_upload
            try:
                proof = None
                if request.FILES.get("proof"):
                    proof = store_upload(request.FILES["proof"], school=request.school, owner=request.user,
                                         purpose="payment_proof", allowed_kinds=("image", "pdf"))
                import datetime
                more.submit_claim(user=request.user, school=request.school, invoice=inv,
                                  amount_kobo=to_kobo(request.POST.get("amount", "")),
                                  method=request.POST.get("method", ""), reference=request.POST.get("reference", ""),
                                  paid_on=datetime.date.fromisoformat(request.POST.get("paid_on")),
                                  proof=proof, note=request.POST.get("note", ""), request=request)
                messages.success(request, "Thank you. The school will check its bank and confirm the payment.")
            except (services.FinanceError, MoneyError, FileRejected, ValueError, TypeError) as exc:
                messages.error(request, str(exc) or "Check the date and amount.")
            return redirect("finance:invoice", pk=pk)
        if not manage:
            raise PermissionDenied
        try:
            if a == "plan":
                import datetime

                from . import more
                rows = []
                for i in range(1, 7):
                    d, amt = request.POST.get(f"due{i}"), request.POST.get(f"amt{i}")
                    if d and amt:
                        rows.append((datetime.date.fromisoformat(d), to_kobo(amt)))
                more.set_plan(membership=request.membership, invoice=inv, rows=rows, request=request)
                messages.success(request, "Payment plan saved. Parents have been told.")
            elif a == "payment":
                p = services.record_payment(membership=request.membership, invoice=inv,
                                            amount_kobo=to_kobo(request.POST.get("amount", "")),
                                            method=request.POST.get("method", ""),
                                            reference=request.POST.get("reference", ""), request=request)
                messages.success(request, f"Payment recorded. Receipt {p.receipt_number}.")
            elif a == "line":
                services.add_line(membership=request.membership, invoice=inv, kind=request.POST.get("kind", ""),
                                  description=request.POST.get("description", ""),
                                  amount_kobo=to_kobo(request.POST.get("amount", "")) *
                                  (-1 if request.POST.get("sign") == "minus" else 1), request=request)
                messages.success(request, "Invoice updated.")
            elif a == "reverse":
                pay = get_object_or_404(Payment, pk=request.POST.get("payment"), invoice=inv)
                services.reverse_payment(membership=request.membership, payment=pay,
                                         reason=request.POST.get("reason", ""), request=request)
                messages.success(request, "Payment reversed. The receipt stays on record, marked reversed.")
            elif a == "void":
                services.void_invoice(membership=request.membership, invoice=inv, reason=request.POST.get("reason", ""),
                                      request=request)
                messages.success(request, "Invoice voided.")
        except (services.FinanceError, MoneyError, ValueError) as exc:
            messages.error(request, str(exc) or "Check the dates and amounts.")
        return redirect("finance:invoice", pk=pk)
    from . import more
    return render(request, "finance/invoice.html", {
        "inv": inv, "lines": inv.lines.all(), "payments": inv.payments.all(), "manage": manage,
        "plan": more.plan_status(inv) if inv.instalments.exists() else [], "claims": inv.claims.all()[:10],
        "today": timezone.localdate(), "plan_slots": range(1, 7),
        "methods": [m for m in Payment.METHODS if m[0] != "paystack"], "kinds": InvoiceLine.KINDS,
        "fs": services.settings_for(request.school),
    })


@school_required
def receipt(request, pk):
    p = get_object_or_404(Payment.objects.select_related("invoice__student", "invoice__term", "received_by"), pk=pk,
                          school=request.school)
    if not can_view_invoice(request, p.invoice):
        raise Http404
    return render(request, "finance/receipt.html", {"p": p, "inv": p.invoice})


@require_perm("finance.view")
def family(request):
    students = list(fam_access.visible_children(request.user, request.school))
    allowed = [s for s in students
               if fam_access.can_view(fam_access.link_for(request.user, request.school, s.pk), "fees")]
    own = fam_access.own_student_record(request.user, request.school)
    if own:
        allowed.append(own)
    invs = Invoice.objects.filter(school=request.school, student__in=allowed).exclude(status=Invoice.VOID) \
        .select_related("student", "term")
    from apps.store.models import Sale
    return render(request, "finance/family.html", {
        "invoices": invs, "purchases": Sale.objects.filter(school=request.school, student__in=allowed)[:20],
        "hidden": len(students) - len([s for s in allowed if s != own])})


@login_required
def callback(request):
    """Paystack sends the payer back here after a subscription payment (school fees are
    never paid online in TOKLAK). We verify server-side before showing success."""
    ref = request.GET.get("reference", "")
    try:
        txn = services.settle(ref)
    except services.FinanceError as exc:
        messages.error(request, f"We couldn't confirm the payment yet: {exc} If you were charged, it will update shortly.")
        return redirect("dashboard:home")
    if txn.status == "success":
        messages.success(request, "Payment confirmed. Thank you!")
    else:
        messages.error(request, "The payment wasn't completed.")
    return redirect("billing:home" if txn.purpose == "subscription" else "billing:me")


@csrf_exempt
@require_POST
def webhook(request):
    ok = services.handle_webhook(request.body, request.headers.get("x-paystack-signature", ""))
    return HttpResponse("ok") if ok else HttpResponseBadRequest("invalid signature")


@require_perm("finance.manage")
def expenses(request):
    if request.method == "POST":
        try:
            if request.POST.get("action") == "reverse":
                e = get_object_or_404(Expense, pk=request.POST.get("expense"), school=request.school)
                services.reverse_expense(membership=request.membership, expense=e, reason=request.POST.get("reason", ""),
                                         request=request)
            else:
                import datetime
                services.record_expense(membership=request.membership, category=request.POST.get("category", ""),
                                        description=request.POST.get("description", ""),
                                        amount_kobo=to_kobo(request.POST.get("amount", "")),
                                        spent_on=datetime.date.fromisoformat(request.POST.get("spent_on") or
                                                                             timezone.localdate().isoformat()),
                                        reference=request.POST.get("reference", ""), request=request)
            messages.success(request, "Saved.")
        except (services.FinanceError, MoneyError, ValueError) as exc:
            messages.error(request, str(exc))
        return redirect("finance:expenses")
    return render(request, "finance/expenses.html", {
        "items": Expense.objects.filter(school=request.school)[:100], "categories": Expense.CATEGORIES,
        "today": timezone.localdate()})
