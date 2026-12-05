"""School fees. All amounts are integer kobo. Completed payments are never
edited or deleted: mistakes are corrected with reversals, which keep history."""
from django.conf import settings
from django.db import models

from apps.core.models import TenantScopedModel


class FinanceSettings(models.Model):
    school = models.OneToOneField("tenants.School", on_delete=models.CASCADE, related_name="finance_settings")
    invoice_prefix = models.CharField(max_length=12, default="INV")
    receipt_prefix = models.CharField(max_length=12, default="RCT")
    next_invoice = models.PositiveIntegerField(default=1)
    next_receipt = models.PositiveIntegerField(default=1)
    bank_details = models.TextField(blank=True, help_text="Shown on invoices for bank transfers")


class FeeItem(TenantScopedModel):
    term = models.ForeignKey("academics.Term", on_delete=models.PROTECT, related_name="fee_items")
    name = models.CharField(max_length=120)
    amount_kobo = models.BigIntegerField()
    classes = models.ManyToManyField("academics.SchoolClass", blank=True, related_name="fee_items",
                                     help_text="Leave empty to charge every class")
    is_optional = models.BooleanField(default=False, help_text="Optional items aren't added automatically")

    class Meta:
        ordering = ["term", "name"]

    def __str__(self):
        return self.name


class Invoice(TenantScopedModel):
    ISSUED, PART_PAID, PAID, VOID = "issued", "part_paid", "paid", "void"
    STATUS_CHOICES = [(ISSUED, "Unpaid"), (PART_PAID, "Part paid"), (PAID, "Paid"), (VOID, "Void")]

    student = models.ForeignKey("students.Student", on_delete=models.PROTECT, related_name="invoices")
    term = models.ForeignKey("academics.Term", on_delete=models.PROTECT, related_name="invoices")
    school_class = models.ForeignKey("academics.SchoolClass", null=True, on_delete=models.SET_NULL, related_name="+")
    number = models.CharField(max_length=40)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=ISSUED, db_index=True)
    due_date = models.DateField(null=True, blank=True)
    total_kobo = models.BigIntegerField(default=0)
    paid_kobo = models.BigIntegerField(default=0)
    void_reason = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["school", "number"], name="uniq_invoice_number"),
            models.UniqueConstraint(fields=["student", "term"], condition=~models.Q(status="void"),
                                    name="one_live_invoice_per_student_term"),
        ]

    @property
    def balance_kobo(self):
        return self.total_kobo - self.paid_kobo


class InvoiceLine(TenantScopedModel):
    KINDS = [("fee", "Fee"), ("discount", "Discount"), ("scholarship", "Scholarship"), ("adjustment", "Adjustment")]
    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE, related_name="lines")
    kind = models.CharField(max_length=12, choices=KINDS, default="fee")
    description = models.CharField(max_length=160)
    amount_kobo = models.BigIntegerField()  # negative for discounts/scholarships
    fee_item = models.ForeignKey(FeeItem, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["created_at"]


class Payment(TenantScopedModel):
    METHODS = [("cash", "Cash"), ("transfer", "Bank transfer"), ("pos", "POS card"), ("paystack", "Paystack (online)")]
    CONFIRMED, REVERSED = "confirmed", "reversed"

    invoice = models.ForeignKey(Invoice, on_delete=models.PROTECT, related_name="payments")
    amount_kobo = models.BigIntegerField()
    method = models.CharField(max_length=10, choices=METHODS)
    reference = models.CharField(max_length=100, help_text="Bank/teller/POS/Paystack reference")
    receipt_number = models.CharField(max_length=40)
    status = models.CharField(max_length=10, default=CONFIRMED)
    received_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    reversed_at = models.DateTimeField(null=True, blank=True)
    reversed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="+")
    reversal_reason = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["school", "reference"], name="uniq_payment_reference"),
            models.UniqueConstraint(fields=["school", "receipt_number"], name="uniq_receipt_number"),
            models.CheckConstraint(condition=models.Q(amount_kobo__gt=0), name="payment_positive"),
        ]


class Expense(TenantScopedModel):
    CATEGORIES = [("salaries", "Salaries"), ("utilities", "Utilities"), ("supplies", "Supplies"),
                  ("maintenance", "Maintenance"), ("transport", "Transport"), ("events", "Events"),
                  ("other", "Other")]
    category = models.CharField(max_length=12, choices=CATEGORIES)
    description = models.CharField(max_length=200)
    amount_kobo = models.BigIntegerField()
    spent_on = models.DateField()
    reference = models.CharField(max_length=100, blank=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    reversed_at = models.DateTimeField(null=True, blank=True)
    reversal_reason = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-spent_on"]


class PaystackTransaction(models.Model):
    """Every Paystack checkout we start. Applied at most once (idempotent by reference)."""

    INVOICE, SUBSCRIPTION, INDIVIDUAL = "invoice", "subscription", "individual"
    school = models.ForeignKey("tenants.School", null=True, blank=True, on_delete=models.CASCADE, related_name="+")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    reference = models.CharField(max_length=100, unique=True)
    purpose = models.CharField(max_length=12)
    object_id = models.CharField(max_length=40)
    amount_kobo = models.BigIntegerField()
    email = models.EmailField()
    status = models.CharField(max_length=12, default="initialized")  # initialized/success/failed/mismatch
    gateway_response = models.CharField(max_length=200, blank=True)
    applied_at = models.DateTimeField(null=True, blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class WebhookEvent(models.Model):
    """Raw webhook receipts (signature-verified ones only), for audit and replay protection."""

    provider = models.CharField(max_length=20, default="paystack")
    event = models.CharField(max_length=60)
    reference = models.CharField(max_length=100, blank=True, db_index=True)
    payload_hash = models.CharField(max_length=64, unique=True)
    received_at = models.DateTimeField(auto_now_add=True)
    processed = models.BooleanField(default=False)
