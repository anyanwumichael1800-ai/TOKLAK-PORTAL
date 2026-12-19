"""Replies for forms sent by static/js/outbox.js (registers and score sheets that may
have been kept on a phone while offline). They get JSON instead of a redirect, so the
phone knows for sure whether the save worked."""
from django.http import JsonResponse


def is_offline_send(request):
    return request.headers.get("X-Toklak-Offline") == "1"


def reply(ok, message="", next_url=""):
    return JsonResponse({"ok": bool(ok), "message": message, "next": next_url})
