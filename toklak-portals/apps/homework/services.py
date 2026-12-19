"""Homework: set → submit → mark → return. Teachers set homework only for class
subjects they teach (or anyone with academics.manage)."""
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from apps.academics.access import active_enrollment, current_year
from apps.academics.models import ClassSubject, Enrollment
from apps.core import audit
from apps.notifications.services import guardian_users, notify

from .models import Homework, Submission


class HomeworkError(Exception):
    pass


def can_set(m, school_class, subject):
    if not (m.has_perm("homework.set") or m.has_perm("academics.manage")):
        return False
    if m.has_perm("academics.manage"):
        return True
    return ClassSubject.objects.filter(school=m.school, school_class=school_class, subject=subject,
                                       teacher=m.user).exists()


def teaching(m):
    """(class, subject) pairs this member may set homework for."""
    qs = ClassSubject.objects.filter(school=m.school, school_class__is_active=True).select_related(
        "school_class", "subject")
    if not m.has_perm("academics.manage"):
        qs = qs.filter(teacher=m.user)
    return list(qs.order_by("school_class__level_order", "school_class__name", "subject__name"))


def roster(school_class):
    return [e.student for e in Enrollment.objects.filter(
        school_class=school_class, status=Enrollment.ACTIVE, academic_year=current_year(school_class.school))
        .select_related("student").order_by("student__last_name", "student__first_name")]


def visible_homework(m):
    qs = Homework.objects.filter(school=m.school).select_related("school_class", "subject", "set_by")
    if m.has_perm("academics.manage"):
        return qs
    pairs = ClassSubject.objects.filter(school=m.school, teacher=m.user).values_list("school_class_id", "subject_id")
    from django.db.models import Q
    q = Q(set_by=m.user)
    for c, s in pairs:
        q |= Q(school_class_id=c, subject_id=s)
    return qs.filter(q)


def for_student(student):
    e = active_enrollment(student)
    if e is None:
        return Homework.objects.none()
    return (Homework.objects.filter(school_class=e.school_class, cancelled_at__isnull=True)
            .select_related("subject"))


def create(*, membership, school_class, subject, title, instructions, due_at, max_score=None, allow_late=True,
           attachment=None, tell_parents=False, request=None):
    if not can_set(membership, school_class, subject):
        raise HomeworkError("You can only set homework for subjects you teach in that class.")
    if not title.strip():
        raise HomeworkError("Give the homework a title.")
    if due_at <= timezone.now():
        raise HomeworkError("The due date must be in the future.")
    hw = Homework.objects.create(school=membership.school, school_class=school_class, subject=subject,
                                 title=title.strip()[:160], instructions=instructions.strip()[:5000], due_at=due_at,
                                 max_score=max_score or None, allow_late=allow_late, attachment=attachment,
                                 set_by=membership.user)
    audit.record("homework.set", request=request, school=hw.school, target=hw,
                 summary=f"{subject.name} homework for {school_class.name}: {hw.title}")
    students = roster(school_class)
    url = reverse("homework:student_detail", args=[hw.pk])
    body = f"Due {timezone.localtime(due_at):%a %d %b, %H:%M}."
    notify([s.user for s in students if s.user_id], school=hw.school, category="activities",
           title=f"New {subject.name} homework: {hw.title}", body=body, url=url, dedupe_key=f"hw:{hw.pk}:new")
    if tell_parents:
        notify(guardian_users(students), school=hw.school, category="activities",
               title=f"New {subject.name} homework for {school_class.name}: {hw.title}", body=body,
               url=reverse("homework:home"), dedupe_key=f"hw:{hw.pk}:new:p")
    return hw


@transaction.atomic
def submit(*, student, homework, text="", file=None):
    hw = Homework.objects.select_for_update().get(pk=homework.pk)
    if hw.cancelled_at or not for_student(student).filter(pk=hw.pk).exists():
        raise HomeworkError("This homework isn't for your class.")
    now = timezone.now()
    late = now > hw.due_at
    if late and not hw.allow_late:
        raise HomeworkError("The due date has passed and your teacher isn't accepting late work.")
    if not text.strip() and file is None:
        raise HomeworkError("Write your answer or attach a photo or PDF.")
    sub = Submission.objects.filter(homework=hw, student=student).first()
    if sub and sub.marked_at:
        raise HomeworkError("Your teacher has already marked this.")
    if sub is None:
        sub = Submission(school=hw.school, homework=hw, student=student)
    sub.text, sub.submitted_at, sub.is_late = text.strip()[:20000], now, late
    if file is not None:
        sub.file = file
    sub.save()
    return sub


def mark(*, membership, submission, score=None, feedback="", request=None):
    hw = submission.homework
    if not can_set(membership, hw.school_class, hw.subject):
        raise HomeworkError("You can only mark homework for subjects you teach.")
    if score is not None and hw.max_score is not None and not 0 <= score <= hw.max_score:
        raise HomeworkError(f"The score must be between 0 and {hw.max_score}.")
    submission.score, submission.feedback = score, feedback.strip()[:3000]
    submission.marked_by, submission.marked_at = membership.user, timezone.now()
    submission.save(update_fields=["score", "feedback", "marked_by", "marked_at", "updated_at"])
    st = submission.student
    title = f"{hw.subject.name} homework marked: {hw.title}"
    body = (f"Score {score}/{hw.max_score}. " if score is not None and hw.max_score else "") + (
        "Your teacher left feedback." if submission.feedback else "")
    if st.user_id:
        notify([st.user], school=hw.school, category="activities", title=title, body=body,
               url=reverse("homework:student_detail", args=[hw.pk]), dedupe_key=f"hw:{hw.pk}:marked:{st.pk}")
    notify(guardian_users([st], "results"), school=hw.school, category="activities",
           title=f"{st.first_name}'s {title[0].lower() + title[1:]}", body=body, url=reverse("homework:home"),
           dedupe_key=f"hw:{hw.pk}:marked:{st.pk}:p")
    return submission


def remind(*, membership, homework, request=None):
    """Remind students (and their parents) who haven't handed in yet. Once a day at most."""
    if not can_set(membership, homework.school_class, homework.subject):
        raise HomeworkError("You can only send reminders for homework you teach.")
    done = set(homework.submissions.values_list("student_id", flat=True))
    missing = [s for s in roster(homework.school_class) if s.pk not in done]
    day = timezone.localdate().isoformat()
    title = f"Reminder: {homework.subject.name} homework \"{homework.title}\""
    body = f"Due {timezone.localtime(homework.due_at):%a %d %b, %H:%M}. It hasn't been handed in yet."
    notify([s.user for s in missing if s.user_id], school=homework.school, category="activities", title=title,
           body=body, url=reverse("homework:student_detail", args=[homework.pk]),
           dedupe_key=f"hw:{homework.pk}:remind:{day}")
    notify(guardian_users(missing), school=homework.school, category="activities", title=title, body=body,
           url=reverse("homework:home"), dedupe_key=f"hw:{homework.pk}:remind:{day}:p")
    audit.record("homework.reminded", request=request, school=homework.school, target=homework,
                 summary=f"Reminded {len(missing)} student(s)")
    return len(missing)


def missing_counts(students, since_days=30):
    """{student_id: homework due in the last N days that wasn't handed in}."""
    now = timezone.now()
    out = {}
    by_class = {}
    for st in students:
        e = active_enrollment(st)
        if e:
            by_class.setdefault(e.school_class_id, []).append(st.pk)
    for class_id, ids in by_class.items():
        hws = list(Homework.objects.filter(school_class_id=class_id, cancelled_at__isnull=True,
                                           due_at__lt=now, due_at__gte=now - timezone.timedelta(days=since_days))
                   .values_list("pk", flat=True))
        if not hws:
            continue
        handed = {}
        for sid in Submission.objects.filter(homework_id__in=hws, student_id__in=ids).values_list("student_id",
                                                                                               flat=True):
            handed[sid] = handed.get(sid, 0) + 1
        for sid in ids:
            out[sid] = len(hws) - handed.get(sid, 0)
    return out


def may_view_file(membership, user, stored):
    """File access for homework attachments and submissions."""
    from apps.familylink.access import link_for, own_student_record
    hw = Homework.objects.filter(attachment=stored).select_related("school_class", "subject").first()
    if hw is not None:
        if membership and can_set(membership, hw.school_class, hw.subject):
            return True
        own = own_student_record(user, stored.school)
        if own and for_student(own).filter(pk=hw.pk).exists():
            return True
        from apps.familylink.access import visible_children
        return any(for_student(c).filter(pk=hw.pk).exists() for c in visible_children(user, stored.school))
    sub = Submission.objects.filter(file=stored).select_related("homework__school_class", "homework__subject").first()
    if sub is None:
        return False
    if membership and can_set(membership, sub.homework.school_class, sub.homework.subject):
        return True
    own = own_student_record(user, stored.school)
    return (own is not None and own.pk == sub.student_id) or link_for(user, stored.school, sub.student_id) is not None
