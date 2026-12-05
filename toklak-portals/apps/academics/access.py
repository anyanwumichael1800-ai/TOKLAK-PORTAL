"""Which students and classes a staff member may see.

* `students.view_all` or `students.manage` → every student in the school.
* otherwise `students.view` (teachers) → only students actively enrolled, in the
  current academic year, in a class they lead or teach a subject in.
"""
from django.db.models import Q

from apps.students.models import Student

from .models import AcademicYear, ClassSubject, Enrollment, SchoolClass, Term


def current_year(school):
    return AcademicYear.objects.filter(school=school, is_current=True).first() if school else None


def current_term(school):
    return Term.objects.filter(school=school, is_current=True).select_related("academic_year").first() if school else None


def term_for_date(school, day):
    return Term.objects.filter(school=school, start_date__lte=day, end_date__gte=day).first()


def teacher_class_ids(user, school):
    led = SchoolClass.objects.filter(school=school, class_teacher=user, is_active=True).values_list("id", flat=True)
    taught = ClassSubject.objects.filter(school=school, teacher=user, school_class__is_active=True).values_list(
        "school_class_id", flat=True)
    return set(led) | set(taught)


def sees_all_students(membership):
    return membership.has_perm("students.view_all") or membership.has_perm("students.manage")


def visible_students(membership):
    school = membership.school
    qs = Student.objects.filter(school=school)
    if sees_all_students(membership):
        return qs
    if not membership.has_perm("students.view"):
        return qs.none()
    year = current_year(school)
    if year is None:
        return qs.none()
    ids = teacher_class_ids(membership.user, school)
    return qs.filter(enrollments__academic_year=year, enrollments__status=Enrollment.ACTIVE,
                     enrollments__school_class_id__in=ids).distinct()


def visible_classes(membership):
    qs = SchoolClass.objects.filter(school=membership.school)
    if membership.has_perm("academics.manage") or membership.has_perm("attendance.manage") \
            or sees_all_students(membership):
        return qs
    return qs.filter(Q(pk__in=teacher_class_ids(membership.user, membership.school)))


def active_enrollment(student, year=None):
    year = year or current_year(student.school)
    if year is None:
        return None
    return (Enrollment.objects.filter(student=student, academic_year=year, status=Enrollment.ACTIVE)
            .select_related("school_class").first())
