"""Private video/audio calls in direct School Connect conversations (Daily).
Rooms are private (a meeting token is required), expire after 2 hours, and only
the conversation's participants can get a token. Calls aren't recorded."""
import os
import secrets

import requests
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from apps.core import audit
from apps.core.integrations import is_configured

from .models import CallRoom, Conversation, Message

API = "https://api.daily.co/v1"
LIFETIME = timezone.timedelta(hours=2)


class CallError(Exception):
    pass


def enabled():
    return is_configured("daily")


def _headers():
    return {"Authorization": f"Bearer {os.environ['DAILY_API_KEY']}"}


def _post(path, body):
    try:
        r = requests.post(f"{API}{path}", json=body, headers=_headers(), timeout=15)
        data = r.json()
    except (requests.RequestException, ValueError) as exc:
        raise CallError("Couldn't reach the video service. Try again.") from exc
    if r.status_code >= 300:
        raise CallError(f"The video service refused: {str(data.get('info') or data.get('error') or r.status_code)[:120]}")
    return data


def current_room(conversation):
    return CallRoom.objects.filter(conversation=conversation, expires_at__gt=timezone.now() + timezone.timedelta(minutes=5)).first()


@transaction.atomic
def start(*, user, conversation, request=None):
    if not enabled():
        raise CallError("Video calls aren't set up yet.")
    if conversation.kind != Conversation.DIRECT:
        raise CallError("Calls are available in one-to-one conversations.")
    if not conversation.participants.filter(user=user).exists():
        raise CallError("You're not in this conversation.")
    room = current_room(conversation)
    if room:
        return room, False
    exp = timezone.now() + LIFETIME
    name = f"tk-{secrets.token_hex(8)}"
    data = _post("/rooms", {"name": name, "privacy": "private", "properties": {
        "exp": int(exp.timestamp()), "max_participants": max(2, conversation.participants.count()),
        "enable_chat": False, "eject_at_room_exp": True}})
    room = CallRoom.objects.create(school=conversation.school, conversation=conversation, name=data.get("name", name),
                                   url=data["url"], expires_at=exp, started_by=user)
    Message.objects.create(school=conversation.school, conversation=conversation, sender=user,
                           body="📹 Started a video call. Open the conversation and press “Join call” (link works for 2 hours).")
    from apps.notifications.services import notify
    others = [p.user for p in conversation.participants.select_related("user") if p.user_id != user.pk]
    notify(others, school=conversation.school, category="messages",
           title=f"{user.full_name or user.email} is calling you",
           body="Join the video call in School Connect.", url=reverse("connect:call_join", args=[conversation.pk]),
           dedupe_key=f"call:{room.pk}")
    audit.record("connect.call_started", request=request, school=conversation.school, target=room,
                 summary=f"Video call started in conversation #{conversation.pk}")
    return room, True


def token_for(*, user, room):
    exp = min(room.expires_at, timezone.now() + LIFETIME)
    data = _post("/meeting-tokens", {"properties": {"room_name": room.name, "user_name": (user.full_name or "Guest")[:60],
                                                    "exp": int(exp.timestamp()), "is_owner": room.started_by_id == user.pk}})
    return data["token"]
