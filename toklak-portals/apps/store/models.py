from django.conf import settings
from django.db import models

from apps.core.models import TenantScopedModel


class Product(TenantScopedModel):
    CATEGORIES = [("uniform", "Uniforms"), ("textbook", "Textbooks"), ("stationery", "Stationery"),
                  ("supplies", "School supplies"), ("other", "Other")]
    name = models.CharField(max_length=120)
    category = models.CharField(max_length=12, choices=CATEGORIES)
    description = models.CharField(max_length=300, blank=True)
    price_kobo = models.BigIntegerField()
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["category", "name"]

    def __str__(self):
        return self.name


class Variant(TenantScopedModel):
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="variants")
    label = models.CharField(max_length=60, default="Standard", help_text='e.g. "Size 10, Blue"')
    sku = models.CharField(max_length=40)
    stock = models.IntegerField(default=0)
    reorder_level = models.PositiveIntegerField(default=5)
    price_override_kobo = models.BigIntegerField(null=True, blank=True)

    class Meta:
        ordering = ["product__name", "label"]
        constraints = [models.UniqueConstraint(fields=["school", "sku"], name="uniq_sku_per_school"),
                       models.CheckConstraint(condition=models.Q(stock__gte=0), name="stock_never_negative")]

    def __str__(self):
        return f"{self.product.name} · {self.label}"

    @property
    def price_kobo(self):
        return self.price_override_kobo if self.price_override_kobo is not None else self.product.price_kobo


class Sale(TenantScopedModel):
    PAID, REFUNDED = "paid", "refunded"
    METHODS = [("cash", "Cash"), ("transfer", "Bank transfer"), ("pos", "POS card")]
    number = models.CharField(max_length=40)
    student = models.ForeignKey("students.Student", null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="store_purchases")
    customer_name = models.CharField(max_length=120, blank=True)
    method = models.CharField(max_length=10, choices=METHODS)
    reference = models.CharField(max_length=100, blank=True)
    total_kobo = models.BigIntegerField()
    status = models.CharField(max_length=10, default=PAID)
    sold_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    refunded_at = models.DateTimeField(null=True, blank=True)
    refund_reason = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["school", "number"], name="uniq_sale_number")]


class SaleLine(TenantScopedModel):
    sale = models.ForeignKey(Sale, on_delete=models.CASCADE, related_name="lines")
    variant = models.ForeignKey(Variant, on_delete=models.PROTECT, related_name="+")
    quantity = models.PositiveIntegerField()
    unit_price_kobo = models.BigIntegerField()


class StockMovement(TenantScopedModel):
    REASONS = [("receive", "Stock received"), ("sale", "Sale"), ("refund", "Refund"), ("adjust", "Count adjustment")]
    variant = models.ForeignKey(Variant, on_delete=models.CASCADE, related_name="movements")
    change = models.IntegerField()
    reason = models.CharField(max_length=10, choices=REASONS)
    sale = models.ForeignKey(Sale, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    note = models.CharField(max_length=200, blank=True)
    by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-created_at"]


# ================================================================ 0.13: completing the Campus Store
class StoreSettings(models.Model):
    school = models.OneToOneField("tenants.School", on_delete=models.CASCADE, related_name="store_settings")
    parent_orders = models.BooleanField("Let parents order online and collect at the store", default=False)
    low_stock_alerts = models.BooleanField("Tell store managers when an item reaches its reorder level", default=True)
    receipt_note = models.CharField("Note printed on store receipts", max_length=200, blank=True)
    collection_point = models.CharField("Where parents collect orders", max_length=120, blank=True)


class StoreSupplier(TenantScopedModel):
    name = models.CharField(max_length=140)
    phone = models.CharField(max_length=20, blank=True)
    email = models.EmailField(blank=True)
    supplies = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class PurchaseOrder(TenantScopedModel):
    DRAFT, SENT, RECEIVED, CANCELLED = "draft", "sent", "received", "cancelled"
    number = models.CharField(max_length=40)
    supplier = models.ForeignKey(StoreSupplier, on_delete=models.PROTECT, related_name="orders")
    status = models.CharField(max_length=10, default=DRAFT)
    expected_on = models.DateField(null=True, blank=True)
    note = models.CharField(max_length=200, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    received_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    @property
    def total_kobo(self):
        return sum(line.quantity * line.unit_cost_kobo for line in self.lines.all())


class PurchaseOrderLine(TenantScopedModel):
    order = models.ForeignKey(PurchaseOrder, on_delete=models.CASCADE, related_name="lines")
    variant = models.ForeignKey(Variant, on_delete=models.PROTECT, related_name="+")
    quantity = models.PositiveIntegerField()
    unit_cost_kobo = models.BigIntegerField(default=0)
    received_quantity = models.PositiveIntegerField(default=0)


class ParentOrder(TenantScopedModel):
    """A parent orders items for their child; they pay at the store (cash/transfer/POS) when collecting."""
    PLACED, READY, COLLECTED, CANCELLED = "placed", "ready", "collected", "cancelled"
    student = models.ForeignKey("students.Student", on_delete=models.CASCADE, related_name="store_orders")
    placed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    status = models.CharField(max_length=10, default=PLACED, db_index=True)
    note = models.CharField(max_length=200, blank=True)
    sale = models.OneToOneField(Sale, null=True, blank=True, on_delete=models.SET_NULL, related_name="parent_order")

    class Meta:
        ordering = ["status", "-created_at"]

    @property
    def total_kobo(self):
        return sum(line.quantity * line.variant.price_kobo for line in self.lines.all())


class ParentOrderLine(TenantScopedModel):
    order = models.ForeignKey(ParentOrder, on_delete=models.CASCADE, related_name="lines")
    variant = models.ForeignKey(Variant, on_delete=models.PROTECT, related_name="+")
    quantity = models.PositiveIntegerField()
