from decimal import Decimal, InvalidOperation


class MoneyError(ValueError):
    pass


def to_kobo(value):
    """'12,500' / '12500.50' / 12500 → kobo (int). Rejects negatives and junk."""
    try:
        d = Decimal(str(value).replace(",", "").replace("₦", "").strip())
    except InvalidOperation as exc:
        raise MoneyError("Enter an amount in naira, e.g. 25000 or 25,000.50") from exc
    if d < 0:
        raise MoneyError("Amount can't be negative.")
    if d != d.quantize(Decimal("0.01")):
        raise MoneyError("Use at most 2 decimal places.")
    return int(d * 100)
