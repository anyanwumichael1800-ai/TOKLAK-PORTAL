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
        if status == AttendanceRecord.ABSENT and not note and settings_for(membership.school).reason_required:
            raise AttendanceError(f"Give a reason for {valid[sid].first_name}'s absence (your school requires one).")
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



# ---------------------------------------------------------------- 0.14: settings, gate-filled registers, analytics
def settings_for(school):
    from .models import AttendanceSettings
    obj, _ = AttendanceSettings.objects.get_or_create(school=school)
    return obj


def fill_from_gate(student, glog, by_user, late):
    """When the school lets gate scans fill the register: mark the student present (or late) for the day, unless
    the register already has a mark. Teachers can still change it."""
    from apps.academics.access import active_enrollment
    if settings_for(student.school).method != "gate_fills":
        return None
    day = timezone.localtime(glog.arrived_at).date()
    if AttendanceRecord.objects.filter(student=student, date=day).exists():
        return None
    e = active_enrollment(student)
    if e is None:
        return None
    return AttendanceRecord.objects.create(
        school=student.school, student=student, school_class=e.school_class, term=term_for_date(student.school, day),
        date=day, status=AttendanceRecord.LATE if late else AttendanceRecord.PRESENT,
        note=f"Gate scan {timezone.localtime(glog.arrived_at):%H:%M}", recorded_by=by_user)


def analytics(school, classes, days=30):
    """Daily attendance rate (last N days with marks), rate by class this term, by weekday, and chronic absence."""
    from collections import defaultdict

    from django.db.models import Count, Q
    from apps.academics.access import current_term
    since = timezone.localdate() - timezone.timedelta(days=days)
    attended = Q(status__in=AttendanceRecord.ATTENDED)
    qs = AttendanceRecord.objects.filter(school=school, school_class__in=classes)
    daily = list(qs.filter(date__gte=since).values("date").annotate(t=Count("id"), ok=Count("id", filter=attended))
                 .order_by("date"))
    term = current_term(school)
    tq = qs.filter(term=term) if term else qs.filter(date__gte=since)
    by_class = list(tq.values("school_class__name", "school_class__level_order")
                    .annotate(t=Count("id"), ok=Count("id", filter=attended),
                              late=Count("id", filter=Q(status=AttendanceRecord.LATE)))
                    .order_by("school_class__level_order", "school_class__name"))
    weekday = defaultdict(lambda: [0, 0])
    for r in tq.values("date", "status"):
        w = weekday[r["date"].weekday()]
        w[1] += 1
        w[0] += 1 if r["status"] in AttendanceRecord.ATTENDED else 0
    per_student = tq.values("student_id").annotate(t=Count("id"), ok=Count("id", filter=attended)).filter(t__gte=5)
    chronic = sum(1 for r in per_student if r["ok"] / r["t"] < 0.9)
    reasons = list(tq.filter(status=AttendanceRecord.ABSENT).exclude(note="").values("note")
                   .annotate(n=Count("id")).order_by("-n")[:8])
    names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    return {
        "daily": [(r["date"], round(100 * r["ok"] / r["t"]) if r["t"] else None) for r in daily],
        "by_class": [{"name": r["school_class__name"], "rate": round(100 * r["ok"] / r["t"]) if r["t"] else None,
                      "late": r["late"], "marks": r["t"]} for r in by_class],
        "weekday": [(names[k], round(100 * v[0] / v[1])) for k, v in sorted(weekday.items()) if v[1]],
        "chronic": chronic, "students": per_student.count(), "reasons": reasons, "term": term}
