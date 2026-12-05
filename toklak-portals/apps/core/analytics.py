"""Privacy-first product analytics (PostHog), sent from the SERVER so no tracking
script runs on pages with children's data. Only anonymous facts are sent: a
hashed user id, role, plan, and the page path with every number replaced by
":id". No names, emails, phone numbers, IPs or page content."""
import hashlib
import re
import threading

import requests
from django.conf import settings

SKIP = ("/static/", "/files/", "/app/files/", "/healthz", "/sw.js", "/manifest.webmanifest", "/webhooks/")


def enabled():
    return bool(getattr(settings, "POSTHOG_API_KEY", ""))


def anon(value):
    return hashlib.sha256(f"toklak:{settings.SECRET_KEY}:{value}".encode()).hexdigest()[:24]


def clean_path(path):
    path = re.sub(r"/\d+(?=/|$)", "/:id", path)
    return re.sub(r"/[0-9a-f]{8}-[0-9a-f-]{27,}(?=/|$)", "/:uuid", path)


def _send(payload):
    try:
        requests.post(f"{settings.POSTHOG_HOST}/capture/", json=payload, timeout=3)
    except requests.RequestException:
        pass  # analytics must never affect the app


def capture(event, distinct_id, properties=None, sync=False):
    if not enabled():
        return
    payload = {"api_key": settings.POSTHOG_API_KEY, "event": event, "distinct_id": distinct_id,
               "properties": {"$process_person_profile": False, **(properties or {})}}
    if sync:
        _send(payload)
    else:
        threading.Thread(target=_send, args=(payload,), daemon=True).start()


class AnalyticsMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if enabled() and request.method == "GET" and response.status_code == 200 \
                and not request.path.startswith(SKIP) and "text/html" in response.get("Content-Type", ""):
            user = getattr(request, "user", None)
            m = getattr(request, "membership", None)
            props = {"$current_url": clean_path(request.path), "path": clean_path(request.path),
                     "role": getattr(getattr(m, "role", None), "key", "visitor"),
                     "school": anon(getattr(getattr(request, "school", None), "pk", "none"))}
            capture("$pageview", anon(user.pk) if user and user.is_authenticated else "anonymous", props)
        return response
