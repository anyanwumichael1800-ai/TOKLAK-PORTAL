"""Secure file storage shared by every module (messages, activities, later
documents).

* Files are never public. They're served only through `core.views.file_view`,
  which checks the viewer may see the thing the file is attached to.
* Storage keys are random; original names are kept only as metadata.
* The real type is detected from the file's bytes, not its name or the
  browser's claim. Only images, PDFs and MP4 video are accepted.
* Images are re-encoded: metadata (including GPS location) is stripped and very
  large photos are scaled down.
* Backend: local disk (development) or Supabase Storage (production), chosen by
  FILE_STORAGE. The Supabase backend talks to the Storage REST API with the
  service-role key, server-side only.
"""
import hashlib
import io
import os
import uuid

import requests
from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.storage import FileSystemStorage, Storage

LIMITS = {"image": 20 * 1024 * 1024, "pdf": 10 * 1024 * 1024, "video": 50 * 1024 * 1024,
          "audio": 10 * 1024 * 1024, "doc": 20 * 1024 * 1024}
OFFICE = {".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
          ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
          ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
          ".doc": "application/msword", ".xls": "application/vnd.ms-excel", ".ppt": "application/vnd.ms-powerpoint"}
MAX_IMAGE_EDGE = 2560

# Photo formats phones and computers produce that browsers can't all show. They are
# accepted and converted to JPEG (or PNG when they have transparency).
_CONVERT = "image/x-convert"
_HEIF_BRANDS = (b"heic", b"heix", b"heim", b"heis", b"hevc", b"hevx", b"mif1", b"msf1", b"avif", b"avis")
_VIDEO_BRANDS = (b"isom", b"iso2", b"iso4", b"iso5", b"iso6", b"mp41", b"mp42", b"avc1", b"M4V ", b"MSNV",
                 b"3gp4", b"3gp5", b"3gp6", b"3g2a", b"dash", b"mp71")


class FileRejected(Exception):
    """Safe to show to the user."""


def sniff(head: bytes):
    """Return (content_type, kind) from magic bytes, or (None, None)."""
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg", "image"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png", "image"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp", "image"
    if head.startswith(b"%PDF-"):
        return "application/pdf", "pdf"
    if head[4:8] == b"ftyp" and head[8:12] in _HEIF_BRANDS:
        return _CONVERT, "image"  # iPhone HEIC/HEIF and AVIF photos
    if head[4:8] == b"ftyp" and head[8:12] in _VIDEO_BRANDS:
        return "video/mp4", "video"
    if head[4:8] == b"ftyp" and head[8:12] == b"qt  ":
        return "video/quicktime", "video"  # iPhone .mov
    if head.startswith(b"\x1aE\xdf\xa3"):
        return "audio/webm", "audio"  # voice notes recorded in Chrome / Android
    if head.startswith(b"OggS"):
        return "audio/ogg", "audio"
    if head[4:8] == b"ftyp" and head[8:12] in (b"M4A ", b"M4B "):
        return "audio/mp4", "audio"
    if head.startswith(b"ID3") or head[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"):
        return "audio/mpeg", "audio"
    if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        return "audio/wav", "audio"
    if head[:6] in (b"GIF87a", b"GIF89a") or head[:2] == b"BM" or head[:4] in (b"II*\x00", b"MM\x00*"):
        return _CONVERT, "image"  # GIF, BMP, TIFF
    return None, None


def _register_heif():
    try:
        import pillow_heif
        pillow_heif.register_heif_opener()
    except Exception:  # pragma: no cover - optional; AVIF still works through Pillow itself
        pass


def _clean_image(data, content_type):
    from PIL import Image, ImageOps, UnidentifiedImageError

    _register_heif()
    try:
        img = Image.open(io.BytesIO(data))
        img.verify()  # detects truncated/corrupt files
        img = Image.open(io.BytesIO(data))
        img = ImageOps.exif_transpose(img)  # keep orientation, then drop all metadata
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise FileRejected("That image couldn't be read. Try another photo.") from exc
    img.thumbnail((MAX_IMAGE_EDGE, MAX_IMAGE_EDGE))
    out = io.BytesIO()
    if content_type == _CONVERT:
        has_alpha = img.mode in ("RGBA", "LA", "PA") or (img.mode == "P" and "transparency" in img.info)
        if has_alpha:
            img.convert("RGBA").save(out, format="PNG", optimize=True)
            return out.getvalue(), "image/png"
        img.convert("RGB").save(out, format="JPEG", quality=85, optimize=True)
        return out.getvalue(), "image/jpeg"
    if content_type == "image/png":
        img.save(out, format="PNG", optimize=True)
    elif content_type == "image/webp":
        img.save(out, format="WEBP", quality=85)
    else:
        if img.mode not in ("RGB", "L"):
            img = img.convert("RGB")
        img.save(out, format="JPEG", quality=85, optimize=True)
    return out.getvalue(), content_type


# ---------------------------------------------------------------- backends

def supabase_headers(key, extra=None):
    """New Supabase keys (sb_secret_…) go on the apikey header ONLY: putting them in Authorization: Bearer makes
    Supabase reject the request ("Invalid JWT"). Legacy service_role JWTs still go on both."""
    key = (key or "").strip()
    h = {"apikey": key}
    if not key.startswith("sb_"):
        h["Authorization"] = f"Bearer {key}"
    h.update(extra or {})
    return h


def supabase_reason(resp):
    try:
        data = resp.json()
        msg = data.get("message") or data.get("error") or ""
    except ValueError:
        msg = resp.text
    return f"{resp.status_code} {str(msg)[:120]}".strip()


class SupabaseStorage(Storage):
    """Minimal Supabase Storage backend (private bucket, service-role key)."""

    def __init__(self):
        self.base = os.environ["SUPABASE_URL"].rstrip("/") + "/storage/v1"
        self.bucket = os.environ.get("SUPABASE_STORAGE_BUCKET", "toklak-private")
        self.key = os.environ["SUPABASE_SERVICE_ROLE_KEY"].strip()

    def _headers(self, extra=None):
        return supabase_headers(self.key, extra)

    def _save(self, name, content):
        content.seek(0)
        ctype = getattr(content, "content_type", None) or "application/octet-stream"
        resp = requests.post(f"{self.base}/object/{self.bucket}/{name}", data=content.read(), timeout=120,
                             headers=self._headers({"Content-Type": ctype, "x-upsert": "false"}))
        if resp.status_code >= 300:
            import logging
            reason = supabase_reason(resp)
            text = reason.lower()
            logging.getLogger(__name__).error("Supabase upload failed: %s", resp.text[:300])
            if "bucket" in text and ("not found" in text or "exist" in text):
                raise FileRejected(f"The file couldn't be saved: the storage bucket “{self.bucket}” doesn't exist "
                                   "in Supabase. Create it (private) in Supabase → Storage.")
            if resp.status_code in (401, 403) or "jwt" in text or "unauthorized" in text or "signature" in text \
                    or "row-level security" in text:
                raise FileRejected("The file couldn't be saved: Supabase refused the storage key. On Render, set "
                                   "SUPABASE_SERVICE_ROLE_KEY to the secret key (sb_secret_… or service_role), not "
                                   f"the publishable/anon key. (Supabase said: {reason})")
            if resp.status_code == 413 or "size" in text or "too large" in text:
                raise FileRejected("The file couldn't be saved: it's bigger than the Supabase bucket allows. In "
                                   f"Supabase → Storage → {self.bucket} → Edit bucket, raise the file size limit. "
                                   f"(Supabase said: {reason})")
            if resp.status_code == 415 or "mime" in text:
                raise FileRejected("The file couldn't be saved: the Supabase bucket only allows some file types. In "
                                   f"Supabase → Storage → {self.bucket} → Edit bucket, clear “Allowed MIME types”. "
                                   f"(Supabase said: {reason})")
            raise FileRejected(f"The file couldn't be stored right now. (Supabase said: {reason})")
        return name

    def _open(self, name, mode="rb"):
        resp = requests.get(f"{self.base}/object/{self.bucket}/{name}", headers=self._headers(), timeout=60)
        if resp.status_code >= 300:
            raise FileNotFoundError(name)
        return ContentFile(resp.content, name=name)

    def exists(self, name):
        return False  # keys are random UUIDs

    def delete(self, name):
        requests.delete(f"{self.base}/object/{self.bucket}", json={"prefixes": [name]}, headers=self._headers(),
                        timeout=30)

    def size(self, name):
        return len(self._open(name).read())

    def url(self, name):
        raise NotImplementedError("Private files are served through the application only.")


def storage():
    if getattr(settings, "FILE_STORAGE", "local") == "supabase":
        return SupabaseStorage()
    return FileSystemStorage(location=settings.MEDIA_ROOT)


# ---------------------------------------------------------------- API

def store_upload(uploaded, *, school, owner, purpose, allowed_kinds=("image", "pdf", "video")):
    """Validate, clean and store an UploadedFile. Returns a StoredFile."""
    from .models import StoredFile

    if uploaded is None or not uploaded.size:
        raise FileRejected("Choose a file.")
    head = uploaded.read(32)
    uploaded.seek(0)
    content_type, kind = sniff(head)
    if kind is None and "doc" in allowed_kinds:
        ext = os.path.splitext((getattr(uploaded, "name", "") or "").lower())[1]
        zipped = head.startswith(b"PK\x03\x04") and ext in (".docx", ".xlsx", ".pptx")
        legacy = head.startswith(b"\xd0\xcf\x11\xe0") and ext in (".doc", ".xls", ".ppt")
        if zipped or legacy:
            content_type, kind = OFFICE[ext], "doc"
    if kind is None or kind not in allowed_kinds:
        name = os.path.basename(getattr(uploaded, "name", "") or "")
        raise FileRejected((f"“{name}” can't be uploaded. " if name else "")
                           + "Only photos (JPG, PNG, WebP, HEIC, GIF)" + (", PDFs" if "pdf" in allowed_kinds else "")
                           + (" and videos (MP4, MOV)" if "video" in allowed_kinds else "")
                           + (" and audio recordings" if "audio" in allowed_kinds else "")
                           + (" and Word, Excel or PowerPoint files" if "doc" in allowed_kinds else "") + " are accepted.")
    if uploaded.size > LIMITS[kind]:
        raise FileRejected(f"That file is too large (limit {LIMITS[kind] // (1024 * 1024)} MB).")
    data = uploaded.read()
    if kind == "image":
        data, content_type = _clean_image(data, content_type)
    key = f"{school.pk}/{purpose}/{uuid.uuid4().hex}"
    try:
        storage().save(key, ContentFile(data))
    except FileRejected:
        raise
    except Exception as exc:  # misconfigured storage (missing Supabase keys/bucket), network errors
        import logging
        logging.getLogger(__name__).exception("File storage failed for %s", key)
        raise FileRejected("The file couldn't be saved because file storage isn't working. "
                           "Check Help & Documentation → System status, or try again.") from exc
    original = os.path.basename(getattr(uploaded, "name", "") or "file")[:150]
    return StoredFile.objects.create(school=school, owner=owner, purpose=purpose, original_name=original,
                                     content_type=content_type, kind=kind, size=len(data), storage_key=key,
                                     sha256=hashlib.sha256(data).hexdigest())


def open_file(stored):
    return storage().open(stored.storage_key, "rb")
