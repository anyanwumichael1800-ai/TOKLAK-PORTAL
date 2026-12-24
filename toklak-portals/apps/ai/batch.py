"""Batch admission forms: many photos (or one PDF of scanned forms) → one review table → register them all.

1. start(): every photo / PDF page becomes one stored form (private, purpose "batch_form").
2. read_one(): the browser asks for the forms one at a time, so no single request runs long; each form is read by
   the vision model into fields (one AI credit per form) and checked (duplicates, phone numbers, families).
3. register(): the rows the person ticked (after editing) are registered with their parents, put in the class,
   and the form is kept on the student's Documents.
"""
import base64
import io
import json
import re

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.utils import timezone

MAX_FORMS = 30
READ_TIMEOUT = 50  # below the server's request limit, so a slow read fails cleanly instead of being cut off
FIELDS = ["first_name", "middle_name", "last_name", "gender", "date_of_birth", "address", "state_of_origin",
          "previous_school", "guardian_name", "guardian_relationship", "guardian_phone", "guardian_phone_2",
          "guardian_email"]


class BatchError(Exception):
    pass


def _pdf_pages(upload):
    """Each page's biggest picture as JPEG (scanned forms); pages without pictures are skipped."""
    from PIL import Image
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError
    try:
        reader = PdfReader(upload)
    except (PdfReadError, ValueError) as exc:
        raise BatchError("That PDF couldn't be opened.") from exc
    out = []
    for i, page in enumerate(reader.pages[:MAX_FORMS], 1):
        best = None
        try:
            for img in page.images:
                data = img.data
                if best is None or len(data) > len(best):
                    best = data
        except Exception:  # noqa: BLE001 - odd image encodings: skip that page
            best = None
        if not best:
            continue
        try:
            im = Image.open(io.BytesIO(best)).convert("RGB")
        except Exception:  # noqa: BLE001
            continue
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=90)
        out.append((f"page {i}", buf.getvalue()))
    if not out:
        raise BatchError("No scanned pages were found in that PDF. Upload photos of the forms instead.")
    return out


def _shrink_form(up):
    """Phone photos are 3-12 MB; a form reads just as well at 2000 px. Smaller files upload to storage quickly,
    use far less memory and read faster. Returns JPEG bytes, or None if it isn't a picture we can open."""
    from PIL import Image, ImageOps

    from apps.core.files import _register_heif
    _register_heif()
    try:
        up.seek(0)
        im = Image.open(up)
        im.draft("RGB", (2400, 2400))  # JPEGs decode at reduced size: much less memory
        im = ImageOps.exif_transpose(im).convert("RGB")
        im.thumbnail((2000, 2000))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=85)
        return buf.getvalue()
    except Exception:  # noqa: BLE001 - store_upload will explain what's wrong with the file
        up.seek(0)
        return None


def start(*, membership, uploads, class_id=None, admission_year=None):
    from apps.core.files import store_upload

    from .models import BatchJob
    if not membership.has_perm("students.manage"):
        raise BatchError("Only staff who register students can do this.")
    pieces = []
    for up in uploads:
        name = (getattr(up, "name", "") or "form")[:80]
        if name.lower().endswith(".pdf") or getattr(up, "content_type", "") == "application/pdf":
            pieces += [(f"{name} {label}", data) for label, data in _pdf_pages(up)]
        else:
            pieces.append((name, None, up))
        if len(pieces) > MAX_FORMS:
            raise BatchError(f"Up to {MAX_FORMS} forms at a time, please.")
    if not pieces:
        raise BatchError("Choose the photos of the forms (or a PDF of them).")
    files = []
    for piece in pieces:
        name, data = piece[0], piece[1]
        if len(piece) > 2:
            small = _shrink_form(piece[2])
            up = SimpleUploadedFile(f"{name}.jpg", small, content_type="image/jpeg") if small else piece[2]
        else:
            up = SimpleUploadedFile(f"{name}.jpg", data, content_type="image/jpeg")
        stored = store_upload(up, school=membership.school, owner=membership.user, purpose="batch_form",
                              allowed_kinds=("image",))
        files.append({"file_id": str(stored.pk), "name": name})
    return BatchJob.objects.create(school=membership.school, user=membership.user, class_id=class_id or None,
                                   admission_year=admission_year or None, files=files,
                                   rows=[None] * len(files))


EXTRACT_PROMPT = (
    "This is a photo of ONE student admission / registration form from a Nigerian school. Read it carefully "
    "(handwriting, ticked boxes) and return JSON with exactly these keys: first_name, middle_name, last_name "
    "(surname), gender ('male' or 'female' from the ticked box), date_of_birth (YYYY-MM-DD; use the question for "
    "context, e.g. 'AEC 10 2015' on a date line is 2015-12-10), address, state_of_origin, previous_school, "
    "guardian_name (parent's or guardian's name), guardian_relationship (mother/father/guardian/grandparent/"
    "sibling/other, or ''), guardian_phone (the EMERGENCY CONTACT / parent phone, first number, digits only), "
    "guardian_phone_2 (a second number if any), guardian_email, class_written (the class written on the form, "
    "e.g. 'JSS 2'), uncertain (list of the keys you are not sure about). Use '' for anything not on the form. "
    "When a full name is written in one line, Nigerian forms usually put the SURNAME first (often in capitals). "
    "Do not invent anything. Ignore health/medical answers.")


def read_one(*, membership, job, n):
    from apps.billing import services as billing
    from apps.core.files import open_file
    from apps.core.models import StoredFile

    from . import control, llm
    from .models import AIUsage
    from .vision import _prepare
    if job.school_id != membership.school_id or not membership.has_perm("students.manage"):
        raise BatchError("Not allowed.")
    if not 0 <= n < len(job.files):
        raise BatchError("No such form.")
    if job.rows[n]:
        return job.rows[n]
    if not llm.enabled():
        raise BatchError("Omega isn't set up on this platform, so forms can't be read.")
    try:
        charge = billing.charge_ai_credit(membership.user, membership.school)
    except billing.BillingError as exc:
        raise BatchError(str(exc)) from exc
    stored = StoredFile.objects.get(pk=job.files[n]["file_id"], school=membership.school)
    with open_file(stored) as fh:
        data = fh.read()
    jpeg = _prepare(SimpleUploadedFile("form.jpg", data, content_type=stored.content_type))
    hints = control.reading_hints(membership.school)
    msgs = [{"role": "user", "content": [
        {"type": "text", "text": EXTRACT_PROMPT + (f"\nNotes from this school:\n{hints}" if hints else "")},
        {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(jpeg).decode(),
                                            "detail": "high"}}]}]
    try:
        try:
            resp = llm.chat(msgs, model=llm.vision_model_name(), timeout=READ_TIMEOUT, json_mode=True)
        except llm.LLMError:
            resp = llm.chat(msgs, timeout=READ_TIMEOUT, json_mode=True)
    except llm.LLMError as exc:
        raise BatchError(f"{exc} No credit was used. Reload the page to try this form again.") from exc
    usage = resp.get("usage") or {}
    AIUsage.objects.create(school=membership.school, user=membership.user, model=str(resp.get("model", ""))[:60],
                           charged_to=charge, prompt_tokens=int(usage.get("prompt_tokens") or 0),
                           completion_tokens=int(usage.get("completion_tokens") or 0))
    try:
        got = json.loads(resp["message"].get("content") or "{}")
    except ValueError:
        got = {}
    row = clean_row(got)
    row["uncertain"] = [k for k in (got.get("uncertain") or []) if k in FIELDS][:10]
    row["class_written"] = str(got.get("class_written") or "")[:40]
    if row["class_written"] and not job.class_id:
        from apps.academics.models import SchoolClass

        from .actions import match_class, standard_class
        found = match_class(SchoolClass.objects.filter(school=membership.school, is_active=True), row["class_written"])
        row["class_id"] = str(found[0].pk) if len(found) == 1 else ""
        std = standard_class(row["class_written"]) if not found else None
        if std and membership.has_perm("academics.manage"):
            row["class_id"] = "new:" + std[0]  # created when the forms are registered
    row["include"] = True
    row["warnings"] = check_row(membership.school, row)
    with transaction.atomic():
        from .models import BatchJob
        j = BatchJob.objects.select_for_update().get(pk=job.pk)
        rows = list(j.rows)
        rows[n] = row
        j.rows = rows
        if all(rows):
            j.status = BatchJob.REVIEW
        j.save(update_fields=["rows", "status", "updated_at"])
    return row


def clean_row(d):
    row = {k: re.sub(r"\s+", " ", str(d.get(k) or "")).strip()[:150] for k in FIELDS}
    row["gender"] = row["gender"].lower() if row["gender"].lower() in ("male", "female") else ""
    for k in ("first_name", "middle_name", "last_name"):
        row[k] = row[k].title()[:80]
    try:
        import datetime
        if row["date_of_birth"]:
            row["date_of_birth"] = datetime.date.fromisoformat(row["date_of_birth"]).isoformat()
    except ValueError:
        row["date_of_birth"] = ""
    for k in ("guardian_phone", "guardian_phone_2"):
        row[k] = re.sub(r"[^\d+]", "", row[k])[:16]
    return row


def check_row(school, row):
    import datetime

    from . import control
    dob = None
    try:
        dob = datetime.date.fromisoformat(row.get("date_of_birth") or "")
    except ValueError:
        pass
    w = control.student_warnings(school, row.get("first_name"), row.get("last_name"), dob,
                                 [row.get("guardian_phone"), row.get("guardian_phone_2")])
    missing = [label for key, label in (("first_name", "first name"), ("last_name", "surname"), ("gender", "gender"))
               if not row.get(key)]
    if missing:
        w.insert(0, "Missing: " + ", ".join(missing) + ".")
    return w


def rows_from_post(job, post):
    rows = []
    for i, old in enumerate(job.rows):
        if not old:
            rows.append(None)
            continue
        new = clean_row({k: post.get(f"r{i}_{k}", old.get(k, "")) for k in FIELDS})
        new["include"] = post.get(f"r{i}_include") == "1"
        new["class_id"] = post.get(f"r{i}_class") or ""
        new["uncertain"] = old.get("uncertain", [])
        new["class_written"] = old.get("class_written", "")
        rows.append(new)
    return rows


def register(*, membership, job, rows, request=None):
    from apps.academics import services as ac
    from apps.academics.access import current_year
    from apps.academics.models import SchoolClass
    from apps.core import audit
    from apps.core.models import StoredFile
    from apps.records.models import StudentDocument
    from apps.students import services as stu

    from .models import BatchJob
    if job.school_id != membership.school_id or not membership.has_perm("students.manage"):
        raise BatchError("Not allowed.")
    if job.status == BatchJob.DONE:
        raise BatchError("These forms were already registered.")
    year = current_year(membership.school)
    if year is None and any(r and r.get("include") and (r.get("class_id") or job.class_id) for r in rows):
        raise BatchError("No school year is set, so students can't be put in classes. Set the school year and "
                         "current term first (Omega → Set up my school, or Academics), then register them.")
    done, skipped, errors = [], 0, []
    for i, row in enumerate(rows):
        if not row or not row.get("include"):
            skipped += 1
            continue
        if not (row["first_name"] and row["last_name"] and row["gender"]):
            errors.append(f"Form {i + 1}: first name, surname and gender are needed.")
            continue
        try:
            with transaction.atomic():
                data = {k: row[k] for k in ("first_name", "middle_name", "last_name", "gender", "address",
                                            "state_of_origin", "previous_school") if row.get(k)}
                if row.get("date_of_birth"):
                    import datetime
                    data["date_of_birth"] = datetime.date.fromisoformat(row["date_of_birth"])
                if job.admission_year:
                    data["admission_year"] = job.admission_year
                s = stu.register_student(school=membership.school, data=data, request=request)
                if row.get("guardian_name") or row.get("guardian_phone") or row.get("guardian_email"):
                    stu.add_first_guardian(student=s, name=row.get("guardian_name", ""),
                                           phone=row.get("guardian_phone", ""),
                                           phone_2=row.get("guardian_phone_2", ""),
                                           email=row.get("guardian_email", ""),
                                           relationship=row.get("guardian_relationship") or "guardian",
                                           request=request)
                class_id = row.get("class_id") or job.class_id
                if class_id and year:
                    if str(class_id).startswith("new:"):
                        from .actions import create_standard_class, standard_class
                        std = standard_class(str(class_id)[4:])
                        if not std or not membership.has_perm("academics.manage"):
                            raise BatchError(f"class {str(class_id)[4:]} doesn't exist yet")
                        cls = create_standard_class(membership, std, request=request)
                    else:
                        cls = SchoolClass.objects.get(pk=class_id, school=membership.school)
                    ac.enroll(student=s, school_class=cls, year=year, request=request)
                stored = StoredFile.objects.filter(pk=job.files[i]["file_id"], school=membership.school).first()
                if stored:
                    stored.purpose = "student_doc"
                    stored.save(update_fields=["purpose"])
                    StudentDocument.objects.create(school=membership.school, student=s, kind="other",
                                                   title="Admission form", file=stored, uploaded_by=membership.user)
                done.append({"id": s.pk, "name": s.full_name, "admission_number": s.admission_number})
        except Exception as exc:  # noqa: BLE001 - report per form, keep going
            errors.append(f"Form {i + 1} ({row.get('first_name', '')} {row.get('last_name', '')}): {exc}")
    job.rows = rows
    job.status = BatchJob.DONE if done else job.status
    job.results = {"registered": done, "skipped": skipped, "errors": errors, "at": timezone.now().isoformat()}
    job.save(update_fields=["rows", "status", "results", "updated_at"])
    if done:
        audit.record("ai.batch_registered", request=request, school=membership.school, target=job,
                     summary=f"Registered {len(done)} students from admission forms read by Omega")
    return job.results
