"""Academic setup and enrolment. All writes are transactional and audited."""
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.accounts.models import Membership
from apps.core import audit
from apps.students.models import Student

from .models import AcademicYear, ClassSubject, Enrollment, SchoolClass, Subject, Term


class AcademicsError(Exception):
    """A rule was broken. Message is safe to show."""


def _check_member(school, user):
    if user is not None and not Membership.objects.filter(school=school, user=user,
                                                          status=Membership.ACTIVE).exists():
        raise AcademicsError("That person is not an active member of this school.")


# ---------------------------------------------------------------- years & terms

@transaction.atomic
def create_year(*, school, name, start_date, end_date, make_current=False, request=None):
    if end_date <= start_date:
        raise AcademicsError("The year must end after it starts.")
    if AcademicYear.objects.filter(school=school, start_date__lte=end_date, end_date__gte=start_date).exists():
        raise AcademicsError("These dates overlap another academic year.")
    try:
        with transaction.atomic():
            year = AcademicYear.objects.create(school=school, name=name.strip(), start_date=start_date,
                                               end_date=end_date)
    except IntegrityError as exc:
        raise AcademicsError("An academic year with that name already exists.") from exc
    audit.record("academics.year_created", request=request, school=school, target=year, summary=f"Created {year}")
    if make_current:
        set_current_year(year=year, request=request)
    return year


@transaction.atomic
def set_current_year(*, year, request=None):
    AcademicYear.objects.filter(school=year.school, is_current=True).exclude(pk=year.pk).update(is_current=False)
    year.is_current = True
    year.save(update_fields=["is_current", "updated_at"])
    # The current term must belong to the current year.
    Term.objects.filter(school=year.school, is_current=True).exclude(academic_year=year).update(is_current=False)
    # Refresh the display label on student records to this year's class (blank if not enrolled).
    placed = dict(Enrollment.objects.filter(academic_year=year, status=Enrollment.ACTIVE)
                  .values_list("student_id", "school_class__name"))
    for s in Student.objects.filter(school=year.school, status=Student.ACTIVE).only("id", "current_class"):
        label = placed.get(s.pk, s.current_class if not placed else "")
        if label != s.current_class:
            Student.objects.filter(pk=s.pk).update(current_class=label, updated_at=timezone.now())
    audit.record("academics.year_current", request=request, school=year.school, target=year,
                 summary=f"{year} is now the current academic year")


@transaction.atomic
def create_term(*, year, name, order, start_date, end_date, make_current=False, request=None):
    if end_date <= start_date:
        raise AcademicsError("The term must end after it starts.")
    if start_date < year.start_date or end_date > year.end_date:
        raise AcademicsError(f"Term dates must fall inside {year.name} ({year.start_date:%d %b %Y} – "
                             f"{year.end_date:%d %b %Y}).")
    if Term.objects.filter(academic_year=year, start_date__lte=end_date, end_date__gte=start_date).exists():
        raise AcademicsError("These dates overlap another term in this year.")
    try:
        with transaction.atomic():
            term = Term.objects.create(school=year.school, academic_year=year, name=name.strip(), order=order,
                                       start_date=start_date, end_date=end_date)
    except IntegrityError as exc:
        raise AcademicsError("A term with that name already exists in this year.") from exc
    audit.record("academics.term_created", request=request, school=year.school, target=term, summary=f"Created {term}")
    if make_current:
        set_current_term(term=term, request=request)
    return term


@transaction.atomic
def set_current_term(*, term, request=None):
    if not term.academic_year.is_current:
        set_current_year(year=term.academic_year, request=request)
    Term.objects.filter(school=term.school, is_current=True).exclude(pk=term.pk).update(is_current=False)
    term.is_current = True
    term.save(update_fields=["is_current", "updated_at"])
    audit.record("academics.term_current", request=request, school=term.school, target=term,
                 summary=f"{term} is now the current term")


# ---------------------------------------------------------------- classes & subjects

@transaction.atomic
def save_class(*, school, data, instance=None, request=None):
    _check_member(school, data.get("class_teacher"))
    name = data["name"].strip()
    if SchoolClass.objects.filter(school=school, name__iexact=name).exclude(pk=getattr(instance, "pk", None)).exists():
        raise AcademicsError("A class with that name already exists.")
    obj = instance or SchoolClass(school=school)
    for f in ("level", "level_order", "class_teacher", "capacity", "is_active"):
        if f in data:
            setattr(obj, f, data[f])
    obj.name = name
    obj.save()
    audit.record("academics.class_saved", request=request, school=school, target=obj,
                 summary=f"{'Updated' if instance else 'Created'} class {obj.name}"
                         + (f"; class teacher {obj.class_teacher.email}" if obj.class_teacher else ""))
    return obj


@transaction.atomic
def create_subject(*, school, name, code="", request=None):
    name = name.strip()
    if Subject.objects.filter(school=school, name__iexact=name).exists():
        raise AcademicsError("That subject already exists.")
    s = Subject.objects.create(school=school, name=name, code=code.strip().upper())
    audit.record("academics.subject_created", request=request, school=school, target=s, summary=f"Added subject {s}")
    return s


@transaction.atomic
def assign_subject(*, school_class, subject, teacher=None, request=None):
    if subject.school_id != school_class.school_id:
        raise AcademicsError("Unknown subject.")
    _check_member(school_class.school, teacher)
    cs, created = ClassSubject.objects.get_or_create(school=school_class.school, school_class=school_class,
                                                     subject=subject, defaults={"teacher": teacher})
    if not created and cs.teacher_id != getattr(teacher, "pk", None):
        cs.teacher = teacher
        cs.save(update_fields=["teacher", "updated_at"])
    audit.record("academics.subject_assigned", request=request, school=school_class.school, target=cs,
                 summary=f"{subject} in {school_class}: " + (teacher.email if teacher else "no teacher yet"))
    return cs


@transaction.atomic
def remove_subject(*, class_subject, request=None):
    audit.record("academics.subject_removed", request=request, school=class_subject.school,
                 summary=f"Removed {class_subject.subject} from {class_subject.school_class}")
    class_subject.delete()


# ---------------------------------------------------------------- enrolment

@transaction.atomic
def enroll(*, student, school_class, year, request=None, reason="Class change"):
    """Put a student in a class for a year. If they're already in another class
    that year, that enrollment is ended (kept as history) first."""
    if not (student.school_id == school_class.school_id == year.school_id):
        raise AcademicsError("Student, class and year must belong to the same school.")
    if not school_class.is_active:
        raise AcademicsError("That class is inactive.")
    if student.status != Student.ACTIVE:
        raise AcademicsError(f"{student.full_name} is not an active student.")
    today = timezone.localdate()
    current = (Enrollment.objects.select_for_update()
               .filter(student=student, academic_year=year, status=Enrollment.ACTIVE).first())
    if current is not None:
        if current.school_class_id == school_class.pk:
            return current
        current.status = Enrollment.ENDED
        current.ended_on = today
        current.end_reason = reason[:120]
        current.save(update_fields=["status", "ended_on", "end_reason", "updated_at"])
    e = Enrollment.objects.create(school=student.school, student=student, school_class=school_class,
                                  academic_year=year, started_on=max(today, year.start_date))
    if year.is_current:
        Student.objects.filter(pk=student.pk).update(current_class=school_class.name, updated_at=timezone.now())
        student.current_class = school_class.name
    audit.record("student.class_changed" if current else "student.enrolled", request=request, school=student.school,
                 target=student,
                 summary=(f"Moved {student.full_name} from {current.school_class} to {school_class} ({year})"
                          if current else f"Enrolled {student.full_name} in {school_class} ({year})"))
    return e


@transaction.atomic
def end_enrollments(*, student, reason, request=None):
    n = Enrollment.objects.filter(student=student, status=Enrollment.ACTIVE).update(
        status=Enrollment.ENDED, ended_on=timezone.localdate(), end_reason=reason[:120], updated_at=timezone.now())
    if n:
        Student.objects.filter(pk=student.pk).update(current_class="", updated_at=timezone.now())
        student.current_class = ""
    return n


@transaction.atomic
def enroll_from_labels(*, school, year, request=None):
    """One-off helper: turn free-text class labels (from before classes existed)
    into real classes and enrolments. Existing classes are matched by name."""
    created_classes, enrolled = 0, 0
    already = Enrollment.objects.filter(academic_year=year, status=Enrollment.ACTIVE).values_list("student_id",
                                                                                                    flat=True)
    students = (Student.objects.filter(school=school, status=Student.ACTIVE).exclude(current_class="")
                .exclude(pk__in=already))
    for s in students:
        label = s.current_class.strip()
        cls = SchoolClass.objects.filter(school=school, name__iexact=label).first()
        if cls is None:
            cls = SchoolClass.objects.create(school=school, name=label)
            created_classes += 1
        if not cls.is_active:
            continue
        enroll(student=s, school_class=cls, year=year, request=request, reason="Initial enrolment")
        enrolled += 1
    audit.record("academics.labels_converted", request=request, school=school,
                 summary=f"Converted class labels: {created_classes} class(es) created, {enrolled} student(s) enrolled")
    return created_classes, enrolled
