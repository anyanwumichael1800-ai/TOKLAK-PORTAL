"""Omega's voice: it listens (speech-to-text) and talks back (text-to-speech),
in whatever language the person speaks. Uses the same OPENAI_API_KEY.

* Audio is sent to OpenAI to be written down and is NOT stored anywhere.
* Only Omega's own replies, in the person's own conversations, are read aloud.
* Models can be switched without code changes: OPENAI_TRANSCRIBE_MODEL,
  OPENAI_TTS_MODEL and OPENAI_TTS_VOICE.
"""
import os
import re

import requests

from . import cloning, llm

MAX_AUDIO_BYTES = 10 * 1024 * 1024   # ~ several minutes of compressed speech
MAX_SPEAK_CHARS = 1500
AUDIO_TYPES = ("audio/webm", "audio/ogg", "audio/mp4", "audio/mpeg", "audio/wav", "audio/x-wav", "audio/aac",
               "video/webm", "video/mp4")  # some browsers label recordings as video/*
EXT = {"audio/webm": "webm", "video/webm": "webm", "audio/ogg": "ogg", "audio/mp4": "m4a", "video/mp4": "m4a",
       "audio/mpeg": "mp3", "audio/wav": "wav", "audio/x-wav": "wav", "audio/aac": "aac"}


class VoiceError(Exception):
    pass


def transcribe_model():
    return os.environ.get("OPENAI_TRANSCRIBE_MODEL", "").strip() or "gpt-4o-mini-transcribe"


def tts_model():
    return os.environ.get("OPENAI_TTS_MODEL", "").strip() or "gpt-4o-mini-tts"


PRESETS = [  # OpenAI's built-in voices (best quality: marin, cedar)
    ("marin", "Marin: natural and conversational"), ("cedar", "Cedar: warm and natural"),
    ("coral", "Coral: warm and friendly"), ("nova", "Nova: energetic and bright"),
    ("shimmer", "Shimmer: light and cheerful"), ("sage", "Sage: calm and measured"),
    ("alloy", "Alloy: neutral and balanced"), ("ash", "Ash: clear and articulate"),
    ("ballad", "Ballad: smooth and melodic"), ("echo", "Echo: resonant and clear"),
    ("fable", "Fable: expressive storyteller"), ("onyx", "Onyx: deep and authoritative"),
    ("verse", "Verse: poetic and rhythmic"),
]
PRESET_KEYS = {k for k, _ in PRESETS}


def tts_voice():
    v = os.environ.get("OPENAI_TTS_VOICE", "").strip()
    return v if v in PRESET_KEYS else "marin"


def profile_for(user):
    from .models import VoiceProfile
    return VoiceProfile.objects.filter(user=user).first()


def _headers():
    return {"Authorization": f"Bearer {os.environ['OPENAI_API_KEY']}"}


def transcribe(upload):
    """Write down what the person said. Returns the text (any language)."""
    if not llm.enabled():
        raise VoiceError("Omega isn't configured on this platform yet.")
    if upload is None or not upload.size:
        raise VoiceError("I didn't catch any sound. Tap the mic and try again.")
    if upload.size > MAX_AUDIO_BYTES:
        raise VoiceError("That recording is too long. Keep voice messages under two minutes.")
    ctype = (upload.content_type or "").split(";")[0].strip().lower()
    if ctype not in AUDIO_TYPES:
        raise VoiceError("That recording format isn't supported by this browser.")
    try:
        r = requests.post(f"{llm.API}/audio/transcriptions", headers=_headers(), timeout=60,
                          data={"model": transcribe_model(), "response_format": "json"},
                          files={"file": (f"voice.{EXT.get(ctype, 'webm')}", upload.read(), ctype)})
        data = r.json()
    except (requests.RequestException, ValueError) as exc:
        raise VoiceError("I couldn't hear that clearly because the voice service didn't answer. Try again.") from exc
    if r.status_code >= 300:
        msg = (data.get("error") or {}).get("message", "") if isinstance(data, dict) else ""
        raise VoiceError(f"The voice service refused the recording{': ' + msg[:120] if msg else ''}.")
    text = (data.get("text") or "").strip()
    if not text:
        raise VoiceError("I didn't catch that. Please say it again.")
    return text[:4000]


def plain_for_speech(text):
    """Turn a chat reply into something natural to say out loud."""
    t = re.sub(r"```.*?```", " ", text or "", flags=re.S)
    t = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", t)          # [label](link) -> label
    t = re.sub(r"https?://\S+", "", t)
    t = re.sub(r"[*_#>`|]+", "", t)
    t = re.sub(r"^\s*[-•]\s+", "", t, flags=re.M)
    t = t.replace("₦", " naira ").replace("⚠", "").replace("✓", "")
    t = re.sub(r"\s+", " ", t).strip()
    if len(t) > MAX_SPEAK_CHARS:
        cut = t[:MAX_SPEAK_CHARS]
        t = cut[:cut.rfind(". ") + 1] or cut
    return t


def speak(text, user=None, voice=None):
    """Return (MP3 audio, words) of Omega saying `text`: in the person's own copied voice if they made one and
    chose it, otherwise in their chosen preset voice."""
    words = plain_for_speech(text)
    if not words:
        raise VoiceError("Nothing to say.")
    prof = profile_for(user) if user is not None else None
    if voice is None and prof and prof.use_own and prof.own_voice_id and cloning.enabled():
        try:
            return cloning.speak(prof.own_voice_id, words), words
        except VoiceError:
            pass  # fall back to a preset voice rather than going silent
    if not llm.enabled():
        raise VoiceError("Omega isn't configured on this platform yet.")
    chosen = voice or (prof.preset if prof and prof.preset in PRESET_KEYS else tts_voice())
    body = {"model": tts_model(), "voice": chosen, "input": words, "response_format": "mp3"}
    if "gpt-4o" in body["model"] or "tts-2" in body["model"]:
        body["instructions"] = ("Speak warmly, clearly and naturally, like a friendly, helpful school assistant. "
                                "Use the natural accent and pronunciation of the language the text is written in.")
    try:
        r = requests.post(f"{llm.API}/audio/speech", headers=_headers(), json=body, timeout=60)
    except requests.RequestException as exc:
        raise VoiceError("The voice service didn't answer.") from exc
    if r.status_code >= 300 or not r.content:
        raise VoiceError("The voice service couldn't read that reply aloud.")
    return r.content, words


def record(membership, kind, seconds):
    from .models import VoiceUsage
    VoiceUsage.objects.create(school=membership.school, user=membership.user, kind=kind,
                              seconds=max(1, min(int(seconds or 0), 600)))
