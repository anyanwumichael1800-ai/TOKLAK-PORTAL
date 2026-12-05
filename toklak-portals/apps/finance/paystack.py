"""Paystack: the ONLY payment gateway (spec §10).

* Checkout is initialized server-side; the browser never sees the secret key.
* A payment counts only after server-side verification (GET /transaction/verify)
  confirms status=success, the exact amount and NGN currency.
* Webhooks are accepted only with a valid HMAC-SHA512 signature, and even then
  the transaction is re-verified with Paystack before anything is applied.
* Applying is idempotent: a reference is applied once, however many times
  Paystack calls back.
"""
import hashlib
import hmac
import os
import secrets

import requests

from apps.core.integrations import is_configured

API = "https://api.paystack.co"


class PaystackError(Exception):
    pass


def enabled():
    return is_configured("paystack")


def _headers():
    return {"Authorization": f"Bearer {os.environ['PAYSTACK_SECRET_KEY']}", "Content-Type": "application/json"}


def new_reference(prefix):
    return f"{prefix}-{secrets.token_hex(10)}"


def initialize(*, email, amount_kobo, reference, callback_url, metadata=None):
    if not enabled():
        raise PaystackError("Online payment isn't set up for this platform yet.")
    try:
        r = requests.post(f"{API}/transaction/initialize", headers=_headers(), timeout=20, json={
            "email": email, "amount": int(amount_kobo), "currency": "NGN", "reference": reference,
            "callback_url": callback_url, "metadata": metadata or {}})
        data = r.json()
    except (requests.RequestException, ValueError) as exc:
        raise PaystackError("Couldn't reach Paystack. Please try again.") from exc
    if r.status_code >= 300 or not data.get("status"):
        raise PaystackError(data.get("message") or "Paystack refused to start the payment.")
    return data["data"]["authorization_url"]


def verify(reference):
    """Returns Paystack's transaction data dict (trusted: fetched by us with our key)."""
    if not enabled():
        raise PaystackError("Online payment isn't set up.")
    try:
        r = requests.get(f"{API}/transaction/verify/{reference}", headers=_headers(), timeout=20)
        data = r.json()
    except (requests.RequestException, ValueError) as exc:
        raise PaystackError("Couldn't reach Paystack to confirm the payment.") from exc
    if r.status_code >= 300 or not data.get("status"):
        raise PaystackError(data.get("message") or "Paystack couldn't confirm this payment.")
    return data["data"]


def valid_signature(raw_body: bytes, signature: str) -> bool:
    if not enabled() or not signature:
        return False
    expected = hmac.new(os.environ["PAYSTACK_SECRET_KEY"].encode(), raw_body, hashlib.sha512).hexdigest()
    return hmac.compare_digest(expected, signature)
