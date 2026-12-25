"""
TOKLAK PORTALS — Django settings.

All secrets come from environment variables (see .env.example).
Locally, a .env file is loaded if present. On Render, set variables in the
service's Environment tab. Nothing secret is hardcoded here.
"""
from pathlib import Path
import os

import dj_database_url
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent

try:  # optional: load .env for local development
    from dotenv import load_dotenv

    load_dotenv(BASE_DIR / ".env")
except ImportError:  # pragma: no cover
    pass


def env_bool(name: str, default: bool = False) -> bool:
    return os.environ.get(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


DEBUG = env_bool("DJANGO_DEBUG", False)

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "")
if not SECRET_KEY:
    if DEBUG:
        SECRET_KEY = "dev-only-insecure-key-do-not-use-in-production"
    else:
        raise ImproperlyConfigured("DJANGO_SECRET_KEY must be set when DJANGO_DEBUG is off.")

ALLOWED_HOSTS = [h.strip() for h in os.environ.get("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",") if h.strip()]
RENDER_EXTERNAL_HOSTNAME = os.environ.get("RENDER_EXTERNAL_HOSTNAME")
if RENDER_EXTERNAL_HOSTNAME:
    ALLOWED_HOSTS.append(RENDER_EXTERNAL_HOSTNAME)
# Full address of the site, used for links in emails sent by scheduled jobs.
SITE_URL = os.environ.get("SITE_URL", "").rstrip("/") or (f"https://{RENDER_EXTERNAL_HOSTNAME}" if RENDER_EXTERNAL_HOSTNAME else "")

CSRF_TRUSTED_ORIGINS = [o.strip() for o in os.environ.get("DJANGO_CSRF_TRUSTED_ORIGINS", "").split(",") if o.strip()]
if RENDER_EXTERNAL_HOSTNAME:
    CSRF_TRUSTED_ORIGINS.append(f"https://{RENDER_EXTERNAL_HOSTNAME}")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "apps.core",
    "apps.tenants",
    "apps.accounts",
    "apps.students",
    "apps.familylink",
    "apps.academics",
    "apps.attendance",
    "apps.results",
    "apps.notifications",
    "apps.connect",
    "apps.events",
    "apps.activities",
    "apps.finance",
    "apps.billing",
    "apps.store",
    "apps.ai",
    "apps.ops",
    "apps.reports",
    "apps.planning",
    "apps.cbt",
    "apps.safeguard",
    "apps.staff",
    "apps.clocking",
    "apps.growth",
    "apps.whatsapp",
    "apps.practice",
    "apps.homework",
    "apps.earlywarning",
    "apps.consent",
    "apps.merits",
    "apps.records",
    "apps.learning",
    "apps.help",
    "apps.navigation",
    "apps.dashboard",
    "apps.platform_admin",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "apps.core.middleware.SecurityHeadersMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    # Resolves request.school / request.membership from the server-side session
    # and re-verifies membership on every request.
    "apps.tenants.middleware.TenantMiddleware",
    "apps.billing.middleware.EntitlementMiddleware",
    "apps.core.middleware.LastSeenMiddleware",
    "apps.core.middleware.UserLanguageMiddleware",
    "apps.core.analytics.AnalyticsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "apps.navigation.context_processors.navigation",
                "apps.notifications.context_processors.unread",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

# Database: Supabase Postgres via DATABASE_URL (use the pooler connection string
# on Render). Falls back to local SQLite only when DATABASE_URL is unset.
DATABASES = {
    "default": dj_database_url.parse(
        os.environ.get("DATABASE_URL", "").strip() or f"sqlite:///{BASE_DIR / 'db.sqlite3'}",
        conn_max_age=int(os.environ.get("DB_CONN_MAX_AGE", "60")),
        ssl_require=env_bool("DB_SSL_REQUIRE", False),
    )
}

AUTH_USER_MODEL = "accounts.User"
AUTHENTICATION_BACKENDS = ["django.contrib.auth.backends.ModelBackend"]
LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "dashboard:home"
LOGOUT_REDIRECT_URL = "accounts:login"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 10}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-gb"
TIME_ZONE = "Africa/Lagos"
USE_I18N = True
LANGUAGES = [("en", "English"), ("yo", "Yorùbá"), ("ig", "Igbo"), ("ha", "Hausa")]
LOCALE_PATHS = [BASE_DIR / "locale"]
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"
        if DEBUG
        else "whitenoise.storage.CompressedManifestStaticFilesStorage"
    },
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Subscriptions: days a school keeps full access after its paid period ends.
SUBSCRIPTION_GRACE_DAYS = int(os.environ.get("SUBSCRIPTION_GRACE_DAYS", "7"))
SUBSCRIPTION_TRIAL_DAYS = int(os.environ.get("SUBSCRIPTION_TRIAL_DAYS", "30"))
LIBRARY_FINE_PER_DAY_KOBO = int(os.environ.get("LIBRARY_FINE_PER_DAY_KOBO", "5000"))  # ₦50/day by default

# Private uploads. "local" keeps files under MEDIA_ROOT (development only: Render's
# disk is wiped on every deploy). "supabase" uses a private Supabase Storage bucket.
FILE_STORAGE = os.environ.get("FILE_STORAGE", "local").strip().lower()
MEDIA_ROOT = Path(os.environ.get("MEDIA_ROOT", BASE_DIR / "private_media"))
DATA_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024
DATA_UPLOAD_MAX_NUMBER_FIELDS = 8000  # the batch forms table: up to 200 forms x ~20 boxes
FILE_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024

# Database cache: shared by all Gunicorn workers, so login throttling counts every
# attempt. Table is created by `createcachetable` in build.sh.
CACHES = {"default": {"BACKEND": "django.core.cache.backends.db.DatabaseCache", "LOCATION": "toklak_cache"}}

# Sessions & security
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_AGE = 60 * 60 * 12  # 12 hours
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
X_FRAME_OPTIONS = "DENY"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
if not DEBUG:
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_SSL_REDIRECT = env_bool("DJANGO_SECURE_SSL_REDIRECT", True)
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_HSTS_SECONDS = int(os.environ.get("DJANGO_HSTS_SECONDS", "3600"))
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True

# Login throttling
LOGIN_RATE_LIMIT_ATTEMPTS = int(os.environ.get("LOGIN_RATE_LIMIT_ATTEMPTS", "5"))
LOGIN_RATE_LIMIT_WINDOW_SECONDS = int(os.environ.get("LOGIN_RATE_LIMIT_WINDOW_SECONDS", "900"))

# Email: Resend when configured, otherwise console (development).
EMAIL_FROM = os.environ.get("EMAIL_FROM", "TOKLAK PORTALS <no-reply@localhost>")
DEFAULT_FROM_EMAIL = EMAIL_FROM
EMAIL_BACKEND = "apps.core.email_backend.ResendEmailBackend"
PASSWORD_RESET_TIMEOUT = 60 * 60 * 2  # reset links valid for 2 hours

# Email verification: "auto" = required once Resend is configured; "1"/"0" to force.
REQUIRE_EMAIL_VERIFICATION = os.environ.get("REQUIRE_EMAIL_VERIFICATION", "auto").strip().lower()

# Platform owner: the only account that may see the platform cost meter.
PLATFORM_OWNER_EMAIL = os.environ.get("PLATFORM_OWNER_EMAIL", "").strip().lower()
# Shown on Help & Documentation → Contact support when set.
SUPPORT_EMAIL = os.environ.get("SUPPORT_EMAIL", "").strip()

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": os.environ.get("LOG_LEVEL", "INFO")},
}

# Django admin is disabled unless a secret path is configured (e.g. "ops-7f3k2/").
DJANGO_ADMIN_PATH = os.environ.get("DJANGO_ADMIN_PATH", "").strip()

# ---- Monitoring & analytics (optional) ----
SENTRY_DSN = os.environ.get("SENTRY_DSN", "").strip()
if SENTRY_DSN:
    from apps.core.monitoring import init_sentry
    init_sentry(SENTRY_DSN)

POSTHOG_API_KEY = os.environ.get("POSTHOG_API_KEY", "").strip()
POSTHOG_HOST = (os.environ.get("POSTHOG_HOST", "").strip() or "https://us.i.posthog.com").rstrip("/")
