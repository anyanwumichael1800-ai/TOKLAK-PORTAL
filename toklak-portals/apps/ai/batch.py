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

MAX_FORMS = 200
CHUNK = 10          # photos per upload request
REGISTER_CHUNK = 15  # forms registered per request (keeps each one well inside the server time limit)
HEALTH_FIELDS = ("blood_group", "genotype", "allergies", "conditions")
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


IMAGE_EXT = (".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif")


def _zip_pieces(upload, room):
    """Photos inside a zip file (sent without the page's phone-side unzipping, e.g. from a computer)."""
    import zipfile
    try:
        zf = zipfile.ZipFile(upload)
        infos = zf.infolist()
    except (zipfile.BadZipFile, ValueError, OSError) as exc:
        raise BatchError("That zip couldn't be opened. If your phone split it into parts, make one normal zip, or "
                         "just choose the photos themselves.") from exc
    out = []
    for info in sorted(infos, key=lambda i: i.filename):
        name = info.filename.rsplit("/", 1)[-1]
        if info.is_dir() or name.startswith(".") or "__MACOSX" in info.filename \
                or not name.lower().endswith(IMAGE_EXT):
            continue
        if info.file_size > 40 * 1024 * 1024:
            continue  # not a phone photo; also guards against zip bombs
        if len(out) >= room:
            raise BatchError(f"Up to {MAX_FORMS} forms in one batch, please.")
        try:
            data = zf.read(info)
        except (zipfile.BadZipFile, NotImplementedError, OSError) as exc:
            raise BatchError("Part of that zip couldn't be read. If your phone split it into parts, make one "
                             "normal zip, or just choose the photos themselves.") from exc
        out.append((name[:80], None, SimpleUploadedFile(name[:80], data)))
    return out


def _store_pieces(membership, uploads, room):
    from apps.core.files import store_upload
    pieces = []
    for up in uploads:
        name = (getattr(up, "name", "") or "form")[:80]
        low = name.lower()
        if low.endswith(".pdf") or getattr(up, "content_type", "") == "application/pdf":
            pieces += [(f"{name} {label}", data) for label, data in _pdf_pages(up)]
        elif low.endswith(".zip") or getattr(up, "content_type", "") in ("application/zip",
                                                                          "application/x-zip-compressed"):
            pieces += _zip_pieces(up, room - len(pieces))
        else:
            pieces.append((name, None, up))
        if len(pieces) > room:
            raise BatchError(f"Up to {MAX_FORMS} forms in one batch, please.")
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
    return files


def start(*, membership, uploads, class_id=None, admission_year=None, more_coming=False):
    """A new batch. more_coming=True: the phone sends the photos in groups of CHUNK with add_files."""
    from .models import BatchJob
    if not membership.has_perm("students.manage"):
        raise BatchError("Only staff who register students can do this.")
    files = _store_pieces(membership, uploads, MAX_FORMS)
    if not files and not more_coming:
        raise BatchError("Choose the photos of the forms (or a PDF or zip of them).")
    return BatchJob.objects.create(school=membership.school, user=membership.user, class_id=class_id or None,
                                   admission_year=admission_year or None, files=files,
                                   rows=[None] * len(files))


def add_files(*, membership, job, uploads):
    """The next group of photos for a batch being uploaded in parts."""
    from .models import BatchJob
    if job.school_id != membership.school_id or not membership.has_perm("students.manage"):
        raise BatchError("Not allowed.")
    if job.status == BatchJob.DONE:
        raise BatchError("This batch was already registered. Start a new batch.")
    files = _store_pieces(membership, uploads, MAX_FORMS - len(job.files))
    with transaction.atomic():
        j = BatchJob.objects.select_for_update().get(pk=job.pk)
        j.files = list(j.files) + files
        j.rows = list(j.rows) + [None] * len(files)
        if files:
            j.status = BatchJob.READING
        j.save(update_fields=["files", "rows", "status", "updated_at"])
    return j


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
    "Do not invent anything. Also: blood_group (e.g. 'A+'), genotype (e.g. 'AS'), allergies, conditions (medical "
    "conditions; '' if 'No'), from ticked boxes if the form has them. notes: a list of short plain sentences about "
    "anything you interpreted, e.g. \"Date written 'AEC 10 2015' read as 10 December 2015\" or \"Phone number "
    "partly crossed out; used 08154832278\". is_form: false if the picture is NOT a student admission/"
    "registration form (e.g. a blank page, the back of a form, a receipt, a selfie), otherwise true.")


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
    row["notes"] = [str(n)[:200] for n in (got.get("notes") or []) if str(n).strip()][:5]
    row["health"] = {k: str(got.get(k) or "").strip()[:200] for k in HEALTH_FIELDS}
    row["health"]["blood_group"] = row["health"]["blood_group"].upper().replace(" ", "")[:5]
    row["health"]["genotype"] = row["health"]["genotype"].upper().replace(" ", "")[:5]
    if row["health"]["conditions"].lower() in ("no", "none", "nil", "n/a"):
        row["health"]["conditions"] = ""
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
    if got.get("is_form") is False:
        row["include"] = False
        row["warnings"].insert(0, "This doesn't look like an admission form, so it is left out. Tick it if it is.")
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
    cname = class_name_for(school, row.get("class_id"))
    a = age_note(row.get("date_of_birth"), cname) if cname else ""
    if a:
        w.append(a)
    dup = existing_student(school, row)
    row["dup_id"] = dup.pk if dup else ""
    if dup and row.get("action") not in ("update", "register", "skip"):
        row["action"] = "update"  # suggest updating the student who is already there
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
        new["action"] = post.get(f"r{i}_action") or old.get("action") or "register"
        for k in ("uncertain", "class_written", "notes", "health", "dup_id", "done_id"):
            new[k] = old.get(k, [] if k in ("uncertain", "notes") else ({} if k == "health" else ""))
        rows.append(new)
    return rows


def _class_for(membership, class_id, request=None):
    from apps.academics.models import SchoolClass

    from .actions import create_standard_class, standard_class
    cid = str(class_id)
    if cid.startswith(("new:", "asis:")):
        if not membership.has_perm("academics.manage"):
            raise BatchError(f"class {cid.split(':', 1)[1]} doesn't exist yet")
        name = cid.split(":", 1)[1].strip()[:60]
        std = standard_class(name) if cid.startswith("new:") else None
        if std:
            return create_standard_class(membership, std, request=request)
        existing = SchoolClass.objects.filter(school=membership.school, name__iexact=name).first()
        if existing:
            return existing
        from apps.academics import services as ac
        return ac.save_class(school=membership.school, data={"name": name, "level": name, "is_active": True},
                             request=request)
    return SchoolClass.objects.get(pk=int(cid), school=membership.school)


def _family_for(membership, guardian, student, request=None):
    """Brothers and sisters: when one parent now has two or more children here, keep them in one FamilyLink
    family (made once, named after the surname)."""
    from apps.familylink import services as fam
    from apps.students.models import Student
    kids = Student.objects.filter(school=membership.school, guardian_links__guardian=guardian).distinct()
    if kids.count() < 2 and not guardian.family_id:
        return None
    family = guardian.family or next((k.family for k in kids if k.family_id), None)
    if family is None:
        family = fam.create_family(school=membership.school, name=f"{student.last_name} family",
                                   address=student.address or "", request=request)
    if guardian.family_id != family.pk:
        guardian.family = family
        guardian.save(update_fields=["family", "updated_at"])
    kids.filter(family__isnull=True).update(family=family)
    return family


def _same_child(school, row):
    """A student already here with the same first name and surname, unless both have birthdays that differ."""
    import datetime

    from apps.students.models import Student
    try:
        dob = datetime.date.fromisoformat(row.get("date_of_birth") or "")
    except ValueError:
        dob = None
    for s in Student.objects.filter(school=school, first_name__iexact=row["first_name"].strip(),
                                    last_name__iexact=row["last_name"].strip()).order_by("created_at"):
        if dob and s.date_of_birth and s.date_of_birth != dob:
            continue
        return s
    return None


def same_child_notes(rows):
    """The same child on two forms in one pile (two photos of one paper)."""
    first = {}
    notes = {}
    for i, r in enumerate(rows):
        if not r or not (r.get("first_name") and r.get("last_name")):
            continue
        k = (r["first_name"].lower(), r["last_name"].lower())
        if k in first:
            notes[i] = f"Same child as form {first[k] + 1}: only one record will be made (this form fills any gaps)."
        else:
            first[k] = i
    return notes


def _save_health(membership, student, health):
    from apps.ops.models import HealthProfile
    vals = {k: v for k, v in (health or {}).items() if v}
    if not vals or not membership.has_perm("health.manage"):
        return False
    hp, _ = HealthProfile.objects.get_or_create(school=membership.school, student=student)
    for k, v in vals.items():
        if not getattr(hp, k):  # never overwrite what the school already recorded
            setattr(hp, k, v)
    hp.save()
    return True


def _update_existing(membership, s, row, job):
    """Fill in what the school doesn't have yet for a student already registered; never overwrite."""
    changed = []
    for k in ("middle_name", "address", "state_of_origin", "previous_school", "gender"):
        if row.get(k) and not getattr(s, k, ""):
            setattr(s, k, row[k])
            changed.append(k)
    if row.get("date_of_birth") and not s.date_of_birth:
        import datetime
        s.date_of_birth = datetime.date.fromisoformat(row["date_of_birth"])
        changed.append("date_of_birth")
    if job.admission_year and not s.admission_year:
        s.admission_year = job.admission_year
        changed.append("admission_year")
    if changed:
        s.save(update_fields=changed + ["updated_at"])
    return changed


def _pending(row):
    return bool(row and row.get("include") and row.get("action") != "skip" and not row.get("done_id")
                and not row.get("error"))


def register(*, membership, job, rows, request=None, save_health=False, indexes=None):
    """Register the ticked forms. indexes: only these rows now (the page sends big batches in parts so each request
    stays short). Each row remembers it was done, so a part that is sent twice never registers anyone twice."""
    from apps.academics import services as ac
    from apps.academics.access import current_year
    from apps.core import audit
    from apps.core.models import StoredFile
    from apps.records.models import StudentDocument
    from apps.students import services as stu
    from apps.students.models import Student

    from .models import BatchJob
    if job.school_id != membership.school_id or not membership.has_perm("students.manage"):
        raise BatchError("Not allowed.")
    if job.status == BatchJob.DONE:
        raise BatchError("These forms were already registered.")
    year = current_year(membership.school)
    if year is None and any(r and r.get("include") and r.get("action") != "skip" and (r.get("class_id") or job.class_id)
                            for r in rows):
        raise BatchError("No school year is set, so students can't be put in classes. Tap “Set the school year now” "
                         "at the top of this page, then register.")
    done, updated, skipped, errors, health_saved = [], [], 0, [], 0
    made = {}  # this run: (first, last) -> student, so the same child twice in one pile is one record
    rows = [dict(r) if r else r for r in rows]
    todo = range(len(rows)) if indexes is None else [i for i in indexes if 0 <= i < len(rows)]
    for i in todo:
        row = rows[i]
        if row and row.get("done_id"):
            continue
        if not row or not row.get("include") or row.get("action") == "skip":
            skipped += 1
            continue
        if not (row["first_name"] and row["last_name"] and row["gender"]):
            errors.append(f"Form {i + 1}: first name, surname and gender are needed.")
            row["error"] = "missing"
            continue
        try:
            with transaction.atomic():
                existing = None
                key = (row["first_name"].strip().lower(), row["last_name"].strip().lower())
                if row.get("action") != "new_anyway":
                    # Checked again now, not only when the form was read: another batch or Omega chat may have
                    # registered this child in the meantime. Same name (and no different birthday) = same child.
                    existing = made.get(key)
                    if existing is None and row.get("action") == "update" and row.get("dup_id"):
                        existing = Student.objects.filter(pk=row["dup_id"], school=membership.school).first()
                    if existing is None:
                        existing = _same_child(membership.school, row)
                if existing is not None:
                    s = existing
                    _update_existing(membership, s, row, job)
                else:
                    data = {k: row[k] for k in ("first_name", "middle_name", "last_name", "gender", "address",
                                                "state_of_origin", "previous_school") if row.get(k)}
                    if row.get("date_of_birth"):
                        import datetime
                        data["date_of_birth"] = datetime.date.fromisoformat(row["date_of_birth"])
                    if job.admission_year:
                        data["admission_year"] = job.admission_year
                    s = stu.register_student(school=membership.school, data=data, request=request)
                if row.get("guardian_name") or row.get("guardian_phone") or row.get("guardian_email"):
                    if existing is None or not s.guardian_links.exists():
                        g, _ = stu.add_first_guardian(student=s, name=row.get("guardian_name", ""),
                                               phone=row.get("guardian_phone", ""),
                                               phone_2=row.get("guardian_phone_2", ""),
                                               email=row.get("guardian_email", ""),
                                               relationship=row.get("guardian_relationship") or "guardian",
                                               request=request)
                        if g is not None:
                            _family_for(membership, g, s, request=request)
                class_id = row.get("class_id") or job.class_id
                if class_id and year:
                    cls = _class_for(membership, class_id, request=request)
                    current = s.enrollments.filter(academic_year=year, status="active").first()
                    if current is None or current.school_class_id != cls.pk:
                        ac.enroll(student=s, school_class=cls, year=year, request=request)
                if save_health and _save_health(membership, s, row.get("health")):
                    health_saved += 1
                stored = StoredFile.objects.filter(pk=job.files[i]["file_id"], school=membership.school).first()
                if stored:
                    stored.purpose = "student_doc"
                    stored.save(update_fields=["purpose"])
                    StudentDocument.objects.create(school=membership.school, student=s, kind="other",
                                                   title="Admission form", file=stored, uploaded_by=membership.user)
                made[key] = s
                item = {"id": s.pk, "name": s.full_name, "admission_number": s.admission_number}
                (updated if existing is not None else done).append(item)
                row["done_id"] = s.pk
        except Exception as exc:  # noqa: BLE001 - report per form, keep going
            errors.append(f"Form {i + 1} ({row.get('first_name', '')} {row.get('last_name', '')}): {exc}")
            row["error"] = str(exc)[:200]
    prev = job.results if indexes is not None and job.results and not job.results.get("final") else {}
    results = {"registered": prev.get("registered", []) + done, "updated": prev.get("updated", []) + updated,
               "skipped": prev.get("skipped", 0) + skipped, "errors": prev.get("errors", []) + errors,
               "health_saved": prev.get("health_saved", 0) + health_saved, "at": timezone.now().isoformat()}
    remaining = sum(1 for r in rows if _pending(r))
    if remaining == 0:
        results["final"] = True
    job.rows = rows
    if remaining == 0 and (results["registered"] or results["updated"]):
        job.status = BatchJob.DONE
    job.results = results
    job.save(update_fields=["rows", "status", "results", "updated_at"])
    if remaining == 0 and (results["registered"] or results["updated"]):
        done, updated, health_saved = results["registered"], results["updated"], results["health_saved"]
        audit.record("ai.batch_registered", request=request, school=membership.school, target=job,
                     summary=f"Registered {len(done)} and updated {len(updated)} students from admission forms "
                             f"read by Omega" + (f"; health details saved for {health_saved}" if health_saved else ""))
    return dict(job.results, remaining=remaining)


# ------------------------------------------------------------------ thinking ahead

EXPECTED_AGE = {"kg": (2, 6), "nursery": (2, 6), "primary": (5, 7), "jss": (10, 13), "ss": (13, 16)}


def class_name_for(school, class_id):
    from apps.academics.models import SchoolClass
    cid = str(class_id or "")
    if cid.startswith(("new:", "asis:")):
        return cid.split(":", 1)[1]
    if cid.isdigit():
        c = SchoolClass.objects.filter(pk=int(cid), school=school).first()
        return c.name if c else ""
    return ""


def age_note(dob_iso, class_name):
    """'She is 11, which fits JSS 2' / a warning if the age is far from the usual age for that class."""
    import datetime
    import re

    from .actions import class_key
    try:
        dob = datetime.date.fromisoformat(dob_iso or "")
    except ValueError:
        return ""
    m = re.fullmatch(r"(kg|nursery|primary|jss|ss)(\d+)[a-z]?", class_key(class_name))
    if not m:
        return ""
    lo, hi = EXPECTED_AGE[m.group(1)]
    n = int(m.group(2))
    if m.group(1) in ("primary", "jss", "ss"):
        lo, hi = lo + n - 1, hi + n
    age = int((timezone.localdate() - dob).days // 365.25)
    if age < lo - 1 or age > hi + 1:
        return f"Age {age} is unusual for {class_name} (usually {lo}–{hi}). Check the date of birth or class."
    return ""


def class_groups(school, membership, rows, job_class_id=None):
    """Forms grouped by the class written on them ('JSS TWO', 'Jss2' and 'JSS 2' are one group), each with
    Omega's suggestion and the choices for one tap."""
    from apps.academics.models import SchoolClass

    from .actions import class_key, match_class, standard_class
    classes = SchoolClass.objects.filter(school=school, is_active=True)
    groups = {}
    for i, r in enumerate(rows):
        if not r or not r.get("class_written"):
            continue
        key = class_key(r["class_written"]) or r["class_written"].lower()
        g = groups.setdefault(key, {"key": key, "written": {}, "rows": [], "choices": [], "suggest": ""})
        g["written"][r["class_written"]] = g["written"].get(r["class_written"], 0) + 1
        g["rows"].append(i)
    can_create = membership.has_perm("academics.manage")
    for g in groups.values():
        sample = next(iter(g["written"]))
        found = match_class(classes, sample)
        std = standard_class(sample)
        for c in found:
            g["choices"].append((f"{c.pk}", f"{c.name} (your class)"))
        if not found and std and can_create:
            g["choices"].append((f"new:{std[0]}", f"Create {std[0]}"))
        if can_create and not any(sample.strip().lower() == lbl.split(" (")[0].lower() for _, lbl in g["choices"]):
            g["choices"].append((f"asis:{sample.strip()[:60]}", f"Create a class named “{sample.strip()[:60]}” (as written)"))
        g["suggest"] = g["choices"][0][0] if len(found) == 1 or (not found and g["choices"]) else ""
        g["count"] = len(g["rows"])
        g["label"] = ", ".join(f"“{w}”" + (f" ×{n}" if n > 1 else "") for w, n in g["written"].items())
        g["ambiguous"] = len(found) > 1
    return sorted(groups.values(), key=lambda g: -g["count"])


def family_notes(rows):
    """Forms that share a parent phone: they'll be linked as one family."""
    by_phone = {}
    for i, r in enumerate(rows):
        for p in (r or {}).get("guardian_phone"), (r or {}).get("guardian_phone_2"):
            if p and len(p) >= 10:
                by_phone.setdefault(p[-10:], set()).add(i)
    notes = {}
    for idxs in by_phone.values():
        if len(idxs) > 1:
            for i in idxs:
                others = ", ".join(rows[j]["first_name"] or f"form {j + 1}" for j in sorted(idxs) if j != i)
                notes[i] = f"Same parent as {others}: they'll be linked as one family."
    return notes


def existing_student(school, row):
    if not (row.get("first_name") and row.get("last_name")):
        return None
    return _same_child(school, row)


def summary(school, rows, job_class_id=None):
    from collections import Counter
    same = same_child_notes(rows)
    out = {"register": 0, "update": 0, "skip": 0, "classes": Counter(), "new_classes": set(), "parents": set(),
           "health": 0, "need_look": 0, "ready": 0}
    for idx, r in enumerate(rows):
        if not r:
            continue
        if r.get("warnings") or r.get("uncertain"):
            out["need_look"] += 1
        else:
            out["ready"] += 1
        if not r.get("include") or r.get("action") == "skip":
            out["skip"] += 1
            continue
        is_upd = (r.get("action") == "update" and r.get("dup_id")) or (idx in same and
                                                                       r.get("action") != "new_anyway")
        out["update" if is_upd else "register"] += 1
        cid = r.get("class_id") or (str(job_class_id) if job_class_id else "")
        name = class_name_for(school, cid)
        if name:
            out["classes"][name] += 1
        if str(cid).startswith(("new:", "asis:")):
            out["new_classes"].add(name)
        if r.get("guardian_phone") or r.get("guardian_name"):
            out["parents"].add((r.get("guardian_phone") or r.get("guardian_name", "")).lower())
        if any((r.get("health") or {}).values()):
            out["health"] += 1
    out["text"] = (f"Register {out['register']} student(s)"
                   + (f", update {out['update']} already in TOKLAK" if out["update"] else "")
                   + (": " + ", ".join(f"{n} in {c}" for c, n in out["classes"].most_common()) if out["classes"] else "")
                   + (f"; new class(es): {', '.join(sorted(out['new_classes']))}" if out["new_classes"] else "")
                   + f"; {len(out['parents'])} parent(s)" + (f"; skip {out['skip']}" if out["skip"] else "") + ".")
    return out


def setup_year_now(membership, request=None):
    """The ready check's one-tap fix: this school year with the usual Nigerian terms; the term we're in (or the
    next one) is made current."""
    import datetime

    from . import setup
    if not membership.has_perm("academics.manage"):
        raise BatchError("Ask the Head Admin to set the school year.")
    from django.db.models import Q

    from apps.academics import services as ac
    from apps.academics.models import AcademicYear
    cal = setup.nigerian_calendar()
    today = timezone.localdate()
    existing = (AcademicYear.objects.filter(school=membership.school, start_date__lte=today, end_date__gte=today).first()
                or AcademicYear.objects.filter(school=membership.school).filter(
                    Q(name=cal["name"]) | Q(start_date__gt=today)).order_by("start_date").first())
    if existing is not None and existing.terms.exists():
        # The school already made this year: just mark it (and the term we're in, or the next one) as current.
        terms_ = list(existing.terms.order_by("start_date"))
        term = next((t for t in terms_ if t.start_date <= today <= t.end_date), None) or \
            next((t for t in terms_ if t.start_date > today), terms_[-1])
        ac.set_current_term(term=term, request=request)
        return f"School year {existing.name} is now the current year, with {term.name} as the current term."
    terms = [{"name": n, "start": s.isoformat(), "end": e.isoformat()} for n, s, e in cal["terms"]]
    current = next((t for t in terms if t["start"] <= today.isoformat() <= t["end"]), None) or \
        next((t for t in terms if t["start"] > today.isoformat()), terms[-1])
    current["current"] = True
    if existing is not None:
        cal = dict(cal, name=existing.name)
    spec = setup.normalise(membership, {"year": {"name": cal["name"], "start": cal["start"].isoformat(),
                                                 "end": cal["end"].isoformat()}, "terms": terms})
    setup.apply(membership, spec, request=request)
    return f"School year {cal['name']} is set, with {current['name']} as the current term."
