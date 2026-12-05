"""Daily class registers."""
from collections import Counter

from django.db import transaction
from django.utils import timezone

from apps.academics.access import current_year, teacher_class_ids, term_for_date
from apps.academics.models import Enrollment
from apps.core import audit

from .models import AttendanceRecord


class AttendanceError(Exception):
    """A rule was broken. Message is safe to show."""


def can_take_register(membership, school_class):
    if school_class.school_id != membership.school_id:
        return False
    if membership.has_perm("attendance.manage"):
        return True
    return membership.has_perm("attendance.take") and school_class.pk in teacher_class_ids(
        membership.user, membership.school)


def roster(school_class, year):
    """Students actively enrolled in this class for the year."""
    return [e.student for e in Enrollment.objects.filter(
        school_class=school_class, academic_year=year, status=Enrollment.ACTIVE
    ).select_related("student").order_by("student__last_name", "student__first_name")]


def within_edit_window(membership, day):
    if membership.has_perm("attendance.manage"):
        return True
    return (timezone.localdate() - day).days <= membership.school.attendance_edit_days


def check_date(school, day):
    if day > timezone.localdate():
        raise AttendanceError("You can't mark attendance for a future date.")
    year = current_year(school)
    if year is None:
        raise AttendanceError("Set the current academic year first (Academics → Setup).")
    if not year.contains(day):
        raise AttendanceError(f"That date is outside the current academic year ({year.name}).")
    return year


@transaction.atomic
def save_register(*, membership, school_class, day, marks, request=None):
    """`marks` = {student_id: (status, note)}. Only students on the class roster
    are accepted. Re-saving updates existing marks. Returns (saved, changed)."""
    if not can_take_register(membership, school_class):
        raise AttendanceError("You can't take the register for this class.")
    year = check_date(membership.school, day)
    if not within_edit_window(membership, day):
        raise AttendanceError(f"Registers older than {membership.school.attendance_edit_days} day(s) can only be "
                              "changed by an administrator.")
    valid = {s.pk: s for s in roster(school_class, year)}
    if not valid:
        raise AttendanceError("No students are enrolled in this class.")
    unknown = set(marks) - set(valid)
    if unknown:
        raise AttendanceError("Some students aren't on this class's roster.")
    statuses = dict(AttendanceRecord.STATUS_CHOICES)
    term = term_for_date(membership.school, day)
    existing = {r.student_id: r for r in AttendanceRecord.objects.select_for_update().filter(
        student_id__in=valid, date=day)}
    saved = changed = 0
    tally = Counter()
    newly_absent = []
    for sid, (status, note) in marks.items():
        if status not in statuses:
            raise AttendanceError("Unknown attendance status.")
        note = (note or "").strip()[:200]
        rec = existing.get(sid)
        if status == AttendanceRecord.ABSENT and (rec is None or rec.status != AttendanceRecord.ABSENT):
            newly_absent.append((valid[sid], note))
        if rec is None:
            AttendanceRecord.objects.create(school=membership.school, student_id=sid, school_class=school_class,
                                            term=term, date=day, status=status, note=note,
                                            recorded_by=membership.user)
        elif (rec.status, rec.note, rec.school_class_id) != (status, note, school_class.pk):
            rec.status, rec.note, rec.school_class, rec.recorded_by, rec.term = (
                status, note, school_class, membership.user, term)
            rec.save(update_fields=["status", "note", "school_class", "recorded_by", "term", "updated_at"])
            changed += 1
        saved += 1
        tally[status] += 1
    _notify_absences(membership.school, day, newly_absent)
    audit.record("attendance.register_saved", request=request, school=membership.school, target=school_class,
                 summary=f"{school_class} register {day:%d %b %Y}: "
                         + ", ".join(f"{n} {statuses[s].lower()}" for s, n in tally.items())
                         + (f" ({changed} changed)" if changed else ""),
                 metadata={"date": day.isoformat(), "changed": changed})
    return saved, changed


def summary(qs):
    """Counts by status + attendance rate for a queryset of records."""
    c = Counter(qs.values_list("status", flat=True))
    total = sum(c.values())
    attended = c[AttendanceRecord.PRESENT] + c[AttendanceRecord.LATE] + c[AttendanceRecord.LEFT_EARLY]
    return {"total": total, "present": c[AttendanceRecord.PRESENT], "late": c[AttendanceRecord.LATE],
            "left_early": c[AttendanceRecord.LEFT_EARLY], "attended": attended,
            "absent": c[AttendanceRecord.ABSENT], "excused": c[AttendanceRecord.EXCUSED],
            "rate": round(100 * attended / total) if total else None}


def student_summary(student, term=None):
    qs = AttendanceRecord.objects.filter(student=student)
    if term is not None:
        qs = qs.filter(term=term)
    return summary(qs)


def _notify_absences(school, day, absent):
    """Tell each child's verified guardians (who may see attendance) once per absence."""
    from django.urls import reverse

    from apps.notifications.services import guardian_users, notify
    for student, note in absent:
        notify(guardian_users([student], "attendance"), school=school, category="attendance",
               title=f"{student.first_name} was marked absent on {day:%a %d %b}",
               body=(f"Reason noted: {note}. " if note else "") + "If this is unexpected, please contact the school.",
               url=reverse("familylink:portal"), dedupe_key=f"absent:{student.pk}:{day.isoformat()}")
