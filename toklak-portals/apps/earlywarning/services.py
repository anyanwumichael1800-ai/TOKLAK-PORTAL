"""Early warning: students who may need help, with the reasons.

Signals (current term, and only for classes the viewer can see):
* attendance rate under 80% (serious) or under 90%, once there are 5+ register days;
  or 3+ absences in the last 14 days
* subject average (approved or published results) under 40% (serious) or under 50%,
  or 10+ points down on the previous term
* 3+ homework not handed in over the last 30 days
These are prompts for a conversation, not judgements; staff record follow-ups.
"""
from collections import defaultdict
from decimal import Decimal

from django.core.cache import cache
from django.db.models import Count, Q
from django.urls import reverse
from django.utils import timezone

from apps.academics.access import current_term, current_year, visible_classes
from apps.academics.models import Enrollment, Term
from apps.attendance.models import AttendanceRecord
from apps.core import audit

from .models import FollowUp

HIGH, MEDIUM = "high", "medium"


def can_view(m):
    return m.has_perm("earlywarning.view")


def students_in_view(m):
    year = current_year(m.school)
    classes = visible_classes(m).filter(is_active=True)
    return list(Enrollment.objects.filter(school=m.school, academic_year=year, status=Enrollment.ACTIVE,
                                          school_class__in=classes)
                .select_related("student", "school_class").order_by("school_class__level_order",
                                                                    "student__last_name"))


def term_averages(term, class_ids):
    """{student_id: average %} from approved/published sheets of this term."""
    if term is None:
        return {}
    key = f"ew:avg:{term.pk}:{hash(tuple(sorted(class_ids)))}"
    hit = cache.get(key)
    if hit is not None:
        return hit
    from apps.results.models import ResultSheet
    from apps.results.services import sheet_table
    totals = defaultdict(list)
    for sh in ResultSheet.objects.filter(term=term, school_class_id__in=class_ids,
                                         status__in=[ResultSheet.APPROVED, ResultSheet.PUBLISHED]):
        for r in sheet_table(sh)["rows"]:
            if r["percent"] is not None:
                totals[r["student"].pk].append(r["percent"])
    out = {sid: float(sum(v) / len(v)) for sid, v in totals.items()}
    cache.set(key, out, 600)
    return out


def previous_term(term):
    if term is None:
        return None
    return (Term.objects.filter(school=term.school, result_sheets__isnull=False)
            .exclude(pk=term.pk)
            .filter(Q(academic_year__start_date__lt=term.academic_year.start_date)
                    | Q(academic_year=term.academic_year, order__lt=term.order))
            .order_by("-academic_year__start_date", "-order").distinct().first())


def flags(m):
    """List of {student, class, level, reasons[], last_followup} sorted most serious first."""
    enrolls = students_in_view(m)
    if not enrolls:
        return []
    students = [e.student for e in enrolls]
    ids = [s.pk for s in students]
    class_ids = list({e.school_class_id for e in enrolls})
    term = current_term(m.school)
    today = timezone.localdate()

    att = {}
    qs = AttendanceRecord.objects.filter(student_id__in=ids)
    if term is not None:
        qs = qs.filter(term=term)
    attended = [AttendanceRecord.PRESENT, AttendanceRecord.LATE, AttendanceRecord.LEFT_EARLY]
    for r in qs.values("student_id").annotate(total=Count("id"), ok=Count("id", filter=Q(status__in=attended))):
        att[r["student_id"]] = (r["ok"], r["total"])
    recent_abs = dict(AttendanceRecord.objects.filter(student_id__in=ids, status=AttendanceRecord.ABSENT,
                                                      date__gte=today - timezone.timedelta(days=14))
                      .values("student_id").annotate(n=Count("id")).values_list("student_id", "n"))

    now_avg = term_averages(term, class_ids)
    prev = previous_term(term)
    prev_avg = term_averages(prev, list(Enrollment.objects.filter(student_id__in=ids, academic_year=prev.academic_year)
                                        .values_list("school_class_id", flat=True).distinct())) if prev else {}

    from apps.homework.services import missing_counts
    missing = missing_counts(students)

    last_fu = {}
    for f in FollowUp.objects.filter(student_id__in=ids).select_related("by"):
        last_fu.setdefault(f.student_id, f)

    out = []
    for e in enrolls:
        s, reasons, level = e.student, [], None

        def add(text, serious):
            nonlocal level
            reasons.append(text)
            level = HIGH if serious or level == HIGH else MEDIUM

        ok, total = att.get(s.pk, (0, 0))
        if total >= 5:
            rate = round(100 * ok / total)
            if rate < 80:
                add(f"Attendance {rate}% this term", True)
            elif rate < 90:
                add(f"Attendance {rate}% this term", False)
        if recent_abs.get(s.pk, 0) >= 3:
            add(f"Absent {recent_abs[s.pk]} times in the last 2 weeks", recent_abs[s.pk] >= 5)
        avg = now_avg.get(s.pk)
        if avg is not None:
            if avg < 40:
                add(f"Average {avg:.0f}% this term", True)
            elif avg < 50:
                add(f"Average {avg:.0f}% this term", False)
            before = prev_avg.get(s.pk)
            if before is not None and before - avg >= 10:
                add(f"Average down {before - avg:.0f} points since last term", before - avg >= 20)
        if missing.get(s.pk, 0) >= 3:
            add(f"{missing[s.pk]} homework not handed in (last 30 days)", missing[s.pk] >= 6)
        if level:
            if len(reasons) >= 3:
                level = HIGH
            out.append({"student": s, "school_class": e.school_class, "level": level, "reasons": reasons,
                        "followup": last_fu.get(s.pk)})
    out.sort(key=lambda r: (r["level"] != HIGH, -len(r["reasons"]), r["school_class"].level_order,
                            r["student"].last_name))
    return out


def record_followup(*, membership, student, note, ask_parents=False, request=None):
    from apps.notifications.services import guardian_users, notify
    note = note.strip()[:500] or ("Asked parents to contact the school" if ask_parents else "")
    if not note:
        raise ValueError("Write a short note.")
    f = FollowUp.objects.create(school=membership.school, student=student, note=note, parents_asked=ask_parents,
                                by=membership.user)
    if ask_parents:
        notify(guardian_users([student]), school=membership.school, category="announcements",
               title=f"Please contact {membership.school.name} about {student.first_name}",
               body=f"{student.first_name}'s teachers would like to talk with you about how to support "
                    f"{student.first_name} at school. Please call or visit the school office.",
               url=reverse("familylink:portal"), dedupe_key=f"ew:{student.pk}:{timezone.localdate().isoformat()}")
    audit.record("earlywarning.followup", request=request, school=membership.school, target=student,
                 summary=("Asked parents to contact the school. " if ask_parents else "") + "Follow-up noted")
    return f
