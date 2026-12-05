"""Django email backend that delivers through the shared Resend service, so
built-in flows (password reset) use the same provider and the same
"not configured" behaviour as the rest of the platform."""
from django.core.mail.backends.base import BaseEmailBackend

from .email import send_email


class ResendEmailBackend(BaseEmailBackend):
    def send_messages(self, email_messages):
        sent = 0
        for msg in email_messages:
            for to in msg.to:
                if send_email(to, msg.subject, msg.body):
                    sent += 1
        return sent
