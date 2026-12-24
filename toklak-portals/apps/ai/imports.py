"""Spreadsheet student import (works with or without the AI service):
upload → map columns → preview (errors, duplicates) → approve → execute once → audit.
Nothing is written to student records until the user approves the preview."""
import csv
import datetime
import io
import re

from django.db import transaction
from django.utils import timezone

from apps.core import audit

from .models import ImportJob

MAX_BYTES = 2 * 1024 * 1024
MAX_ROWS = 2000
MAX_COLS = 40

FIELDS = [
    ("first_name", "First name", True), ("last_name", "Last name / surname", True),
    ("middle_name", "Middle name", False), ("gender", "Gender", True), ("date_of_birth", "Date of birth", False),
    ("admission_number", "Admission number", False), ("class_name", "Class", False),
    ("state_of_origin", "State of origin", False), ("address", "Address", False),
    ("previous_school", "Previous school", False), ("admission_year", "Admission year", False),
    ("guardian_name", "Parent/guardian name", False),
    ("guardian_phone", "Parent/guardian phone (emergency contact)", False),
]
SYNONYMS = {
    "first_name": {"firstname", "first", "givenname", "forename", "othername", "othernames"},
    "last_name": {"lastname", "surname", "familyname", "last"},
    "middle_name": {"middlename", "middle"},
    "gender": {"gender", "sex"},
    "date_of_birth": {"dateofbirth", "dob", "birthdate", "birthday", "dateborn"},
    "admission_number": {"admissionnumber", "admissionno", "admno", "regno", "registrationnumber", "studentid"},
    "class_name": {"class", "classname", "arm", "classarm", "form", "grade"},
    "state_of_origin": {"stateoforigin", "state", "origin"},
    "address": {"address", "homeaddress", "residentialaddress"},
    "previous_school": {"previousschool", "lastschool", "formerschool"},
    "admission_year": {"admissionyear", "yearadmitted", "yearofadmission", "admittedin", "entryyear"},
    "guardian_name": {"parentname", "guardianname", "parentsname", "parentorguardianname", "parentguardian",
                      "parentguardianname", "nameofparent", "nameofguardian", "fathersname", "mothersname"},
    "guardian_phone": {"emergencycontact", "emergencycontactnumber", "emergencynumber", "emergencyphone",
                       "parentphone", "parentsphone", "guardianphone", "parentnumber", "guardiannumber",
                       "parentphonenumber", "guardianphonenumber", "phone", "phonenumber", "telephone", "gsm",
                       "contactnumber", "mobile"},
}


class ImportError_(Exception):
    pass


def _norm(h):
    return re.sub(r"[^a-z0-9]", "", str(h).lower())


def _cell(v):
    if v is None:
        return ""
    if isinstance(v, datetime.datetime):
        return v.date().isoformat()
    if isinstance(v, datetime.date):
        return v.isoformat()
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip()[:200]


def read_table(upload):
    name = (upload.name or "").lower()
    if upload.size > MAX_BYTES:
        raise ImportError_("That file is too big (2 MB max). Split it into smaller files.")
    raw = upload.read()
    if name.endswith(".csv"):
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("latin-1")
        rows = list(csv.reader(io.StringIO(text)))
    elif name.endswith(".xlsx"):
        if not raw.startswith(b"PK"):
            raise ImportError_("That doesn't look like a real Excel (.xlsx) file.")
        import openpyxl
        try:
            wb = openpyxl.load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
        except Exception as exc:  # noqa: BLE001 - any parse failure is a user-facing "bad file"
            raise ImportError_("We couldn't read that Excel file.") from exc
        ws = wb.worksheets[0]
        rows = [list(r) for _, r in zip(range(MAX_ROWS + 50), ws.iter_rows(values_only=True))]
        wb.close()
    else:
        raise ImportError_("Upload a .csv or .xlsx file.")
    rows = [[_cell(c) for c in r[:MAX_COLS]] for r in rows]
    rows = [r for r in rows if any(r)]
    if len(rows) < 2:
        raise ImportError_("The file needs a header row and at least one student.")
    if len(rows) - 1 > MAX_ROWS:
        raise ImportError_(f"Up to {MAX_ROWS} students per file, please.")
    headers = rows[0]
    width = len(headers)
    return headers, [(r + [""] * width)[:width] for r in rows[1:]]


def guess_mapping(headers):
    mapping = {}
    for i, h in enumerate(headers):
        n = _norm(h)
        for field, names in SYNONYMS.items():
            if field not in mapping and (n == field.replace("_", "") or n in names):
                mapping[field] = i
                break
    return mapping


def upload(*, membership, file, request=None):
    if not membership.has_perm("students.manage"):
        raise ImportError_("You don't have permission to import students.")
    headers, rows = read_table(file)
    job = ImportJob.objects.create(school=membership.school, user=membership.user, filename=file.name[:150],
                                   headers=headers, rows=rows, mapping=guess_mapping(headers))
    audit.record("import.uploaded", request=request, school=membership.school, target=job,
                 summary=f"Uploaded {job.filename} ({len(rows)} rows) for student import")
    return job


GENDERS = {"m": "male", "male": "male", "boy": "male", "f": "female", "female": "female", "girl": "female"}
DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d %b %Y", "%d %B %Y")


def _parse_date(v):
    v = v.split(" ")[0] if re.match(r"^\d{4}-\d{2}-\d{2} ", v) else v
    for f in DATE_FORMATS:
        try:
            return datetime.datetime.strptime(v, f).date()
        except ValueError:
            continue
    return None


def build_preview(*, membership, job, mapping):
    from apps.academics.models import SchoolClass
    from apps.students.models import Student
    if job.school_id != membership.school_id or job.status not in (ImportJob.UPLOADED, ImportJob.PREVIEWED):
        raise ImportError_("This import can't be changed now.")
    clean = {}
    for field, _, _ in FIELDS:
        v = mapping.get(field)
        if v not in (None, ""):
            idx = int(v)
            if not 0 <= idx < len(job.headers):
                raise ImportError_("Invalid column choice.")
            clean[field] = idx
    if not all(f in clean for f, _, req in FIELDS if req):
        raise ImportError_("Choose the columns for first name, last name and gender.")
    school = membership.school
    classes = {c.name.strip().lower(): c.name for c in SchoolClass.objects.filter(school=school, is_active=True)}
    existing_adm = {a.lower() for a in Student.objects.filter(school=school).values_list("admission_number", flat=True)}
    existing_people = set()
    for f, l, d in Student.objects.filter(school=school).values_list("first_name", "last_name", "date_of_birth"):
        existing_people.add((f.strip().lower(), l.strip().lower(), d.isoformat() if d else ""))
    seen_adm, seen_people, out = set(), set(), []
    today = timezone.localdate()
    for n, row in enumerate(job.rows, start=2):
        d = {f: row[i].strip() for f, i in clean.items()}
        errors, warnings = [], []
        if not d.get("first_name") or not d.get("last_name"):
            errors.append("First and last name are required.")
        if not d.get("gender"):
            errors.append("Gender is required (Male/Female).")
        else:
            g = GENDERS.get(d["gender"].lower())
            if g is None:
                errors.append(f"Gender “{d['gender']}” not recognised (use Male/Female).")
            d["gender"] = g or ""
        if d.get("date_of_birth"):
            dob = _parse_date(d["date_of_birth"])
            if dob is None or dob > today or dob.year < 1950:
                errors.append(f"Date of birth “{d['date_of_birth']}” isn't a valid date (use 2014-03-21 or 21/03/2014).")
            else:
                d["date_of_birth"] = dob.isoformat()
        adm = d.get("admission_number", "")
        if adm:
            if adm.lower() in existing_adm:
                errors.append(f"Admission number {adm} already belongs to a student.")
            elif adm.lower() in seen_adm:
                errors.append(f"Admission number {adm} appears twice in this file.")
            seen_adm.add(adm.lower())
        if d.get("class_name"):
            real = classes.get(d["class_name"].lower())
            if not real:  # 'JSS2', 'jss two', 'Junior Secondary 2', 'Basic 8' all mean JSS 2
                from apps.academics.models import SchoolClass

                from .actions import match_class
                found = match_class(SchoolClass.objects.filter(school=membership.school, is_active=True),
                                    d["class_name"])
                real = found[0].name if len(found) == 1 else None
                if not found and membership.has_perm("academics.manage"):
                    from .actions import standard_class
                    std = standard_class(d["class_name"])
                    if std:
                        real = "new:" + std[0]
                        if not any(w.startswith(f"New class {std[0]}") for w in warnings):
                            warnings.append(f"New class {std[0]} will be created.")
                if len(found) > 1:
                    warnings.append(f"“{d['class_name']}” could be " + ", ".join(c.name for c in found[:6])
                                    + "; the student will be added without a class.")
            if real:
                d["class_name"] = real
            else:
                if not any(w.startswith(f"“{d['class_name']}” could be") for w in warnings):
                    warnings.append(f"No class called “{d['class_name']}”; the student will be added without a class.")
                d["class_name"] = ""
        key = (d.get("first_name", "").lower(), d.get("last_name", "").lower(), d.get("date_of_birth", ""))
        status = "error" if errors else "ok"
        if not errors:
            if key in existing_people or (key[2] == "" and any(p[:2] == key[:2] for p in existing_people)):
                status = "duplicate"
                warnings.append("A student with this name" + (" and date of birth" if key[2] else "") +
                                " already exists. Skipped unless you choose to import duplicates.")
            elif key in seen_people:
                status = "duplicate"
                warnings.append("Same student appears earlier in this file.")
        seen_people.add(key)
        out.append({"n": n, "data": d, "errors": errors, "warnings": warnings, "status": status})
    counts = {s: sum(1 for r in out if r["status"] == s) for s in ("ok", "duplicate", "error")}
    job.mapping, job.preview, job.status = clean, {"rows": out, "counts": counts}, ImportJob.PREVIEWED
    job.save(update_fields=["mapping", "preview", "status", "updated_at"])
    return job


@transaction.atomic
def execute(*, membership, job_id, include_duplicates=False, request=None):
    from apps.academics import services as ac
    from apps.academics.access import current_year
    from apps.academics.models import SchoolClass
    from apps.students import services as stu
    if not membership.has_perm("students.manage"):
        raise ImportError_("You don't have permission to import students.")
    job = ImportJob.objects.select_for_update().filter(pk=job_id, school=membership.school).first()
    if job is None or job.status != ImportJob.PREVIEWED:
        raise ImportError_("This import has already run or hasn't been previewed.")
    year = current_year(membership.school)
    classes = {c.name: c for c in SchoolClass.objects.filter(school=membership.school)}
    created, skipped, failed, enrolled = [], 0, [], 0
    for r in job.preview["rows"]:
        if r["status"] == "error" or (r["status"] == "duplicate" and not include_duplicates):
            skipped += 1
            continue
        d = dict(r["data"])
        cname = d.pop("class_name", "") or ""
        cls = classes.get(cname)
        if cls is None and cname.startswith("new:") and membership.has_perm("academics.manage"):
            from .actions import create_standard_class, standard_class
            std = standard_class(cname[4:])
            if std:
                cls = create_standard_class(membership, std, request=request)
                classes[cls.name] = classes[cname] = cls
        adm = d.pop("admission_number", "")
        if d.get("date_of_birth"):
            d["date_of_birth"] = datetime.date.fromisoformat(d["date_of_birth"])
        g_name, g_phone = d.pop("guardian_name", ""), d.pop("guardian_phone", "")
        try:
            d["admission_year"] = int(str(d.get("admission_year") or "").strip()[:4]) if d.get("admission_year") else None
        except ValueError:
            d["admission_year"] = None
        if not d.get("admission_year"):
            d.pop("admission_year", None)
        try:
            with transaction.atomic():
                s = stu.register_student(school=membership.school, data=d, admission_number=adm, request=request)
                if g_name or g_phone:
                    stu.add_first_guardian(student=s, name=g_name, phone=g_phone, request=request)
                if cls and year:
                    ac.enroll(student=s, school_class=cls, year=year)
                    enrolled += 1
            created.append(s.pk)
        except Exception as exc:  # noqa: BLE001 - per-row failure is reported, others continue
            failed.append({"n": r["n"], "error": str(exc)[:200]})
    job.status = ImportJob.EXECUTED
    job.results = {"created": len(created), "skipped": skipped, "failed": failed, "enrolled": enrolled,
                   "student_ids": created[:MAX_ROWS]}
    job.save(update_fields=["status", "results", "updated_at"])
    audit.record("import.executed", request=request, school=membership.school, target=job,
                 summary=f"Imported {len(created)} students from {job.filename} ({skipped} skipped, "
                         f"{len(failed)} failed)")
    return job


def cancel(*, membership, job_id):
    ImportJob.objects.filter(pk=job_id, school=membership.school,
                             status__in=[ImportJob.UPLOADED, ImportJob.PREVIEWED]).update(
        status=ImportJob.CANCELLED, rows=[], updated_at=timezone.now())
