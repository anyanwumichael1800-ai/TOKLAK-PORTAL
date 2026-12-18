"""Omega on WhatsApp for parents.

A parent links their WhatsApp number by sending a one-time code that only their
signed-in account can see. Message text is never stored: only message ids (to
ignore Meta's retries) and when the number last wrote.
"""
import hashlib
import secrets

from django.conf import settings
from django.db import models
from django.utils import timezone

CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no 0/O, 1/I/L


def hash_code(code):
    return hashlib.sha256(code.strip().upper().encode()).hexdigest()


class WhatsAppLink(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="whatsapp_link")
    phone = models.CharField(max_length=16, unique=True)  # international digits, e.g. 2348031234567
    linked_at = models.DateTimeField(default=timezone.now)
    last_message_at = models.DateTimeField(null=True, blank=True)

    def masked(self):
        return f"+{self.phone[:3]} ••• ••• {self.phone[-4:]}"


class WhatsAppLinkCode(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    code_hash = models.CharField(max_length=64, unique=True)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)

    @classmethod
    def issue(cls, user, minutes=15):
        """Replace any unused code with a fresh one; returns the plain code (shown once)."""
        cls.objects.filter(user=user, used_at__isnull=True).delete()
        while True:
            code = "LINK-" + "".join(secrets.choice(CODE_ALPHABET) for _ in range(6))
            if not cls.objects.filter(code_hash=hash_code(code)).exists():
                break
        cls.objects.create(user=user, code_hash=hash_code(code),
                           expires_at=timezone.now() + timezone.timedelta(minutes=minutes))
        return code


class WhatsAppInbound(models.Model):
    """Ids of messages already handled (Meta retries webhooks). No content kept."""
    message_id = models.CharField(max_length=128, unique=True)
    received_at = models.DateTimeField(auto_now_add=True, db_index=True)
