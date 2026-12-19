"""0.13 Campus Store: suppliers, purchase orders, parent orders, customer accounts, reports, settings,
low-stock alerts. Parents never pay online: an order is paid at the store when collected."""
import datetime
import secrets
from collections import defaultdict

from django.db import transaction
from django.db.models import F, Sum
from django.urls import reverse
from django.utils import timezone

from apps.core import audit
from apps.notifications.services import guardian_users, notify

from .models import (ParentOrder, ParentOrderLine, PurchaseOrder, PurchaseOrderLine, Sale, SaleLine, StoreSettings,
                     Variant)
from .services import StoreError, _require, receive, sell


def settings_for(school):
    s, _ = StoreSettings.objects.get_or_create(school=school)
    return s


def managers(school):
    from apps.accounts.models import Membership
    return [m.user for m in Membership.objects.filter(school=school, status="active").select_related("role", "user")
            if m.has_perm("store.manage")]


def alert_low_stock(school, variants):
    """Called after stock goes down. One alert per item per day."""
    if not settings_for(school).low_stock_alerts:
        return
    low = [v for v in variants if v.stock <= v.reorder_level]
    if not low:
        return
    day = timezone.localdate().isoformat()
    for v in low:
        notify(managers(school), school=school, category="account", title=f"Low stock: {v} ({v.stock} left)",
               body=f"Reorder level is {v.reorder_level}.", url=reverse("store:product", args=[v.product_id]),
               dedupe_key=f"lowstock:{v.pk}:{day}")


# ---------------------------------------------------------------- purchase orders
def create_po(*, membership, supplier, items, expected_on=None, note="", request=None):
    """items: [(variant, qty, unit_cost_kobo)]"""
    _require(membership)
    items = [(v, int(q), int(c)) for v, q, c in items if int(q) > 0]
    if not items:
        raise StoreError("Add at least one item.")
    po = PurchaseOrder.objects.create(school=membership.school, supplier=supplier,
                                      number=f"PO/{timezone.localdate().year}/{secrets.token_hex(2).upper()}",
                                      expected_on=expected_on, note=note[:200], created_by=membership.user)
    for v, q, c in items:
        PurchaseOrderLine.objects.create(school=po.school, order=po, variant=v, quantity=q, unit_cost_kobo=max(0, c))
    audit.record("store.po_created", request=request, school=po.school, target=po,
                 summary=f"{po.number} to {supplier.name}: {len(items)} item(s)")
    return po


@transaction.atomic
def receive_po(*, membership, po, quantities, request=None):
    """quantities: {line_id: qty received now}. Stock goes up through the normal receive step."""
    _require(membership)
    po = PurchaseOrder.objects.select_for_update().get(pk=po.pk)
    if po.status in (PurchaseOrder.RECEIVED, PurchaseOrder.CANCELLED):
        raise StoreError("This order is closed.")
    got = 0
    for line in po.lines.select_related("variant__product"):
        q = max(0, int(quantities.get(line.pk, 0) or 0))
        q = min(q, line.quantity - line.received_quantity)
        if q:
            receive(membership=membership, variant=line.variant, quantity=q, note=f"{po.number}", request=request)
            line.received_quantity += q
            line.save(update_fields=["received_quantity", "updated_at"])
            got += q
    if not got:
        raise StoreError("Enter how many of each item arrived.")
    if all(line.received_quantity >= line.quantity for line in po.lines.all()):
        po.status, po.received_at = PurchaseOrder.RECEIVED, timezone.now()
    else:
        po.status = PurchaseOrder.SENT
    po.save(update_fields=["status", "received_at", "updated_at"])
    return got


# ---------------------------------------------------------------- parent orders
def place_order(*, user, school, student, items, note="", request=None):
    from apps.familylink import access as fam
    if not settings_for(school).parent_orders:
        raise StoreError("The school isn't taking online orders.")
    if fam.link_for(user, school, student.pk) is None:
        raise StoreError("You can only order for your own children.")
    items = [(int(v), int(q)) for v, q in items if int(q) > 0]
    if not items:
        raise StoreError("Choose at least one item.")
    variants = {v.pk: v for v in Variant.objects.filter(school=school, pk__in=[i for i, _ in items],
                                                        product__is_active=True)}
    lines = []
    for vid, q in items:
        v = variants.get(vid)
        if v is None:
            raise StoreError("One of the items isn't available.")
        if q > v.stock:
            raise StoreError(f"Only {v.stock} left of {v}.")
        lines.append((v, min(q, 20)))
    o = ParentOrder.objects.create(school=school, student=student, placed_by=user, note=note[:200])
    for v, q in lines:
        ParentOrderLine.objects.create(school=school, order=o, variant=v, quantity=q)
    notify(managers(school), school=school, category="account", title=f"New store order for {student.full_name}",
           body=f"{len(lines)} item(s)", url=reverse("store:orders"), dedupe_key=f"porder:{o.pk}")
    audit.record("store.parent_order", request=request, school=school, target=o,
                 summary=f"Parent order for {student.full_name}: {len(lines)} item(s)")
    return o


def order_ready(*, membership, order, request=None):
    _require(membership)
    if order.status != ParentOrder.PLACED:
        raise StoreError("This order isn't waiting.")
    order.status = ParentOrder.READY
    order.save(update_fields=["status", "updated_at"])
    where = settings_for(order.school).collection_point or "the school store"
    if order.placed_by_id:
        notify([order.placed_by], school=order.school, category="account",
               title=f"{order.student.first_name}'s store order is ready",
               body=f"Collect and pay ₦{order.total_kobo / 100:,.0f} at {where}.", url=reverse("store:shop"),
               dedupe_key=f"porder:{order.pk}:ready")


def order_collected(*, membership, order, method, reference="", request=None):
    """Takes payment at the store: makes a normal sale (stock goes down, receipt number)."""
    _require(membership)
    if order.status not in (ParentOrder.PLACED, ParentOrder.READY):
        raise StoreError("This order is closed.")
    sale = sell(membership=membership, items=[(l.variant_id, l.quantity) for l in order.lines.all()], method=method,
                student=order.student, reference=reference, request=request)
    order.status, order.sale = ParentOrder.COLLECTED, sale
    order.save(update_fields=["status", "sale", "updated_at"])
    return sale


def order_cancel(*, user, order, membership=None, request=None):
    if membership is not None:
        _require(membership)
    elif order.placed_by_id != user.pk or order.status != ParentOrder.PLACED:
        raise StoreError("You can only cancel your own order before it's ready.")
    if order.status in (ParentOrder.COLLECTED, ParentOrder.CANCELLED):
        raise StoreError("This order is closed.")
    order.status = ParentOrder.CANCELLED
    order.save(update_fields=["status", "updated_at"])


# ---------------------------------------------------------------- customers & reports
def customers(school, query=""):
    sales = Sale.objects.filter(school=school, status=Sale.PAID, student__isnull=False)
    if query:
        sales = sales.filter(student__last_name__icontains=query) | sales.filter(
            student__first_name__icontains=query) | sales.filter(student__admission_number__icontains=query)
    rows = (sales.values("student_id", "student__first_name", "student__last_name", "student__admission_number")
            .annotate(total=Sum("total_kobo")).order_by("-total")[:200])
    return list(rows)


def report(school, start, end):
    sales = Sale.objects.filter(school=school, status=Sale.PAID, created_at__date__gte=start, created_at__date__lte=end)
    lines = SaleLine.objects.filter(sale__in=sales).select_related("variant__product")
    by_product = defaultdict(lambda: [0, 0])
    for l in lines:
        r = by_product[str(l.variant)]
        r[0] += l.quantity
        r[1] += l.quantity * l.unit_price_kobo
    by_day = defaultdict(int)
    by_method = defaultdict(int)
    for s in sales:
        by_day[timezone.localtime(s.created_at).date()] += s.total_kobo
        by_method[s.get_method_display()] += s.total_kobo
    refunds = Sale.objects.filter(school=school, status=Sale.REFUNDED, refunded_at__date__gte=start,
                                  refunded_at__date__lte=end).aggregate(t=Sum("total_kobo"))["t"] or 0
    stock_value = sum(v.stock * v.price_kobo for v in Variant.objects.filter(school=school, product__is_active=True)
                      .select_related("product"))
    return {"total": sum(s.total_kobo for s in sales), "count": sales.count(), "refunds": refunds,
            "by_product": sorted(((k, q, t) for k, (q, t) in by_product.items()), key=lambda x: -x[2]),
            "by_day": sorted(by_day.items()), "by_method": sorted(by_method.items(), key=lambda x: -x[1]),
            "stock_value": stock_value}
