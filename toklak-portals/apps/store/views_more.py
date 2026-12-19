import csv
import datetime

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.accounts.decorators import require_perm, school_required
from apps.core.money import MoneyError, to_kobo
from apps.familylink import access as fam
from apps.students.models import Student

from . import more
from .models import ParentOrder, Product, PurchaseOrder, Sale, StoreSupplier, Variant
from .services import StoreError


def _int(v, d=0):
    try:
        return int(v)
    except (TypeError, ValueError):
        return d


def _date(v, default):
    try:
        return datetime.date.fromisoformat(v) if v else default
    except ValueError:
        return default


def _variants(school):
    return Variant.objects.filter(school=school, product__is_active=True).select_related("product")


@require_perm("store.manage")
def suppliers(request):
    if request.method == "POST":
        name = request.POST.get("name", "").strip()[:140]
        if name:
            StoreSupplier.objects.create(school=request.school, name=name, phone=request.POST.get("phone", "")[:20],
                                         email=request.POST.get("email", "")[:254],
                                         supplies=request.POST.get("supplies", "")[:200])
            messages.success(request, f"{name} added.")
        return redirect("store:suppliers")
    return render(request, "store/suppliers.html", {"tab": "suppliers",
                                                    "items": StoreSupplier.objects.filter(school=request.school)})


@require_perm("store.manage")
def purchase_orders(request):
    if request.method == "POST":
        sup = get_object_or_404(StoreSupplier, pk=request.POST.get("supplier"), school=request.school)
        items = []
        try:
            for i in range(1, 9):
                vid = request.POST.get(f"v{i}")
                if vid:
                    v = get_object_or_404(Variant, pk=vid, school=request.school)
                    items.append((v, _int(request.POST.get(f"q{i}")), to_kobo(request.POST.get(f"c{i}") or "0")))
            po = more.create_po(membership=request.membership, supplier=sup, items=items,
                                expected_on=_date(request.POST.get("expected_on"), None),
                                note=request.POST.get("note", ""), request=request)
        except (StoreError, MoneyError) as exc:
            messages.error(request, str(exc))
            return redirect("store:purchase_orders")
        return redirect("store:purchase_order", pk=po.pk)
    return render(request, "store/purchase_orders.html", {
        "tab": "purchase_orders", "orders": PurchaseOrder.objects.filter(school=request.school)
        .select_related("supplier").prefetch_related("lines")[:100],
        "suppliers": StoreSupplier.objects.filter(school=request.school), "variants": _variants(request.school),
        "slots": range(1, 9)})


@require_perm("store.manage")
def purchase_order(request, pk):
    po = get_object_or_404(PurchaseOrder.objects.select_related("supplier"), pk=pk, school=request.school)
    if request.method == "POST":
        a = request.POST.get("action")
        try:
            if a == "receive":
                n = more.receive_po(membership=request.membership, po=po,
                                    quantities={l.pk: request.POST.get(f"r{l.pk}") for l in po.lines.all()},
                                    request=request)
                messages.success(request, f"{n} item(s) added to stock.")
            elif a == "sent" and po.status == "draft":
                po.status = "sent"
                po.save(update_fields=["status", "updated_at"])
            elif a == "cancel" and po.status in ("draft", "sent"):
                po.status = "cancelled"
                po.save(update_fields=["status", "updated_at"])
        except StoreError as exc:
            messages.error(request, str(exc))
        return redirect("store:purchase_order", pk=pk)
    return render(request, "store/purchase_order.html", {"tab": "purchase_orders", "po": po,
                                                         "lines": po.lines.select_related("variant__product")})


@require_perm("store.manage")
def orders(request):
    if request.method == "POST":
        o = get_object_or_404(ParentOrder, pk=request.POST.get("order"), school=request.school)
        a = request.POST.get("action")
        try:
            if a == "ready":
                more.order_ready(membership=request.membership, order=o, request=request)
                messages.success(request, "Marked ready; the parent has been told.")
            elif a == "collected":
                s = more.order_collected(membership=request.membership, order=o, method=request.POST.get("method", ""),
                                         reference=request.POST.get("reference", ""), request=request)
                messages.success(request, f"Paid and collected. Receipt {s.number}.")
            elif a == "cancel":
                more.order_cancel(user=request.user, order=o, membership=request.membership, request=request)
                messages.success(request, "Order cancelled.")
        except StoreError as exc:
            messages.error(request, str(exc))
        return redirect("store:orders")
    qs = ParentOrder.objects.filter(school=request.school).select_related("student", "placed_by") \
        .prefetch_related("lines__variant__product")
    return render(request, "store/orders.html", {"tab": "orders", "open": qs.filter(status__in=["placed", "ready"]),
                                                 "closed": qs.exclude(status__in=["placed", "ready"])[:30],
                                                 "methods": Sale.METHODS,
                                                 "enabled": more.settings_for(request.school).parent_orders})


@school_required
def shop(request):
    """Parents: order uniforms, books and supplies for a child; pay at the store when collecting."""
    children = list(fam.visible_children(request.user, request.school))
    if not children:
        raise PermissionDenied
    st = more.settings_for(request.school)
    if request.method == "POST":
        if request.POST.get("action") == "cancel":
            o = get_object_or_404(ParentOrder, pk=request.POST.get("order"), school=request.school)
            try:
                more.order_cancel(user=request.user, order=o, request=request)
                messages.success(request, "Order cancelled.")
            except StoreError as exc:
                messages.error(request, str(exc))
            return redirect("store:shop")
        child = next((c for c in children if str(c.pk) == request.POST.get("student")), None)
        items = [(k[1:], v) for k, v in request.POST.items() if k.startswith("q") and k[1:].isdigit() and v]
        try:
            if child is None:
                raise StoreError("Choose the child.")
            more.place_order(user=request.user, school=request.school, student=child, items=items,
                             note=request.POST.get("note", ""), request=request)
            messages.success(request, "Order sent. You'll be told when it's ready to collect and pay.")
        except (StoreError, ValueError) as exc:
            messages.error(request, str(exc))
        return redirect("store:shop")
    products = Product.objects.filter(school=request.school, is_active=True).prefetch_related("variants") \
        .order_by("category", "name")
    return render(request, "store/shop.html", {"enabled": st.parent_orders, "settings": st, "children": children,
                                               "products": products,
                                               "orders": ParentOrder.objects.filter(school=request.school,
                                                                                    placed_by=request.user)
                                               .prefetch_related("lines__variant__product").select_related("student")[:20]})


@require_perm("store.manage")
def customers(request):
    q = request.GET.get("q", "").strip()
    sid = request.GET.get("student")
    detail = None
    if sid:
        s = get_object_or_404(Student, pk=sid, school=request.school)
        detail = {"s": s, "sales": Sale.objects.filter(school=request.school, student=s).prefetch_related(
            "lines__variant__product")[:50], "orders": ParentOrder.objects.filter(school=request.school, student=s)[:20]}
    return render(request, "store/customers.html", {"tab": "customers", "rows": more.customers(request.school, q),
                                                    "q": q, "detail": detail})


@require_perm("store.manage")
def reports(request):
    today = timezone.localdate()
    start = _date(request.GET.get("from"), today.replace(day=1))
    end = _date(request.GET.get("to"), today)
    r = more.report(request.school, start, end)
    if request.GET.get("export") == "csv":
        resp = HttpResponse(content_type="text/csv; charset=utf-8")
        resp["Content-Disposition"] = f'attachment; filename="store-sales-{start}-{end}.csv"'
        resp.write("\ufeff")
        w = csv.writer(resp)
        w.writerow(["Item", "Quantity sold", "Sales (₦)"])
        for name, qty, total in r["by_product"]:
            w.writerow([name, qty, f"{total / 100:.2f}"])
        return resp
    return render(request, "store/reports.html", {"tab": "reports", "r": r, "start": start, "end": end})


@require_perm("store.manage")
def store_settings(request):
    st = more.settings_for(request.school)
    if request.method == "POST":
        st.parent_orders = request.POST.get("parent_orders") == "1"
        st.low_stock_alerts = request.POST.get("low_stock_alerts") == "1"
        st.receipt_note = request.POST.get("receipt_note", "")[:200]
        st.collection_point = request.POST.get("collection_point", "")[:120]
        st.save()
        from apps.core import audit
        audit.record("store.settings", request=request, school=request.school, summary="Store settings changed")
        messages.success(request, "Settings saved.")
        return redirect("store:settings")
    return render(request, "store/settings.html", {"tab": "settings", "st": st})
