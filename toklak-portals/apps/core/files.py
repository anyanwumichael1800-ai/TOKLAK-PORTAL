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

LIMITS = {"image": 10 * 1024 * 1024, "pdf": 10 * 1024 * 1024, "video": 50 * 1024 * 1024}
MAX_IMAGE_EDGE = 2560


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
    if head[4:8] == b"ftyp" and head[8:12] in (b"isom", b"iso2", b"mp41", b"mp42", b"avc1", b"M4V ", b"MSNV"):
        return "video/mp4", "video"
    return None, None


def _clean_image(data, content_type):
    from PIL import Image, ImageOps, UnidentifiedImageError

    try:
        img = Image.open(io.BytesIO(data))
        img.verify()  # detects truncated/corrupt files
        img = Image.open(io.BytesIO(data))
        img = ImageOps.exif_transpose(img)  # keep orientation, then drop all metadata
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise FileRejected("That image couldn't be read. Try another photo.") from exc
    img.thumbnail((MAX_IMAGE_EDGE, MAX_IMAGE_EDGE))
    out = io.BytesIO()
    if content_type == "image/png":
        img.save(out, format="PNG", optimize=True)
    elif content_type == "image/webp":
        img.save(out, format="WEBP", quality=85)
    else:
        if img.mode not in ("RGB", "L"):
            img = img.convert("RGB")
        img.save(out, format="JPEG", quality=85, optimize=True)
    return out.getvalue()


# ---------------------------------------------------------------- backends

class SupabaseStorage(Storage):
    """Minimal Supabase Storage backend (private bucket, service-role key)."""

    def __init__(self):
        self.base = os.environ["SUPABASE_URL"].rstrip("/") + "/storage/v1"
        self.bucket = os.environ.get("SUPABASE_STORAGE_BUCKET", "toklak-private")
        self.key = os.environ["SUPABASE_SERVICE_ROLE_KEY"]

    def _headers(self, extra=None):
        h = {"Authorization": f"Bearer {self.key}", "apikey": self.key}
        h.update(extra or {})
        return h

    def _save(self, name, content):
        content.seek(0)
        resp = requests.post(f"{self.base}/object/{self.bucket}/{name}", data=content.read(), timeout=60,
                             headers=self._headers({"Content-Type": "application/octet-stream", "x-upsert": "false"}))
        if resp.status_code >= 300:
            raise FileRejected("The file couldn't be stored right now. Please try again.")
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
    if kind is None or kind not in allowed_kinds:
        raise FileRejected("Only photos (JPEG, PNG, WebP)" + (", PDFs" if "pdf" in allowed_kinds else "")
                           + (" and MP4 videos" if "video" in allowed_kinds else "") + " can be uploaded.")
    if uploaded.size > LIMITS[kind]:
        raise FileRejected(f"That file is too large (limit {LIMITS[kind] // (1024 * 1024)} MB).")
    data = uploaded.read()
    if kind == "image":
        data = _clean_image(data, content_type)
    key = f"{school.pk}/{purpose}/{uuid.uuid4().hex}"
    storage().save(key, ContentFile(data))
    original = os.path.basename(getattr(uploaded, "name", "") or "file")[:150]
    return StoredFile.objects.create(school=school, owner=owner, purpose=purpose, original_name=original,
                                     content_type=content_type, kind=kind, size=len(data), storage_key=key,
                                     sha256=hashlib.sha256(data).hexdigest())


def open_file(stored):
    return storage().open(stored.storage_key, "rb")
