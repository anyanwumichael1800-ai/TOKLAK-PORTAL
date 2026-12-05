""""My own voice": a copy of a person's OWN voice (ElevenLabs Instant Voice Cloning)
that Omega uses only when it speaks to that same person.

Safeguards:
* Adults only: never for students.
* The person records it live in the browser by reading a consent statement that
  includes their own name; the recording is written down and checked before any
  copy is made, so a clip of someone else can't simply be uploaded.
* The copy is used ONLY to read Omega's replies to its owner: never in messages,
  calls, notices or anything another person hears.
* One tap deletes it from ElevenLabs and from TOKLAK. The recording itself is not
  stored by TOKLAK.
"""
import os
import re
import unicodedata

import requests
from django.utils import timezone

from apps.core import audit
from apps.core.integrations import is_configured

API = "https://api.elevenlabs.io/v1"
CONSENT = ("My name is {name}. I am creating a copy of my own voice for Omega in TOKLAK PORTALS. "
           "Only I will hear it, and I can delete it at any time.")
READING = ("Good morning. Today we will check the timetable, mark attendance and look at the results for the term. "
           "Please remember that the school bus leaves at three o'clock, and parents' day is next Friday. "
           "Thank you, and have a wonderful day.")
MIN_SECONDS = 20


class CloneError(Exception):
    pass


def enabled():
    return is_configured("elevenlabs")


def model_id():
    return os.environ.get("ELEVENLABS_MODEL", "").strip() or "eleven_multilingual_v2"


def _headers():
    return {"xi-api-key": os.environ["ELEVENLABS_API_KEY"]}


def is_adult_member(membership):
    """Students (and anyone linked to a student record) can't copy their voice."""
    if membership is None or getattr(membership.role, "key", "") == "student":
        return False
    from apps.students.models import Student
    return not Student.objects.filter(user=membership.user).exists()


def consent_text(user):
    return CONSENT.format(name=(user.full_name or user.email).strip())


def _norm(t):
    t = unicodedata.normalize("NFKD", t or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z ]+", " ", t)


def consent_spoken(transcript, user):
    """Did they actually say the consent statement, with their own name?"""
    said = set(_norm(transcript).split())
    names = [w for w in _norm(user.full_name or "").split() if len(w) > 1]
    if names and not any(n in said for n in names):
        return False
    must = {"copy", "own", "voice", "delete"}
    return len(must & said) >= 3


def create(*, membership, recording, seconds, request=None):
    """Make the copy from a live recording. Returns the VoiceProfile."""
    from . import voice
    from .models import VoiceProfile
    user = membership.user
    if not enabled():
        raise CloneError("Voice copying isn't set up on this platform yet.")
    if not is_adult_member(membership):
        raise CloneError("Copying a voice is only available to adults (staff and parents).")
    if (seconds or 0) < MIN_SECONDS:
        raise CloneError(f"Please read the whole text: at least {MIN_SECONDS} seconds of speech are needed.")
    try:
        heard = voice.transcribe(recording)
    except voice.VoiceError as exc:
        raise CloneError(str(exc)) from exc
    if not consent_spoken(heard, user):
        raise CloneError("I couldn't hear the consent statement with your name. Please read it out clearly in "
                         "your own voice and try again.")
    recording.seek(0)
    ctype = (recording.content_type or "audio/webm").split(";")[0]
    try:
        r = requests.post(f"{API}/voices/add", headers=_headers(), timeout=90,
                          data={"name": f"TOKLAK user {user.pk}", "description": "Owner-only Omega voice (TOKLAK)",
                                "remove_background_noise": "true"},
                          files=[("files", (f"me.{voice.EXT.get(ctype, 'webm')}", recording.read(), ctype))])
        data = r.json()
    except (requests.RequestException, ValueError) as exc:
        raise CloneError("The voice service didn't answer. Please try again.") from exc
    if r.status_code >= 300 or not data.get("voice_id"):
        detail = data.get("detail") if isinstance(data, dict) else ""
        msg = detail.get("message") if isinstance(detail, dict) else str(detail or "")
        raise CloneError(f"The voice service couldn't make the copy{': ' + msg[:120] if msg else ''}.")
    prof, _ = VoiceProfile.objects.get_or_create(user=user)
    old = prof.own_voice_id
    prof.own_voice_id, prof.own_voice_created_at = data["voice_id"], timezone.now()
    prof.consent_text, prof.use_own = heard[:1000], True
    prof.save()
    if old:
        _delete_remote(old)
    audit.record("omega.own_voice_created", request=request, school=membership.school, target=user,
                 summary="Created an owner-only copy of their own voice for Omega")
    return prof


def _delete_remote(voice_id):
    try:
        requests.delete(f"{API}/voices/{voice_id}", headers=_headers(), timeout=20)
    except requests.RequestException:
        pass


def delete(*, membership, request=None):
    from .models import VoiceProfile
    prof = VoiceProfile.objects.filter(user=membership.user).first()
    if not prof or not prof.own_voice_id:
        return
    if enabled():
        _delete_remote(prof.own_voice_id)
    prof.own_voice_id, prof.own_voice_created_at, prof.consent_text, prof.use_own = "", None, "", False
    prof.save()
    audit.record("omega.own_voice_deleted", request=request, school=membership.school, target=membership.user,
                 summary="Deleted their copied voice")


def speak(voice_id, words):
    from .voice import VoiceError
    try:
        r = requests.post(f"{API}/text-to-speech/{voice_id}?output_format=mp3_44100_128", headers=_headers(),
                          json={"text": words, "model_id": model_id()}, timeout=60)
    except requests.RequestException as exc:
        raise VoiceError("The voice service didn't answer.") from exc
    if r.status_code >= 300 or not r.content:
        raise VoiceError("The voice service couldn't speak in your voice just now.")
    return r.content
