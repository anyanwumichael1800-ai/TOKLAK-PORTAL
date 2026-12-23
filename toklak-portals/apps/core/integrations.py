"""Central integration registry.

Reports whether each provider's credentials are present. Presence is reported
as CONFIGURED, never VERIFIED: a variable being set does not prove it works.
Secret values are never returned.
"""
import os
from dataclasses import dataclass, field

REQUIRED = "Required"
OPTIONAL = "Optional"

NOT_CONFIGURED = "Not Configured"
CONFIGURED = "Configured"
AWAITING = "Awaiting Credentials"
DISABLED = "Disabled"


@dataclass(frozen=True)
class Provider:
    key: str
    name: str
    purpose: str
    level: str
    env_vars: tuple
    optional_vars: tuple = ()
    used_by: tuple = field(default_factory=tuple)
    phase: str = ""


PROVIDERS = (
    Provider("supabase_db", "Supabase Postgres", "Primary database", REQUIRED,
             ("DATABASE_URL",), used_by=("All modules",), phase="A"),
    Provider("supabase", "Supabase Storage", "Private file storage (photos, PDFs, videos)", OPTIONAL,
             ("SUPABASE_URL", "SUPABASE_SERVICE_ROLE_KEY"),
             used_by=("Message attachments", "Classroom activities"), phase="D"),
    Provider("openai", "OpenAI", "AI functionality", OPTIONAL, ("OPENAI_API_KEY",), ("OPENAI_MODEL", "OPENAI_VISION_MODEL"),
             used_by=("Omega (AI)",), phase="G"),
    Provider("paystack", "Paystack", "Sole payment gateway", OPTIONAL,
             ("PAYSTACK_PUBLIC_KEY", "PAYSTACK_SECRET_KEY"),
             used_by=("Subscriptions", "Personal AI plans"), phase="F"),
    Provider("resend", "Resend", "Transactional email", OPTIONAL, ("RESEND_API_KEY", "EMAIL_FROM"),
             used_by=("Invitations", "Notifications"), phase="A"),
    Provider("termii", "Termii", "SMS and OTP", OPTIONAL, ("TERMII_API_KEY", "TERMII_SENDER_ID"),
             used_by=("SMS notifications",), phase="D"),
    Provider("fcm", "Firebase Cloud Messaging", "Push notifications", OPTIONAL,
             ("FCM_PROJECT_ID", "FCM_CLIENT_EMAIL", "FCM_PRIVATE_KEY", "FCM_WEB_API_KEY", "FCM_SENDER_ID", "FCM_APP_ID",
              "FCM_VAPID_KEY"), used_by=("Push notifications on phones and computers",), phase="D"),
    Provider("whatsapp", "WhatsApp Business Cloud API", "Official WhatsApp messaging", OPTIONAL,
             ("WHATSAPP_ACCESS_TOKEN", "WHATSAPP_PHONE_NUMBER_ID", "WHATSAPP_BUSINESS_ACCOUNT_ID",
              "WHATSAPP_VERIFY_TOKEN"), used_by=("WhatsApp notifications",), phase="D"),
    Provider("google_maps", "Google Maps", "Route maps for school buses", OPTIONAL, ("GOOGLE_MAPS_API_KEY",),
             used_by=("Transport → Routes → Map",), phase="H"),
    Provider("daily", "Daily", "Private video calls in School Connect", OPTIONAL, ("DAILY_API_KEY",),
             used_by=("School Connect video calls",), phase="D"),
    Provider("elevenlabs", "ElevenLabs", "Lets adults give Omega a copy of their own voice (owner-only)", OPTIONAL,
             ("ELEVENLABS_API_KEY",), used_by=("Omega: My own voice",), phase="G"),
    Provider("agora", "Agora", "Not needed: TOKLAK uses Daily for calls", OPTIONAL,
             ("AGORA_APP_ID", "AGORA_APP_CERTIFICATE"), used_by=(), phase="D"),
    Provider("sentry", "Sentry", "Error monitoring (no personal data sent)", OPTIONAL, ("SENTRY_DSN",), used_by=("Monitoring",), phase="J"),
    Provider("posthog", "PostHog", "Product analytics (anonymous, sent from the server)", OPTIONAL, ("POSTHOG_API_KEY",),
             used_by=("Analytics",), phase="I"),
    Provider("gcv", "Google Cloud Vision", "Reads text from photos of documents (OCR)", OPTIONAL,
             ("GOOGLE_CLOUD_VISION_API_KEY",), used_by=("Omega document reading",), phase="G"),
)


def _is_set(name):
    return bool(os.environ.get(name, "").strip())


def provider_status(provider):
    present = [v for v in provider.env_vars if _is_set(v)]
    if len(present) == len(provider.env_vars):
        status = CONFIGURED
    elif present:
        status = AWAITING
    else:
        status = NOT_CONFIGURED
    return {
        "key": provider.key,
        "name": provider.name,
        "purpose": provider.purpose,
        "level": provider.level,
        "status": status,
        "missing": [v for v in provider.env_vars if not _is_set(v)],
        "used_by": provider.used_by,
        "phase": provider.phase,
    }


def all_statuses():
    return [provider_status(p) for p in PROVIDERS]


def is_configured(key):
    for p in PROVIDERS:
        if p.key == key:
            return provider_status(p)["status"] == CONFIGURED
    return False
