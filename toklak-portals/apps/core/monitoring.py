"""Sentry error monitoring, with personal data stripped before sending."""
import os


def scrub(event, hint):
    req = event.get("request") or {}
    for key in ("data", "cookies", "query_string", "env"):
        req.pop(key, None)
    if "headers" in req:
        req["headers"] = {k: v for k, v in req["headers"].items() if k.lower() in ("user-agent", "referer")}
    event.pop("user", None)
    return event


def init_sentry(dsn):
    import sentry_sdk
    sentry_sdk.init(dsn=dsn, send_default_pii=False, before_send=scrub,
                    environment=os.environ.get("SENTRY_ENVIRONMENT", "production"),
                    traces_sample_rate=float(os.environ.get("SENTRY_TRACES_SAMPLE_RATE", "0.05")))
