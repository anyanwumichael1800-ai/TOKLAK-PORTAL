"""Who may see and change student/staff records.

* Documents: students.manage uploads and sees; staff documents need hr.manage (staff see their own).
* Behaviour notes: anyone with students.behaviour, for students they can see (teachers: their classes).
  Notes marked "shared" are visible to verified guardians and they are told.
* Discipline: students.discipline records and closes cases; teachers of the student can read them.
"""
from django.urls import reverse

from apps.academics.access import visible_students
from apps.core import audit
from apps.core.files import store_upload
from apps.notifications.services import guardian_users, notify

from .models import BehaviourNote, DisciplineCase, StaffDocument, StudentDocument


class RecordsError(Exception):
    pass


def student_for(m, pk):
    return visible_students(m).filter(pk=pk).first()


def add_document(*, membership, student, kind, title, upload, request=None):
    if not membership.has_perm("students.manage"):
        raise RecordsError("Only staff who manage students can upload documents.")
    f = store_upload(upload, school=membership.school, owner=membership.user, purpose="student_doc",
                     allowed_kinds=("image", "pdf", "video", "audio", "doc"))
    d = StudentDocument.objects.create(school=membership.school, student=student, kind=kind,
                                       title=(title or dict(StudentDocument.KINDS).get(kind, "Document"))[:160],
                                       file=f, uploaded_by=membership.user)
    audit.record("records.student_document_added", request=request, school=membership.school, target=student,
                 summary=f"Document added: {d.title}")
    return d


def add_behaviour(*, membership, student, kind, category, note, share, request=None):
    if not membership.has_perm("students.behaviour"):
        raise RecordsError("You can't record behaviour notes.")
    if kind not in ("positive", "concern") or category not in dict(BehaviourNote.CATEGORIES) or not note.strip():
        raise RecordsError("Choose the type and category and write the note.")
    n = BehaviourNote.objects.create(school=membership.school, student=student, kind=kind, category=category,
                                     note=note.strip()[:500], shared_with_parents=share, recorded_by=membership.user)
    if share:
        notify(guardian_users([student]), school=membership.school, category="activities",
               title=(f"Well done, {student.first_name}!" if kind == "positive"
                      else f"A note from school about {student.first_name}"),
               body=n.note[:200], url=reverse("records:child"), dedupe_key=f"behaviour:{n.pk}")
    audit.record("records.behaviour_noted", request=request, school=membership.school, target=student,
                 summary=f"{n.get_kind_display()} behaviour note ({n.category})" + (", shared with parents" if share else ""))
    return n


def add_discipline(*, membership, student, happened_on, what, action, days, parents_informed, request=None):
    if not membership.has_perm("students.discipline"):
        raise RecordsError("Only staff who handle discipline can record a case.")
    if action not in dict(DisciplineCase.ACTIONS) or not what.strip():
        raise RecordsError("Say what happened and the action taken.")
    c = DisciplineCase.objects.create(school=membership.school, student=student, happened_on=happened_on,
                                      what_happened=what.strip()[:3000], action=action, days=max(0, int(days or 0)),
                                      parents_informed=parents_informed, recorded_by=membership.user)
    if parents_informed:
        notify(guardian_users([student]), school=membership.school, category="announcements",
               title=f"Please contact {membership.school.name} about {student.first_name}",
               body=f"Action taken: {c.get_action_display()}" + (f" ({c.days} day(s))" if c.days else "") +
                    ". Please contact the school office for details.",
               url=reverse("familylink:portal"), dedupe_key=f"discipline:{c.pk}")
    audit.record("records.discipline_case", request=request, school=membership.school, target=student,
                 summary=f"Discipline: {c.get_action_display()}")
    return c


def add_staff_document(*, membership, staff_user, kind, title, upload, request=None):
    if not (membership.has_perm("hr.manage") or staff_user.pk == membership.user_id):
        raise RecordsError("Only HR can upload documents for other staff.")
    f = store_upload(upload, school=membership.school, owner=membership.user, purpose="staff_doc",
                     allowed_kinds=("image", "pdf", "video", "audio", "doc"))
    d = StaffDocument.objects.create(school=membership.school, staff=staff_user, kind=kind,
                                     title=(title or dict(StaffDocument.KINDS).get(kind, "Document"))[:160], file=f,
                                     uploaded_by=membership.user)
    audit.record("records.staff_document_added", request=request, school=membership.school, target=staff_user,
                 summary=f"Staff document added: {d.title}")
    return d


def may_view_file(membership, user, stored):
    if membership is None:
        return False
    if stored.purpose == "student_doc":
        d = StudentDocument.objects.filter(file=stored).first()
        return d is not None and membership.has_perm("students.manage") and \
            visible_students(membership).filter(pk=d.student_id).exists()
    if stored.purpose == "staff_doc":
        d = StaffDocument.objects.filter(file=stored).first()
        return d is not None and (membership.has_perm("hr.manage") or d.staff_id == user.pk)
    return False
