"""Timetable rules (no class or teacher double-booked) and the lesson-note
vetting workflow (draft → submitted → approved / returned)."""
import datetime

from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone

from apps.academics.models import ClassSubject
from apps.core import audit
from apps.notifications.services import notify

from .models import LessonNote, Period, TimetableSlot


class PlanningError(Exception):
    pass


def _manage(m):
    if not m.has_perm("academics.manage"):
        raise PlanningError("Only staff who manage academics can change the timetable.")


# ---------------------------------------------------------------- periods & slots

def add_period(*, membership, name, start_time, end_time, is_break=False, request=None):
    _manage(membership)
    if end_time <= start_time:
        raise PlanningError("A period must end after it starts.")
    if Period.objects.filter(school=membership.school, start_time__lt=end_time, end_time__gt=start_time).exists():
        raise PlanningError("That time overlaps another period.")
    p = Period.objects.create(school=membership.school, name=name.strip()[:40] or "Period", start_time=start_time,
                              end_time=end_time, is_break=is_break)
    audit.record("timetable.period_added", request=request, school=p.school, target=p, summary=f"Period {p}")
    return p


@transaction.atomic
def set_slot(*, membership, school_class, day, period, class_subject=None, label="", room="", request=None):
    """Put a subject (or a label like 'Assembly') in a class's timetable cell; empty both to clear it."""
    _manage(membership)
    school = membership.school
    if not (school_class.school_id == period.school_id == school.pk):
        raise PlanningError("Unknown class or period.")
    if day not in range(6):
        raise PlanningError("Choose a school day.")
    if class_subject is not None and class_subject.school_class_id != school_class.pk:
        raise PlanningError("That subject isn't assigned to this class.")
    existing = TimetableSlot.objects.select_for_update().filter(school_class=school_class, day=day, period=period).first()
    if class_subject is None and not label.strip():
        if existing:
            existing.delete()
        return None
    if period.is_break:
        raise PlanningError(f"{period.name} is a break.")
    if class_subject is not None and class_subject.teacher_id:
        clash = TimetableSlot.objects.filter(school=school, day=day, period=period,
                                             class_subject__teacher_id=class_subject.teacher_id) \
            .exclude(school_class=school_class).select_related("school_class").first()
        if clash:
            raise PlanningError(f"{class_subject.teacher.full_name or class_subject.teacher.email} already teaches "
                                f"{clash.school_class.name} at that time.")
    if room.strip():
        clash = TimetableSlot.objects.filter(school=school, day=day, period=period, room__iexact=room.strip()) \
            .exclude(school_class=school_class).select_related("school_class").first()
        if clash:
            raise PlanningError(f"{clash.room} is already used by {clash.school_class.name} at that time.")
    slot = existing or TimetableSlot(school=school, school_class=school_class, day=day, period=period)
    slot.class_subject, slot.label, slot.room = class_subject, label.strip()[:60], room.strip()[:40]
    try:
        with transaction.atomic():
            slot.save()
    except IntegrityError as exc:
        raise PlanningError("That cell was just changed by someone else. Reload and try again.") from exc
    audit.record("timetable.slot_set", request=request, school=school, target=slot,
                 summary=f"{school_class.name} {dict(TimetableSlot._meta.get_field('day').choices)[day]} "
                         f"{period.name}: {class_subject.subject.name if class_subject else label}")
    return slot


def grid_for_class(school_class):
    periods = list(Period.objects.filter(school=school_class.school))
    slots = {(s.day, s.period_id): s for s in TimetableSlot.objects.filter(school_class=school_class)
             .select_related("class_subject__subject", "class_subject__teacher")}
    return periods, slots


def teacher_week(user, school):
    """{day: [(period, slot)]} for every lesson this teacher has."""
    out = {}
    for s in TimetableSlot.objects.filter(school=school, class_subject__teacher=user) \
            .select_related("period", "school_class", "class_subject__subject").order_by("day", "period__start_time"):
        out.setdefault(s.day, []).append(s)
    return out


# ---------------------------------------------------------------- lesson notes

def can_write(membership, school_class, subject):
    if membership.has_perm("academics.manage"):
        return True
    return ClassSubject.objects.filter(school_class=school_class, subject=subject, teacher=membership.user).exists()


def reviewers(school):
    from apps.accounts.models import Membership
    return [m.user for m in Membership.objects.filter(school=school, status=Membership.ACTIVE)
            .select_related("user", "role") if m.has_perm("lessonnotes.review")]


def monday(d):
    return d - datetime.timedelta(days=d.weekday())


@transaction.atomic
def save_note(*, membership, data, instance=None, ai_assisted=False, request=None):
    cls, subj = data["school_class"], data["subject"]
    if cls.school_id != membership.school_id or subj.school_id != membership.school_id:
        raise PlanningError("Unknown class or subject.")
    if not can_write(membership, cls, subj):
        raise PlanningError("You can only write lesson notes for subjects you teach.")
    if instance is not None:
        if instance.teacher_id != membership.user_id or not instance.editable:
            raise PlanningError("This lesson note can't be edited now.")
        note = instance
    else:
        note = LessonNote(school=membership.school, teacher=membership.user, ai_assisted=ai_assisted)
    for f in ("school_class", "subject", "topic", "objectives", "materials", "content", "activities", "evaluation",
              "assignment"):
        setattr(note, f, data.get(f, "") if f not in ("school_class", "subject") else data[f])
    note.week_starting = monday(data["week_starting"])
    if not note.topic.strip() or not note.objectives.strip() or not note.content.strip():
        raise PlanningError("A lesson note needs a topic, objectives and content.")
    note.save()
    audit.record("lessonnote.saved", request=request, school=note.school, target=note, summary=f"Lesson note: {note}")
    return note


@transaction.atomic
def submit(*, membership, note, request=None):
    note = LessonNote.objects.select_for_update().get(pk=note.pk)
    if note.teacher_id != membership.user_id or not note.editable:
        raise PlanningError("Only your own drafts can be submitted.")
    note.status, note.submitted_at = LessonNote.SUBMITTED, timezone.now()
    note.save(update_fields=["status", "submitted_at", "updated_at"])
    notify([u for u in reviewers(note.school) if u.pk != note.teacher_id], school=note.school, category="account",
           title=f"Lesson note to vet: {note.subject.name} · {note.school_class.name}",
           body=f"{note.teacher.full_name or note.teacher.email}: {note.topic}",
           url=reverse("planning:note", args=[note.pk]), dedupe_key=f"ln:{note.pk}:{int(note.submitted_at.timestamp())}")
    audit.record("lessonnote.submitted", request=request, school=note.school, target=note, summary=f"Submitted {note}")
    return note


@transaction.atomic
def review(*, membership, note, approve, comment="", request=None):
    if not membership.has_perm("lessonnotes.review"):
        raise PlanningError("You can't vet lesson notes.")
    note = LessonNote.objects.select_for_update().get(pk=note.pk)
    if note.school_id != membership.school_id or note.status != LessonNote.SUBMITTED:
        raise PlanningError("Only submitted lesson notes can be vetted.")
    if note.teacher_id == membership.user_id:
        raise PlanningError("You can't vet your own lesson note.")
    if not approve and not comment.strip():
        raise PlanningError("Say what needs changing.")
    note.status = LessonNote.APPROVED if approve else LessonNote.RETURNED
    note.reviewer, note.review_note, note.reviewed_at = membership.user, comment.strip()[:2000], timezone.now()
    note.save(update_fields=["status", "reviewer", "review_note", "reviewed_at", "updated_at"])
    notify([note.teacher], school=note.school, category="account",
           title=f"Lesson note {'approved' if approve else 'returned'}: {note.topic}", body=note.review_note,
           url=reverse("planning:note", args=[note.pk]), dedupe_key=f"ln:{note.pk}:{note.status}:{int(note.reviewed_at.timestamp())}")
    audit.record(f"lessonnote.{note.status}", request=request, school=note.school, target=note,
                 summary=f"{note.get_status_display()}: {note}")
    return note
