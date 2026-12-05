"""Money is stored as integer kobo everywhere. Display with {{ value|naira }}."""
from django import template

register = template.Library()


@register.filter
def naira(kobo):
    if kobo is None or kobo == "":
        return "—"
    kobo = int(kobo)
    sign = "-" if kobo < 0 else ""
    kobo = abs(kobo)
    whole, rem = divmod(kobo, 100)
    return f"{sign}₦{whole:,}" + (f".{rem:02d}" if rem else "")
