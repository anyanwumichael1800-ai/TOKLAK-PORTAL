"""Campus Store: inventory changes only through these functions, inside
transactions with row locks, so stock can never go negative or double-count."""
from django.db import IntegrityError, transaction
from django.db.models import F
from django.utils import timezone

from apps.core import audit

from .models import Product, Sale, SaleLine, StockMovement, Variant


class StoreError(Exception):
    pass


def _require(m):
    if m is None or not m.has_perm("store.manage"):
        raise StoreError("You don't have permission to manage the store.")


@transaction.atomic
def create_product(*, membership, name, category, price_kobo, variants, description="", request=None):
    """variants: list of (label, sku, opening_stock, reorder_level)."""
    _require(membership)
    if not name.strip() or price_kobo <= 0 or category not in dict(Product.CATEGORIES):
        raise StoreError("Give the product a name, category and a price above ₦0.")
    if not variants:
        variants = [("Standard", "", 0, 5)]
    p = Product.objects.create(school=membership.school, name=name.strip()[:120], category=category,
                               price_kobo=price_kobo, description=description[:300])
    for i, (label, sku, opening, reorder) in enumerate(variants, start=1):
        sku = (sku or f"{p.pk}-{i}").strip().upper()[:40]
        try:
            with transaction.atomic():
                v = Variant.objects.create(school=p.school, product=p, label=(label or "Standard")[:60], sku=sku,
                                           reorder_level=reorder or 0)
        except IntegrityError as exc:
            raise StoreError(f"SKU {sku} is already used by another product.") from exc
        if opening:
            receive(membership=membership, variant=v, quantity=opening, note="Opening stock")
    audit.record("store.product_created", request=request, target=p, school=p.school, summary=f"Product {p.name}")
    return p


@transaction.atomic
def receive(*, membership, variant, quantity, note="", request=None):
    _require(membership)
    if variant.school_id != membership.school_id or quantity <= 0:
        raise StoreError("Enter a quantity above 0.")
    Variant.objects.filter(pk=variant.pk).update(stock=F("stock") + quantity, updated_at=timezone.now())
    StockMovement.objects.create(school=variant.school, variant=variant, change=quantity, reason="receive",
                                 note=note[:200], by=membership.user)
    audit.record("store.stock_received", request=request, target=variant, school=variant.school,
                 summary=f"+{quantity} {variant}")


@transaction.atomic
def adjust(*, membership, variant, counted, note, request=None):
    _require(membership)
    v = Variant.objects.select_for_update().get(pk=variant.pk, school=membership.school)
    if counted < 0 or not note.strip():
        raise StoreError("Enter the counted quantity and a reason.")
    change = counted - v.stock
    if change:
        v.stock = counted
        v.save(update_fields=["stock", "updated_at"])
        StockMovement.objects.create(school=v.school, variant=v, change=change, reason="adjust", note=note[:200],
                                     by=membership.user)
        audit.record("store.stock_adjusted", request=request, target=v, school=v.school,
                     summary=f"{v}: counted {counted} ({change:+d}) — {note[:60]}")


def _next_sale_number(school):
    from apps.finance.services import settings_for
    from apps.finance.models import FinanceSettings
    fs = FinanceSettings.objects.select_for_update().get(pk=settings_for(school).pk)
    n, fs.next_receipt = fs.next_receipt, fs.next_receipt + 1
    fs.save(update_fields=["next_receipt"])
    return f"SALE/{timezone.localdate().year}/{n:05d}"


@transaction.atomic
def sell(*, membership, items, method, student=None, customer_name="", reference="", request=None):
    """items: list of (variant_id, quantity). All-or-nothing; locks the rows."""
    _require(membership)
    if method not in dict(Sale.METHODS):
        raise StoreError("Choose how the customer paid.")
    if method in ("transfer", "pos") and not reference.strip():
        raise StoreError("Enter the transfer/POS reference.")
    items = [(int(v), int(q)) for v, q in items if int(q) > 0]
    if not items:
        raise StoreError("Add at least one item.")
    if student is not None and student.school_id != membership.school_id:
        raise StoreError("Unknown student.")
    variants = {v.pk: v for v in Variant.objects.select_for_update().filter(
        school=membership.school, pk__in=[i for i, _ in items], product__is_active=True).select_related("product")}
    total, lines = 0, []
    for vid, qty in items:
        v = variants.get(vid)
        if v is None:
            raise StoreError("One of the items isn't available.")
        if qty > v.stock:
            raise StoreError(f"Only {v.stock} left of {v}.")
        total += v.price_kobo * qty
        lines.append((v, qty))
    sale = Sale.objects.create(school=membership.school, number=_next_sale_number(membership.school), student=student,
                               customer_name=customer_name[:120], method=method, reference=reference[:100],
                               total_kobo=total, sold_by=membership.user)
    for v, qty in lines:
        SaleLine.objects.create(school=sale.school, sale=sale, variant=v, quantity=qty, unit_price_kobo=v.price_kobo)
        v.stock -= qty
        v.save(update_fields=["stock", "updated_at"])
        StockMovement.objects.create(school=sale.school, variant=v, change=-qty, reason="sale", sale=sale,
                                     by=membership.user)
    audit.record("store.sale", request=request, target=sale, school=sale.school,
                 summary=f"{sale.number}: ₦{total / 100:,.2f} ({sale.get_method_display()})")
    from .more import alert_low_stock
    alert_low_stock(sale.school, [v for v, _ in lines])
    return sale


@transaction.atomic
def refund(*, membership, sale, reason, request=None):
    _require(membership)
    s = Sale.objects.select_for_update().get(pk=sale.pk, school=membership.school)
    if s.status != Sale.PAID or not reason.strip():
        raise StoreError("Only paid sales can be refunded, with a reason.")
    for line in s.lines.select_related("variant"):
        Variant.objects.filter(pk=line.variant_id).update(stock=F("stock") + line.quantity)
        StockMovement.objects.create(school=s.school, variant=line.variant, change=line.quantity, reason="refund",
                                     sale=s, by=membership.user)
    s.status, s.refunded_at, s.refund_reason = Sale.REFUNDED, timezone.now(), reason.strip()[:200]
    s.save(update_fields=["status", "refunded_at", "refund_reason", "updated_at"])
    audit.record("store.refund", request=request, target=s, school=s.school,
                 summary=f"Refunded {s.number} (₦{s.total_kobo / 100:,.2f}): {reason[:60]}")


def low_stock(school):
    return Variant.objects.filter(school=school, product__is_active=True, stock__lte=F("reorder_level")) \
        .select_related("product")
