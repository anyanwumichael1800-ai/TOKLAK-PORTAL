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


def histories(students):
    """history_of for many students at once: one query per kind of record (not per student), so it stays fast on
    a remote database. Returns {student_pk: [what real history they have]}."""
    from apps.students.models import Student
    students = list(students)
    out = {s.pk: (["a login account"] if s.user_id else []) for s in students}
    ids = [s.pk for s in students]
    if not ids:
        return out
    for rel in Student._meta.related_objects:
        model = rel.related_model
        if _label(model) in GOES_WITH:
            continue
        field = rel.field.name
        found = model._base_manager.filter(**{f"{field}__in": ids}).values_list(field, flat=True).distinct()
        name = str(model._meta.verbose_name_plural)
        for pk in found:
            if name not in out[pk]:
                out[pk].append(name)
    for pk in out:
        out[pk].sort()
    return out


def candidates(school, since=None):
    from apps.students.models import Student
    qs = Student.objects.filter(school=school).order_by("-created_at")
    if since:
        qs = qs.filter(created_at__gte=since)
    students = list(qs[:500])
    hist = histories(students)
    return [{"student": s, "history": hist[s.pk]} for s in students]


def _bulk_delete(school, ids):
    """Delete students in one go (one pass per kind of record, not per student), then parents who were only
    theirs and have no login."""
    from apps.familylink.models import Guardian
    from apps.students.models import Student
    if not ids:
        return
    guardian_ids = list(Guardian.objects.filter(relationships__student_id__in=ids).values_list("pk", flat=True)
                        .distinct())
    Student.objects.filter(school=school, pk__in=ids).delete()
    Guardian.objects.filter(pk__in=guardian_ids, user__isnull=True, relationships__isnull=True).delete()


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
    hist = histories(students)
    removed, kept, go = [], [], []
    for s in students:
        if hist[s.pk]:
            kept.append(f"{s.full_name}: has {', '.join(hist[s.pk][:3])}")
            continue
        go.append(s.pk)
        removed.append(f"{s.full_name} ({s.admission_number})")
    _bulk_delete(membership.school, go)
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
    from django.db.models import Count
    from django.db.models.functions import Lower, Trim

    from apps.students.models import Student
    names = (Student.objects.filter(school=school)
             .annotate(f=Lower(Trim("first_name")), l=Lower(Trim("last_name")))
             .values("f", "l").annotate(n=Count("pk")).filter(n__gt=1))
    wanted = {(_norm(x["f"]), _norm(x["l"])) for x in names}
    if not wanted:
        return []
    groups = {}
    for s in Student.objects.filter(school=school, last_name__iregex=r"^\s*(" + "|".join(
            __import__("re").escape(l) for _, l in wanted) + r")\s*$").order_by("created_at", "pk"):
        key = (_norm(s.first_name), _norm(s.last_name))
        if key in wanted:
            groups.setdefault(key, []).append(s)
    pairs = []
    for people in groups.values():
        keep = people[0]
        copies = [s for s in people[1:]
                  if not (keep.date_of_birth and s.date_of_birth and keep.date_of_birth != s.date_of_birth)]
        if copies:
            pairs.append((keep, copies))
    hist = histories([s for _, copies in pairs for s in copies])
    return [{"keep": keep, "copies": [{"student": s, "history": hist[s.pk], "middle_differs": bool(
        keep.middle_name and s.middle_name and _norm(keep.middle_name) != _norm(s.middle_name))} for s in copies]}
        for keep, copies in pairs]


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
    removed, kept, go = [], [], []
    for g in duplicate_groups(membership.school):
        keep = g["keep"]
        for c in g["copies"]:
            s = c["student"]
            if s.pk not in ids:
                continue
            if c["history"]:
                kept.append(f"{s.full_name} ({s.admission_number}): has {', '.join(c['history'][:3])}")
                continue
            changed = []
            for f in ("middle_name", "date_of_birth", "address", "state_of_origin", "previous_school",
                      "admission_year", "family_id"):
                if getattr(s, f, None) and not getattr(keep, f, None):
                    setattr(keep, f, getattr(s, f))
                    changed.append(f)
            if changed:
                keep.save()
            have = set(keep.guardian_links.values_list("guardian_id", flat=True))
            s.guardian_links.exclude(guardian_id__in=have).update(student=keep)
            StudentDocument.objects.filter(school=membership.school, student=s).update(student=keep)
            go.append(s.pk)
            removed.append(f"{s.full_name} ({s.admission_number}), kept {keep.admission_number}")
    _bulk_delete(membership.school, go)
    if removed:
        audit.record("students.duplicates_removed", request=request, school=membership.school,
                     target=membership.school,
                     summary=f"Removed {len(removed)} duplicate student(s): " + "; ".join(removed)[:400])
    return removed, kept
