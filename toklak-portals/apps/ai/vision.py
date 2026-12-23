"""Omega reads photos of documents (a paper register, a fee list, a letter).
Google Cloud Vision does the text recognition when GOOGLE_CLOUD_VISION_API_KEY is
set; otherwise OpenAI's vision model reads it (same OPENAI_API_KEY). The image is
checked, re-encoded (strips location data) and NOT stored; only the extracted
text goes into the chat."""
import base64
import io
import os

import requests
from PIL import Image, UnidentifiedImageError

from apps.core.integrations import is_configured

MAX_BYTES = 20 * 1024 * 1024  # phone photos are often 8-12 MB; we shrink them before sending


class VisionError(Exception):
    pass


def available():
    return is_configured("gcv") or is_configured("openai")


def _prepare(upload):
    if upload.size > MAX_BYTES:
        raise VisionError("That image is too big (20 MB max).")
    from apps.core.files import _register_heif
    _register_heif()  # iPhone photos
    try:
        img = Image.open(upload)
        img.verify()
        upload.seek(0)
        img = Image.open(upload).convert("RGB")
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise VisionError("Attach a photo or screenshot (JPG, PNG, WebP or iPhone photo).") from exc
    img.thumbnail((2000, 2000))
    out = io.BytesIO()
    img.save(out, format="JPEG", quality=85)  # re-encoding drops EXIF/GPS
    return out.getvalue()


def _google(jpeg):
    key = os.environ["GOOGLE_CLOUD_VISION_API_KEY"]
    try:
        r = requests.post(f"https://vision.googleapis.com/v1/images:annotate?key={key}", timeout=30, json={
            "requests": [{"image": {"content": base64.b64encode(jpeg).decode()},
                          "features": [{"type": "DOCUMENT_TEXT_DETECTION"}]}]})
        data = r.json()
    except (requests.RequestException, ValueError) as exc:
        raise VisionError("Couldn't reach Google Cloud Vision.") from exc
    resp = (data.get("responses") or [{}])[0]
    if r.status_code >= 300 or "error" in resp or "error" in data:
        msg = (resp.get("error") or data.get("error") or {}).get("message", "")
        raise VisionError(f"Google Cloud Vision refused the image{': ' + msg[:120] if msg else ''}.")
    return (resp.get("fullTextAnnotation") or {}).get("text", "").strip()


def _openai(jpeg):
    from . import llm
    data_url = "data:image/jpeg;base64," + base64.b64encode(jpeg).decode()
    try:
        out = llm.chat([{"role": "user", "content": [
            {"type": "text", "text": "If this image is a document, register, list, letter or screenshot, transcribe "
                                     "all its text exactly, keeping tables as rows separated by ' | '. If it is a "
                                     "photo with little or no text, describe clearly what it shows (people, place, "
                                     "objects, anything written). Output only the transcription or description."},
            {"type": "image_url", "image_url": {"url": data_url}}]}])
    except llm.LLMError as exc:
        raise VisionError(str(exc)) from exc
    return (out["message"].get("content") or "").strip()


def read_document(upload):
    """Google Cloud Vision first (if set up), then OpenAI. If Google refuses (API switched off, billing,
    key restrictions) or finds no text (e.g. a photo of a person), OpenAI reads/describes it instead."""
    import logging
    jpeg = _prepare(upload)
    problem = None
    if is_configured("gcv"):
        try:
            text = _google(jpeg)
            if text:
                return text[:12000], "Google Cloud Vision"
        except VisionError as exc:
            problem = exc
            logging.getLogger(__name__).warning("Google Cloud Vision failed, trying OpenAI: %s", exc)
    if is_configured("openai"):
        text = _openai(jpeg)
        if text:
            return text[:12000], "OpenAI"
    if problem:
        raise problem
    if not available():
        raise VisionError("Document reading isn't set up yet.")
    raise VisionError("No readable text was found in that image.")
