"""Email verification.

Enforced only when it can work: by default ("auto") it is required once Resend
is configured, so a school is never locked out because email isn't set up.
Set REQUIRE_EMAIL_VERIFICATION=1 or 0 to force it on or off.
"""
from django.conf import settings
from django.core import signing
from django.urls import reverse
from django.utils import timezone

from apps.core.email import send_email
from apps.core.integrations import is_configured

SALT = "toklak-email-verify"
MAX_AGE = 60 * 60 * 24 * 3  # 3 days


def required():
    mode = getattr(settings, "REQUIRE_EMAIL_VERIFICATION", "auto")
    if mode == "auto":
        return is_configured("resend")
    return mode in ("1", "true", "yes", "on")


def needs_verification(user):
    return required() and user.is_authenticated and user.email_verified_at is None


def make_token(user):
    return signing.dumps({"u": user.pk, "e": user.email.lower()}, salt=SALT)


def check_token(token):
    """Return the user id if the token is valid and still matches the account's email."""
    from .models import User

    try:
        data = signing.loads(token, salt=SALT, max_age=MAX_AGE)
    except signing.BadSignature:
        return None
    user = User.objects.filter(pk=data.get("u")).first()
    if user is None or user.email.lower() != data.get("e"):
        return None
    return user


def mark_verified(user):
    if user.email_verified_at is None:
        user.email_verified_at = timezone.now()
        user.save(update_fields=["email_verified_at"])


def send(request, user):
    link = request.build_absolute_uri(reverse("accounts:verify_email", args=[make_token(user)]))
    return send_email(user.email, "Confirm your email for TOKLAK PORTALS",
                      f"Hello {user.full_name},\n\nPlease confirm your email address (link valid 3 days):\n{link}\n\n"
                      "If you didn't create a TOKLAK PORTALS account, ignore this email.")
