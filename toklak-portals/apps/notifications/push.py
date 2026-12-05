"""Push notifications through Firebase Cloud Messaging (HTTP v1).

The server signs a short Google OAuth assertion with the service-account key
(FCM_CLIENT_EMAIL + FCM_PRIVATE_KEY), swaps it for an access token, and sends a
small data message (title, body, internal link) to each of the user's devices.
Dead device tokens are removed. Message text is kept short and never includes
more than the in-app notification already shows."""
import base64
import json
import os
import time

import requests
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from django.core.cache import cache
from django.utils import timezone

from apps.core.integrations import is_configured

SCOPE = "https://www.googleapis.com/auth/firebase.messaging"
TOKEN_URL = "https://oauth2.googleapis.com/token"


def enabled():
    return is_configured("fcm")


def web_config():
    """The public browser config (these values are designed to be public)."""
    e = os.environ
    return {"apiKey": e.get("FCM_WEB_API_KEY", ""), "projectId": e.get("FCM_PROJECT_ID", ""),
            "messagingSenderId": e.get("FCM_SENDER_ID", ""), "appId": e.get("FCM_APP_ID", ""),
            "vapidKey": e.get("FCM_VAPID_KEY", "")}


def _b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _private_key():
    pem = os.environ["FCM_PRIVATE_KEY"].replace("\\n", "\n").encode()
    return serialization.load_pem_private_key(pem, password=None)


def access_token():
    cached = cache.get("fcm:access_token")
    if cached:
        return cached
    now = int(time.time())
    header = _b64(json.dumps({"alg": "RS256", "typ": "JWT"}).encode())
    claims = _b64(json.dumps({"iss": os.environ["FCM_CLIENT_EMAIL"], "scope": SCOPE, "aud": TOKEN_URL,
                              "iat": now, "exp": now + 3600}).encode())
    signing_input = f"{header}.{claims}".encode()
    sig = _private_key().sign(signing_input, padding.PKCS1v15(), hashes.SHA256())
    r = requests.post(TOKEN_URL, timeout=15, data={"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                                                   "assertion": f"{header}.{claims}.{_b64(sig)}"})
    r.raise_for_status()
    data = r.json()
    cache.set("fcm:access_token", data["access_token"], max(60, int(data.get("expires_in", 3600)) - 300))
    return data["access_token"]


def send_to_user(user, *, title, body, url=""):
    """Returns (sent_count, detail)."""
    from .models import DeviceToken
    devices = list(DeviceToken.objects.filter(user=user))
    if not devices:
        return 0, "No device has turned on push"
    try:
        token = access_token()
    except (requests.RequestException, KeyError, ValueError) as exc:
        return 0, f"Firebase sign-in failed: {exc.__class__.__name__}"
    endpoint = f"https://fcm.googleapis.com/v1/projects/{os.environ['FCM_PROJECT_ID']}/messages:send"
    sent, last = 0, ""
    for d in devices:
        msg = {"message": {"token": d.token, "data": {"title": title[:120], "body": body[:240], "url": url or "/app/"},
                           "webpush": {"headers": {"Urgency": "high", "TTL": "86400"}}}}
        try:
            r = requests.post(endpoint, json=msg, timeout=15, headers={"Authorization": f"Bearer {token}"})
        except requests.RequestException as exc:
            last = exc.__class__.__name__
            continue
        if r.status_code == 200:
            sent += 1
            DeviceToken.objects.filter(pk=d.pk).update(last_used_at=timezone.now())
        elif r.status_code in (400, 404) and ("UNREGISTERED" in r.text or "INVALID_ARGUMENT" in r.text):
            d.delete()  # the browser unsubscribed or the token is no longer valid
            last = "Removed an expired device"
        else:
            last = f"Firebase HTTP {r.status_code}"
    return sent, ("" if sent else last)
