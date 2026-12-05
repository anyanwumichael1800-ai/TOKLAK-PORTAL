"""Student registration and admissions. All writes are transactional and audited."""
import re

from django.db import transaction
from django.utils import timezone

from apps.core import audit
from apps.familylink import services as family_services
from apps.tenants.models import School

from .models import Application, Student


class StudentError(Exception):
    """A rule was broken. Message is safe to show."""


def next_admission_number(school):
    """Allocate the next admission number under a row lock (call inside a transaction)."""
    locked = School.objects.select_for_update().get(pk=school.pk)
    while True:
        seq = locked.next_admission_seq
        number = f"{locked.admission_number_prefix}{timezone.localdate().year}/{seq:04d}"
        locked.next_admission_seq = seq + 1
        if not Student.objects.filter(school=school, admission_number=number).exists():
            break
    locked.save(update_fields=["next_admission_seq", "updated_at"])
    school.next_admission_seq = locked.next_admission_seq
    return number


STUDENT_FIELDS = ("first_name", "middle_name", "last_name", "gender", "date_of_birth", "current_class",
                  "admission_date", "address", "state_of_origin", "previous_school")


@transaction.atomic
def register_student(*, school, data, request=None, family=None, admission_number=""):
    admission_number = (admission_number or "").strip()
    if admission_number:
        if Student.objects.filter(school=school, admission_number__iexact=admission_number).exists():
            raise StudentError("That admission number is already in use.")
    else:
        admission_number = next_admission_number(school)
    if family is not None and family.school_id != school.pk:
        raise StudentError("Unknown family.")
    fields = {k: data.get(k) for k in STUDENT_FIELDS if k in data}
    for k in ("first_name", "middle_name", "last_name"):
        if fields.get(k):
            fields[k] = re.sub(r"\s+", " ", fields[k]).strip()
    student = Student.objects.create(school=school, admission_number=admission_number, family=family,
                                     admission_date=fields.pop("admission_date", None) or timezone.localdate(),
                                     **fields)
    audit.record("student.registered", request=request, school=school, target=student,
                 summary=f"Registered {student.full_name} ({student.admission_number})")
    return student


@transaction.atomic
def set_status(*, student, status, request=None):
    if status not in dict(Student.STATUS_CHOICES):
        raise StudentError("Unknown status.")
    old = student.status
    if old == status:
        return
    student.status = status
    student.save(update_fields=["status", "updated_at"])
    if status != Student.ACTIVE:
        # Leaving the school ends class places; history is kept.
        from apps.academics.services import end_enrollments
        end_enrollments(student=student, reason=student.get_status_display(), request=request)
    audit.record("student.status_changed", request=request, school=student.school, target=student,
                 summary=f"{student.full_name}: {old} → {status}", metadata={"from": old, "to": status})


@transaction.atomic
def update_student(*, student, data, changed, request=None):
    fields = [k for k in STUDENT_FIELDS if k in data]
    for k in fields:
        setattr(student, k, data[k])
    student.save(update_fields=fields + ["updated_at"])
    audit.record("student.updated", request=request, school=student.school, target=student,
                 summary=f"Updated {student.full_name}", metadata={"fields": list(changed)})


# ---------------------------------------------------------------- admissions

@transaction.atomic
def accept_application(*, application, request=None, admission_number=""):
    app = Application.objects.select_for_update().get(pk=application.pk)
    if not app.is_open:
        raise StudentError("This application has already been decided.")
    school = app.school
    student = register_student(
        school=school, request=request, admission_number=admission_number,
        data={"first_name": app.first_name, "middle_name": app.middle_name, "last_name": app.last_name,
              "gender": app.gender, "date_of_birth": app.date_of_birth,
              "current_class": app.class_applied_for, "previous_school": app.previous_school},
    )
    guardian, created = family_services.find_or_create_guardian(
        school=school, full_name=app.guardian_name, phone=app.guardian_phone, email=app.guardian_email,
        request=request,
    )
    family_services.link_guardian(student=student, guardian=guardian, relationship=app.guardian_relationship,
                                  is_primary=True, request=request)
    _enroll_if_class_exists(student, app.class_applied_for, request)
    app.status = Application.ACCEPTED
    app.student = student
    app.decided_by = request.user if request is not None else None
    app.decided_at = timezone.now()
    app.save()
    audit.record("admission.accepted", request=request, school=school, target=app,
                 summary=f"Admitted {student.full_name} as {student.admission_number}"
                         + ("" if created else f"; linked existing guardian {guardian.full_name}"))
    return student, guardian, created


def _enroll_if_class_exists(student, label, request):
    """If the applied-for class exists by name and a current year is set, enrol."""
    from apps.academics.access import current_year
    from apps.academics.models import SchoolClass
    from apps.academics.services import enroll

    year = current_year(student.school)
    cls = SchoolClass.objects.filter(school=student.school, name__iexact=(label or "").strip(), is_active=True).first()
    if year is not None and cls is not None:
        enroll(student=student, school_class=cls, year=year, request=request, reason="Admission")


@transaction.atomic
def reject_application(*, application, note, request=None):
    app = Application.objects.select_for_update().get(pk=application.pk)
    if not app.is_open:
        raise StudentError("This application has already been decided.")
    app.status = Application.REJECTED
    app.decision_note = note[:255]
    app.decided_by = request.user if request is not None else None
    app.decided_at = timezone.now()
    app.save()
    audit.record("admission.rejected", request=request, school=app.school, target=app,
                 summary=f"Rejected application for {app.first_name} {app.last_name}")


def mark_under_review(*, application, request=None):
    if application.status == Application.SUBMITTED:
        application.status = Application.REVIEW
        application.save(update_fields=["status", "updated_at"])
        audit.record("admission.under_review", request=request, school=application.school, target=application,
                     summary=f"Reviewing {application.first_name} {application.last_name}")
