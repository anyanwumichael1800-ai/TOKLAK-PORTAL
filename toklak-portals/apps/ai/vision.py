"""Omega reads photos of documents (a paper register, a fee list, a letter).
Google Cloud Vision does the text recognition when GOOGLE_CLOUD_VISION_API_KEY is
set; otherwise OpenAI's vision model reads it (same OPENAI_API_KEY). The image is
checked, re-encoded (strips location data) and NOT stored; only the extracted
text goes into the chat."""
import base64
import io
import os

import requests
from PIL import Image, ImageOps, UnidentifiedImageError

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
        img = Image.open(upload)
        img = ImageOps.exif_transpose(img).convert("RGB")
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise VisionError("Attach a photo or screenshot (JPG, PNG, WebP or iPhone photo).") from exc
    img.thumbnail((2400, 2400))  # keep handwriting sharp
    out = io.BytesIO()
    img.save(out, format="JPEG", quality=90)  # re-encoding drops EXIF/GPS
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


READ_PROMPT = (
    "You are reading a photo for a Nigerian school. It may be a handwritten or printed form, register, list, "
    "letter or screenshot, or an ordinary photo.\n"
    "If it is a FORM: go question by question. For each, write the question number and short question, then "
    "the answer exactly as filled in. For tick boxes, say which option is ticked (a tick, cross or mark in or "
    "beside the box). Write 'blank' if nothing was filled in.\n"
    "If it is a table or register, keep rows as 'col | col | col'. Otherwise transcribe all the text.\n"
    "Read handwriting carefully, using the question for context (a date of birth is a date, a phone number is "
    "11 digits starting with 0, a class looks like JSS 1-3 or SS 1-3). Keep names exactly as written. If a word "
    "is unclear, give your best reading followed by (?) and do not invent anything that isn't there. Crossed-out "
    "writing: give the final answer only. On student forms, label the 'emergency contact number' as the "
    "parent/guardian phone.\n"
    "If it is an ordinary photo with little or no text, describe what it shows.\n"
    "Output only the reading.")


def _openai(jpeg, hint="", notes=""):
    from . import llm
    data_url = "data:image/jpeg;base64," + base64.b64encode(jpeg).decode()
    text = READ_PROMPT + (f"\n\nA plain OCR scan found this text (it can misread handwriting and misses ticks; "
                          f"use it only as a hint):\n{hint[:6000]}" if hint else "") + \
        (f"\n\nNotes this school taught you about its forms and handwriting:\n{notes[:2000]}" if notes else "")
    msgs = [{"role": "user", "content": [
        {"type": "text", "text": text},
        {"type": "image_url", "image_url": {"url": data_url, "detail": "high"}}]}]
    try:
        out = llm.chat(msgs, model=llm.vision_model_name(), timeout=90)
    except llm.LLMError as exc:
        if llm.vision_model_name() == llm.model_name():
            raise VisionError(str(exc)) from exc
        try:  # the vision model isn't available on this account: use the normal model
            out = llm.chat(msgs, timeout=90)
        except llm.LLMError as exc2:
            raise VisionError(str(exc2)) from exc2
    return (out["message"].get("content") or "").strip()


def read_document(upload, notes=""):
    """Handwriting and tick boxes need an AI that *understands* the page, so OpenAI's vision model reads it,
    with Google Cloud Vision's OCR (if set up and working) passed in as a hint. Without OpenAI, Google alone."""
    import logging
    jpeg = _prepare(upload)
    hint, problem = "", None
    if is_configured("gcv"):
        try:
            hint = _google(jpeg)
        except VisionError as exc:
            problem = exc
            logging.getLogger(__name__).warning("Google Cloud Vision failed: %s", exc)
    if is_configured("openai"):
        text = _openai(jpeg, hint, notes)
        if text:
            return text[:12000], "OpenAI"
    if hint:
        return hint[:12000], "Google Cloud Vision"
    if problem:
        raise problem
    if not available():
        raise VisionError("Document reading isn't set up yet.")
    raise VisionError("No readable text was found in that image.")
