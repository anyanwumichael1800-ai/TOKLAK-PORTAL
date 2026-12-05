"""Two-step sign-in with an authenticator app (TOTP, RFC 6238).

* The secret is encrypted at rest with a key derived from DJANGO_SECRET_KEY.
  (Rotating DJANGO_SECRET_KEY therefore resets everyone's 2FA; see SECURITY.md.)
* Each code can be used once (replay protection), and 8 single-use recovery
  codes are issued, stored only as hashes.
"""
import base64
import hashlib
import secrets

import pyotp
import segno
from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.core.cache import cache
from django.utils import timezone

ISSUER = "TOKLAK PORTALS"


def _fernet():
    key = hashlib.sha256(("toklak-2fa:" + settings.SECRET_KEY).encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def encrypt(secret):
    return _fernet().encrypt(secret.encode()).decode()


def decrypt(token):
    try:
        return _fernet().decrypt(token.encode()).decode()
    except (InvalidToken, ValueError):
        return None


def new_secret():
    return pyotp.random_base32()


def provisioning_uri(secret, email):
    return pyotp.TOTP(secret).provisioning_uri(name=email, issuer_name=ISSUER)


def qr_svg(uri):
    return segno.make(uri, error="m").svg_inline(scale=5, dark="#111827")


def _clean(code):
    return "".join(ch for ch in (code or "") if ch.isalnum()).lower()


def check_totp(secret, code, user_id):
    """True if `code` is valid now (±30s) and hasn't been used before."""
    code = _clean(code)
    if not (secret and code.isdigit() and len(code) == 6):
        return False
    totp = pyotp.TOTP(secret)
    now = timezone.now()
    for offset in (-1, 0, 1):
        when = now.timestamp() + offset * totp.interval
        if totp.at(when) == code:
            step = int(when // totp.interval)
            key = f"totp-used:{user_id}:{step}"
            if cache.get(key):
                return False  # replay
            cache.set(key, 1, totp.interval * 3)
            return True
    return False


def new_recovery_codes(n=8):
    codes = [f"{secrets.token_hex(2)}-{secrets.token_hex(2)}" for _ in range(n)]
    return codes, [make_password(_clean(c)) for c in codes]


def use_recovery_code(user, code):
    code = _clean(code)
    for i, h in enumerate(user.recovery_code_hashes or []):
        if check_password(code, h):
            remaining = list(user.recovery_code_hashes)
            remaining.pop(i)
            user.recovery_code_hashes = remaining
            user.save(update_fields=["recovery_code_hashes"])
            return True
    return False


def verify_user_code(user, code):
    """Authenticator code or recovery code."""
    secret = decrypt(user.totp_secret_enc) if user.totp_secret_enc else None
    if check_totp(secret, code, user.pk):
        return True
    return use_recovery_code(user, code)


def enable(user, secret):
    codes, hashes = new_recovery_codes()
    user.totp_secret_enc = encrypt(secret)
    user.totp_enabled_at = timezone.now()
    user.recovery_code_hashes = hashes
    user.save(update_fields=["totp_secret_enc", "totp_enabled_at", "recovery_code_hashes"])
    return codes


def disable(user):
    user.totp_secret_enc = ""
    user.totp_enabled_at = None
    user.recovery_code_hashes = []
    user.save(update_fields=["totp_secret_enc", "totp_enabled_at", "recovery_code_hashes"])
