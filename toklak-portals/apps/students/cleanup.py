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
