"""Owner-only cost meter configuration. Prices are entered by the owner from
each provider's current pricing page; the platform never invents prices."""
from decimal import Decimal

from django.db import models


class CostSettings(models.Model):
    """Single row (pk=1)."""

    usd_to_ngn = models.DecimalField("₦ per US$1", max_digits=10, decimal_places=2, default=Decimal("0"),
                                     help_text="Your current exchange rate, used to convert US$ prices.")
    monthly_budget_ngn = models.DecimalField("Monthly budget (₦)", max_digits=14, decimal_places=2,
                                             default=Decimal("0"))
    warn_percent = models.PositiveSmallIntegerField("Warn at % of budget", default=80)
    updated_at = models.DateTimeField(auto_now=True)

    @classmethod
    def get(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class CostItem(models.Model):
    FIXED, PER_UNIT = "fixed", "per_unit"
    KIND_CHOICES = [(FIXED, "Fixed monthly price"), (PER_UNIT, "Price per usage")]
    METRICS = [
        ("emails_sent", "Emails sent"),
        ("active_users", "Active users this month"),
        ("db_size_mb", "Database size (MB)"),
        ("ai_tokens_thousands", "AI tokens (thousands)"),
        ("sms_sent", "SMS sent"),
        ("whatsapp_sent", "WhatsApp messages sent"),
        ("voice_heard_minutes", "Omega voice: minutes heard"),
        ("voice_spoken_minutes", "Omega voice: minutes spoken"),
    ]
    CURRENCIES = [("USD", "US$"), ("NGN", "₦")]

    provider = models.CharField(max_length=40, help_text="e.g. Render, Supabase, Resend, OpenAI")
    label = models.CharField(max_length=80, help_text='e.g. "Web service (Starter)"')
    kind = models.CharField(max_length=10, choices=KIND_CHOICES, default=FIXED)
    metric = models.CharField(max_length=30, choices=METRICS, blank=True)
    amount = models.DecimalField(max_digits=12, decimal_places=4,
                                 help_text="Fixed: price per month. Usage: price per 'units' below.")
    per_units = models.PositiveIntegerField(default=1, help_text="Usage pricing: the price above is for this many units")
    free_units = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0"),
                                     help_text="Usage included free each month")
    currency = models.CharField(max_length=3, choices=CURRENCIES, default="USD")
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["provider", "label"]

    def __str__(self):
        return f"{self.provider}: {self.label}"
