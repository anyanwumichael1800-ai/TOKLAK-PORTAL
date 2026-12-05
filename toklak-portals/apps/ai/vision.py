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

MAX_BYTES = 6 * 1024 * 1024


class VisionError(Exception):
    pass


def available():
    return is_configured("gcv") or is_configured("openai")


def _prepare(upload):
    if upload.size > MAX_BYTES:
        raise VisionError("That image is too big (6 MB max).")
    try:
        img = Image.open(upload)
        img.verify()
        upload.seek(0)
        img = Image.open(upload).convert("RGB")
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise VisionError("Attach a photo or screenshot (JPG or PNG) of the document.") from exc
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
            {"type": "text", "text": "Transcribe all the text in this document image exactly, keeping tables as "
                                     "rows separated by ' | '. Output only the text."},
            {"type": "image_url", "image_url": {"url": data_url}}]}])
    except llm.LLMError as exc:
        raise VisionError(str(exc)) from exc
    return (out["message"].get("content") or "").strip()


def read_document(upload):
    jpeg = _prepare(upload)
    if is_configured("gcv"):
        text, engine = _google(jpeg), "Google Cloud Vision"
    elif is_configured("openai"):
        text, engine = _openai(jpeg), "OpenAI"
    else:
        raise VisionError("Document reading isn't set up yet.")
    if not text:
        raise VisionError("No readable text was found in that image.")
    return text[:12000], engine
