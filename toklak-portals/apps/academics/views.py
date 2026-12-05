from django.contrib import messages
from django.db.models import Count, IntegerField, Q, Value
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.accounts.decorators import require_perm
from apps.students.models import Student

from . import services
from .access import current_term, current_year, teacher_class_ids, visible_classes
from .forms import AssignSubjectForm, ClassForm, SubjectForm, TermForm, YearForm
from .models import AcademicYear, ClassSubject, Enrollment, SchoolClass, Subject, Term


def _classes_with_counts(qs, year):
    if year is None:
        return qs.select_related("class_teacher").annotate(n=Value(0, output_field=IntegerField()))
    return qs.select_related("class_teacher").annotate(
        n=Count("enrollments", filter=Q(enrollments__academic_year=year, enrollments__status=Enrollment.ACTIVE)))


@require_perm("academics.view")
def home(request):
    m = request.membership
    school = request.school
    year, term = current_year(school), current_term(school)
    manage = m.has_perm("academics.manage")
    ctx = {"year": year, "term": term, "manage": manage,
           "classes": _classes_with_counts(visible_classes(m).filter(is_active=True), year),
           "my_class_ids": teacher_class_ids(request.user, school)}
    if manage:
        enrolled = Enrollment.objects.filter(academic_year=year, status=Enrollment.ACTIVE).values_list(
            "student_id", flat=True) if year else []
        ctx["checklist"] = {
            "year": year is not None, "term": term is not None,
            "classes": SchoolClass.objects.filter(school=school).exists(),
            "subjects": Subject.objects.filter(school=school).exists(),
        }
        active = Student.objects.filter(school=school, status=Student.ACTIVE)
        ctx["unenrolled"] = active.exclude(pk__in=enrolled).count()
        ctx["labels_to_convert"] = active.exclude(pk__in=enrolled).exclude(current_class="").count()
    return render(request, "academics/home.html", ctx)


# ---------------------------------------------------------------- setup

@require_perm("academics.manage")
def setup(request):
    school = request.school
    year_form = YearForm(prefix="y")
    term_form = TermForm(prefix="t")
    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action == "year":
                year_form = YearForm(request.POST, prefix="y")
                if year_form.is_valid():
                    d = year_form.cleaned_data
                    services.create_year(school=school, name=d["name"], start_date=d["start_date"],
                                         end_date=d["end_date"], make_current=d["make_current"], request=request)
                    messages.success(request, f"Academic year {d['name']} created.")
                    return redirect("academics:setup")
            elif action == "term":
                term_form = TermForm(request.POST, prefix="t")
                year = get_object_or_404(AcademicYear, pk=request.POST.get("year"), school=school)
                if term_form.is_valid():
                    d = term_form.cleaned_data
                    services.create_term(year=year, name=d["name"], order=d["order"], start_date=d["start_date"],
                                         end_date=d["end_date"], make_current=d["make_current"], request=request)
                    messages.success(request, f"{d['name']} added to {year.name}.")
                    return redirect("academics:setup")
            elif action == "current_year":
                services.set_current_year(year=get_object_or_404(AcademicYear, pk=request.POST.get("year"),
                                                                 school=school), request=request)
                return redirect("academics:setup")
            elif action == "current_term":
                services.set_current_term(term=get_object_or_404(Term, pk=request.POST.get("term"), school=school),
                                          request=request)
                return redirect("academics:setup")
            elif action == "convert_labels":
                year = current_year(school)
                if year is None:
                    messages.error(request, "Set the current academic year first.")
                else:
                    c, e = services.enroll_from_labels(school=school, year=year, request=request)
                    messages.success(request, f"Created {c} class(es) and enrolled {e} student(s) in {year.name}.")
                return redirect("academics:home")
        except services.AcademicsError as exc:
            messages.error(request, str(exc))
    years = AcademicYear.objects.filter(school=school).prefetch_related("terms")
    return render(request, "academics/setup.html", {"years": years, "year_form": year_form, "term_form": term_form})


# ---------------------------------------------------------------- classes

@require_perm("academics.manage")
def class_create(request):
    form = ClassForm(request.POST or None, school=request.school)
    if request.method == "POST" and form.is_valid():
        try:
            cls = services.save_class(school=request.school, data=form.cleaned_data, request=request)
        except services.AcademicsError as exc:
            form.add_error("name", str(exc))
        else:
            messages.success(request, f"Class {cls.name} created.")
            return redirect("academics:class", pk=cls.pk)
    return render(request, "academics/class_form.html", {"form": form})


@require_perm("academics.view")
def class_detail(request, pk):
    m = request.membership
    cls = get_object_or_404(visible_classes(m).select_related("class_teacher"), pk=pk)
    year = current_year(request.school)
    manage = m.has_perm("academics.manage")
    roster = (Enrollment.objects.filter(school_class=cls, academic_year=year, status=Enrollment.ACTIVE)
              .select_related("student").order_by("student__last_name", "student__first_name") if year else [])
    ctx = {"cls": cls, "year": year, "roster": roster, "manage": manage,
           "subjects": cls.class_subjects.select_related("subject", "teacher")}
    if manage:
        ctx["form"] = ClassForm(instance=cls, school=request.school)
        ctx["assign_form"] = AssignSubjectForm(school=request.school)
        if year:
            enrolled = Enrollment.objects.filter(academic_year=year, status=Enrollment.ACTIVE).values_list(
                "student_id", flat=True)
            ctx["unenrolled"] = Student.objects.filter(school=request.school, status=Student.ACTIVE).exclude(
                pk__in=enrolled)
    from apps.attendance.services import can_take_register
    ctx["can_register"] = can_take_register(m, cls)
    return render(request, "academics/class_detail.html", ctx)


def _class(request, pk):
    return get_object_or_404(SchoolClass, pk=pk, school=request.school)


@require_perm("academics.manage")
@require_POST
def class_edit(request, pk):
    cls = _class(request, pk)
    form = ClassForm(request.POST, instance=SchoolClass.objects.get(pk=cls.pk), school=request.school)
    if form.is_valid():
        try:
            services.save_class(school=request.school, data=form.cleaned_data, instance=cls, request=request)
            messages.success(request, "Class saved.")
        except services.AcademicsError as exc:
            messages.error(request, str(exc))
    else:
        messages.error(request, "Check the class details: " + "; ".join(
            f"{k}: {' '.join(v)}" for k, v in form.errors.items()))
    return redirect("academics:class", pk=pk)


@require_perm("academics.manage")
@require_POST
def class_assign_subject(request, pk):
    cls = _class(request, pk)
    form = AssignSubjectForm(request.POST, school=request.school)
    if form.is_valid():
        try:
            services.assign_subject(school_class=cls, subject=form.cleaned_data["subject"],
                                    teacher=form.cleaned_data["teacher"], request=request)
            messages.success(request, "Subject assignment saved.")
        except services.AcademicsError as exc:
            messages.error(request, str(exc))
    else:
        messages.error(request, "Choose a subject.")
    return redirect("academics:class", pk=pk)


@require_perm("academics.manage")
@require_POST
def class_remove_subject(request, pk, cs_pk):
    cs = get_object_or_404(ClassSubject, pk=cs_pk, school_class_id=pk, school=request.school)
    services.remove_subject(class_subject=cs, request=request)
    messages.success(request, f"{cs.subject} removed from this class.")
    return redirect("academics:class", pk=pk)


@require_perm("academics.manage")
@require_POST
def class_enroll(request, pk):
    cls = _class(request, pk)
    year = current_year(request.school)
    if year is None:
        messages.error(request, "Set the current academic year first.")
        return redirect("academics:class", pk=pk)
    ids = [int(i) for i in request.POST.getlist("students") if i.isdigit()]
    students = Student.objects.filter(school=request.school, pk__in=ids)
    done, errors = 0, []
    for s in students:
        try:
            services.enroll(student=s, school_class=cls, year=year, request=request, reason="Class change")
            done += 1
        except services.AcademicsError as exc:
            errors.append(f"{s.full_name}: {exc}")
    if done:
        messages.success(request, f"{done} student(s) enrolled in {cls.name}.")
    for e in errors:
        messages.error(request, e)
    return redirect("academics:class", pk=pk)


# ---------------------------------------------------------------- subjects

@require_perm("academics.manage")
def subjects(request):
    form = SubjectForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            services.create_subject(school=request.school, name=form.cleaned_data["name"],
                                    code=form.cleaned_data["code"], request=request)
            messages.success(request, "Subject added.")
            return redirect("academics:subjects")
        except services.AcademicsError as exc:
            form.add_error("name", str(exc))
    qs = Subject.objects.filter(school=request.school).annotate(n=Count("class_subjects"))
    return render(request, "academics/subjects.html", {"form": form, "subjects": qs})
