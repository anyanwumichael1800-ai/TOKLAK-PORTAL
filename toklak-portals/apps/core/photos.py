"""Profile pictures: a person's own photo, a school's logo and each student's
photo. Pictures are checked (real image bytes only), shrunk, stripped of
location data and kept PRIVATE: they're served only through the views below,
which check who is looking."""
import io

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from PIL import Image, ImageOps, UnidentifiedImageError

from . import audit
from .files import FileRejected, _register_heif, storage, store_upload

SIZES = {"avatar": 512, "student_photo": 512, "logo": 512}


def _shrink(upload, purpose):
    if upload is None or not upload.size:
        raise FileRejected("Choose a photo.")
    if upload.size > 15 * 1024 * 1024:
        raise FileRejected("That photo is too large (limit 15 MB).")
    _register_heif()  # iPhone photos are HEIC
    try:
        img = Image.open(upload)
        img.verify()
        upload.seek(0)
        img = ImageOps.exif_transpose(Image.open(upload))
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as exc:
        raise FileRejected("That file isn't a photo we can read. Use a JPG, PNG, WebP or iPhone (HEIC) photo.") from exc
    img.thumbnail((SIZES[purpose], SIZES[purpose]))
    out = io.BytesIO()
    if purpose == "logo" and img.mode in ("RGBA", "LA", "P"):
        img.convert("RGBA").save(out, format="PNG", optimize=True)  # logos keep transparency
        name, ctype = "logo.png", "image/png"
    else:
        img.convert("RGB").save(out, format="JPEG", quality=85)
        name, ctype = "photo.jpg", "image/jpeg"
    return SimpleUploadedFile(name, out.getvalue(), content_type=ctype)


def _discard(stored):
    if stored is None:
        return
    try:
        storage().delete(stored.storage_key)
    except Exception:  # noqa: BLE001 - a missing old file must never block a new photo
        pass
    stored.delete()


FIELD = {"avatar": "photo", "student_photo": "photo", "logo": "logo"}


@transaction.atomic
def set_photo(obj, upload, *, purpose, school, by, request=None):
    """Attach a new picture to a User, Student or School (replacing the old one)."""
    stored = store_upload(_shrink(upload, purpose), school=school, owner=by, purpose=purpose, allowed_kinds=("image",))
    field = FIELD[purpose]
    old = getattr(obj, field)
    setattr(obj, field, stored)
    obj.save(update_fields=[field])
    transaction.on_commit(lambda: _discard(old))
    audit.record(f"photo.{purpose}_set", request=request, school=school, target=obj,
                 summary=f"Picture updated for {obj}")
    return stored


@transaction.atomic
def remove_photo(obj, *, purpose, school, request=None):
    field = FIELD[purpose]
    old = getattr(obj, field)
    if old is None:
        return
    setattr(obj, field, None)
    obj.save(update_fields=[field])
    transaction.on_commit(lambda: _discard(old))
    audit.record(f"photo.{purpose}_removed", request=request, school=school, target=obj,
                 summary=f"Picture removed for {obj}")


# ---------------------------------------------------------------- who may see

def may_see_user_photo(viewer, person):
    if not viewer.is_authenticated:
        return False
    if viewer.pk == person.pk or viewer.is_platform_admin:
        return True
    from apps.accounts.models import Membership
    mine = Membership.objects.filter(user=viewer, status=Membership.ACTIVE).values("school_id")
    return Membership.objects.filter(user=person, status=Membership.ACTIVE, school_id__in=mine).exists()


def may_see_student_photo(request, student):
    m = getattr(request, "membership", None)
    if m is None or student.school_id != request.school.pk:
        return False
    if student.user_id and student.user_id == request.user.pk:
        return True
    from apps.familylink.access import visible_links
    if visible_links(request.user, request.school).filter(student=student).exists():
        return True
    if m.has_perm("clocking.gate"):  # gate officers check a student's face when scanning ID cards
        return True
    if m.has_perm("students.view"):
        from apps.academics.access import visible_students
        return visible_students(m).filter(pk=student.pk).exists()
    return False
