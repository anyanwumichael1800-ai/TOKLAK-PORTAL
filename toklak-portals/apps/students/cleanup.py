"""Remove TEST students safely (Head Admin only).

School records are permanent, so this only removes students who have no real history yet: no attendance, scores,
results, fees, CBT, homework, health or welfare records, merits, certificates, store orders, logins, and so on.
What may go with them: their class placement, parent links, uploaded documents (e.g. the admission form photo)
and pending invitations. A parent record created only for them goes too, unless it has a login. Everything removed
is listed in the audit log."""
import datetime

from django.db import transaction
from django.db.models import ProtectedError
from django.db.models.deletion import Collector
from django.utils import timezone

# Records that may be removed together with a test student.
GOES_WITH = {"academics.enrollment", "familylink.guardianrelationship", "records.studentdocument",
             "accounts.invitation", "safeguard.pickupperson",
             # made automatically just by opening pages (ID cards, pickup passes): not real history
             "clocking.studentcard", "safeguard.pickupcode"}


class CleanupError(Exception):
    pass


def _label(model):
    return f"{model._meta.app_label}.{model._meta.model_name}"


def history_of(student):
    """What real history this student has (empty list = safe to remove)."""
    if student.user_id:
        return ["a login account"]
    c = Collector(using="default")
    try:
        c.collect([student])
    except ProtectedError as exc:
        return sorted({str(o._meta.verbose_name_plural) for o in exc.protected_objects})
    found = set()
    for model, objs in c.data.items():
        if model is type(student) or _label(model) in GOES_WITH or not objs:
            continue
        found.add(str(model._meta.verbose_name_plural))
    for qs in c.fast_deletes:
        if _label(qs.model) not in GOES_WITH and qs.exists():
            found.add(str(qs.model._meta.verbose_name_plural))
    return sorted(found)


def candidates(school, since=None):
    from apps.students.models import Student
    qs = Student.objects.filter(school=school).order_by("-created_at")
    if since:
        qs = qs.filter(created_at__gte=since)
    out = []
    for s in qs[:500]:
        out.append({"student": s, "history": history_of(s)})
    return out


def since_for(word):
    now = timezone.now()
    return {"today": now.replace(hour=0, minute=0, second=0, microsecond=0) if timezone.is_naive(now)
            else timezone.localtime(now).replace(hour=0, minute=0, second=0, microsecond=0),
            "7days": now - datetime.timedelta(days=7), "30days": now - datetime.timedelta(days=30),
            "all": None}.get(word, now - datetime.timedelta(days=7))


@transaction.atomic
def remove(*, membership, student_ids, typed_count, request=None):
    from apps.core import audit
    from apps.familylink.models import Guardian
    from apps.students.models import Student
    if not membership.is_head:
        raise CleanupError("Only the Head Admin can remove test students.")
    ids = [int(i) for i in student_ids]
    if not ids:
        raise CleanupError("Tick the test students to remove.")
    if str(typed_count).strip() != str(len(ids)):
        raise CleanupError(f"To confirm, type the number of students you ticked ({len(ids)}).")
    students = list(Student.objects.select_for_update().filter(school=membership.school, pk__in=ids))
    removed, kept = [], []
    for s in students:
        hist = history_of(s)
        if hist:
            kept.append(f"{s.full_name}: has {', '.join(hist[:3])}")
            continue
        guardians = list(Guardian.objects.filter(relationships__student=s).distinct())
        name, adm = s.full_name, s.admission_number
        s.delete()
        for g in guardians:
            if g.user_id is None and not g.relationships.exists():
                g.delete()
        removed.append(f"{name} ({adm})")
    if removed:
        audit.record("students.test_removed", request=request, school=membership.school, target=membership.school,
                     summary=f"Removed {len(removed)} test student(s): " + "; ".join(removed)[:400])
    return removed, kept


# ------------------------------------------------------------------ duplicates

def _norm(s):
    return " ".join(str(s or "").lower().split())


def duplicate_groups(school):
    """Students registered more than once: same first name and surname (and the same date of birth when both have
    one). The first registered is kept; the others are copies. A copy can be removed only if it has no real records
    of its own."""
    from apps.students.models import Student
    groups = {}
    for s in Student.objects.filter(school=school).order_by("created_at", "pk"):
        groups.setdefault((_norm(s.first_name), _norm(s.last_name)), []).append(s)
    out = []
    for people in groups.values():
        if len(people) < 2:
            continue
        keep, copies = people[0], []
        for s in people[1:]:
            if keep.date_of_birth and s.date_of_birth and keep.date_of_birth != s.date_of_birth:
                continue  # different birthdays: probably two different children with the same name
            copies.append({"student": s, "history": history_of(s), "middle_differs":
                           bool(keep.middle_name and s.middle_name and _norm(keep.middle_name) != _norm(s.middle_name))})
        if copies:
            out.append({"keep": keep, "copies": copies})
    return out


@transaction.atomic
def remove_duplicates(*, membership, student_ids, typed_count, request=None):
    """Remove the ticked copies. Before a copy goes, anything the kept record is missing (middle name, date of birth,
    address, parent) is copied over, and its uploaded forms move to the kept record."""
    from apps.core import audit
    from apps.familylink.models import Guardian
    from apps.records.models import StudentDocument
    if not membership.is_head:
        raise CleanupError("Only the Head Admin can remove duplicate students.")
    ids = {int(i) for i in student_ids}
    if not ids:
        raise CleanupError("Tick the copies to remove.")
    if str(typed_count).strip() != str(len(ids)):
        raise CleanupError(f"To confirm, type the number of copies you ticked ({len(ids)}).")
    removed, kept = [], []
    for g in duplicate_groups(membership.school):
        keep = g["keep"]
        for c in g["copies"]:
            s = c["student"]
            if s.pk not in ids:
                continue
            if history_of(s):
                kept.append(f"{s.full_name} ({s.admission_number}): has {', '.join(history_of(s)[:3])}")
                continue
            changed = []
            for f in ("middle_name", "date_of_birth", "address", "state_of_origin", "previous_school",
                      "admission_year", "family_id"):
                if getattr(s, f, None) and not getattr(keep, f, None):
                    setattr(keep, f, getattr(s, f))
                    changed.append(f)
            if changed:
                keep.save()
            for link in s.guardian_links.select_related("guardian"):
                if not keep.guardian_links.filter(guardian=link.guardian).exists():
                    link.student = keep
                    link.save(update_fields=["student", "updated_at"])
            StudentDocument.objects.filter(school=membership.school, student=s).update(student=keep)
            guardians = list(Guardian.objects.filter(relationships__student=s).distinct())
            name, adm = s.full_name, s.admission_number
            s.delete()
            for gd in guardians:
                if gd.user_id is None and not gd.relationships.exists():
                    gd.delete()
            removed.append(f"{name} ({adm}), kept {keep.admission_number}")
    if removed:
        audit.record("students.duplicates_removed", request=request, school=membership.school,
                     target=membership.school,
                     summary=f"Removed {len(removed)} duplicate student(s): " + "; ".join(removed)[:400])
    return removed, kept
