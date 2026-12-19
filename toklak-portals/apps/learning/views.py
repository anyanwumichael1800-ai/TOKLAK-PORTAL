import datetime

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from apps.academics.access import current_term, visible_classes, visible_students
from apps.academics.models import SchoolClass, Subject, Term
from apps.accounts.decorators import require_perm
from apps.core.files import FileRejected
from apps.familylink import access as fam
from apps.students.models import Student

from . import services
from .models import Material, OnlineLesson, SchemeWeek


def _pair(request):
    cls = get_object_or_404(SchoolClass, pk=request.POST.get("school_class") or request.GET.get("class"),
                            school=request.school)
    subj = get_object_or_404(Subject, pk=request.POST.get("subject") or request.GET.get("subject"),
                             school=request.school)
    return cls, subj


@require_perm("academics.view")
def curriculum(request):
    m = request.membership
    terms = Term.objects.filter(school=request.school).select_related("academic_year").order_by(
        "-academic_year__start_date", "-order")
    term = terms.filter(pk=request.GET.get("term") or request.POST.get("term") or 0).first() or current_term(request.school)
    pairs = services.pairs(m)
    sel = None
    if request.GET.get("class") and request.GET.get("subject"):
        sel = _pair(request)
    if request.method == "POST":
        cls, subj = _pair(request)
        if not services.teaches(m, cls, subj) or term is None:
            raise PermissionDenied
        a = request.POST.get("action")
        if a == "save":
            n = 0
            for i in range(1, 15):
                topic = request.POST.get(f"topic{i}", "").strip()
                if topic:
                    SchemeWeek.objects.update_or_create(
                        school=request.school, school_class=cls, subject=subj, term=term, week=i,
                        defaults={"topic": topic[:200], "objectives": request.POST.get(f"obj{i}", "")[:2000],
                                  "resources": request.POST.get(f"res{i}", "")[:300]})
                    n += 1
                else:
                    SchemeWeek.objects.filter(school_class=cls, subject=subj, term=term, week=i,
                                              covered_on__isnull=True).delete()
            messages.success(request, f"Scheme of work saved ({n} weeks).")
        elif a in ("covered", "uncovered"):
            w = get_object_or_404(SchemeWeek, pk=request.POST.get("week"), school_class=cls, subject=subj, term=term)
            w.covered_on, w.covered_by = (timezone.localdate(), request.user) if a == "covered" else (None, None)
            w.save(update_fields=["covered_on", "covered_by", "updated_at"])
        return redirect(f"{request.path}?term={term.pk}&class={cls.pk}&subject={subj.pk}")
    ctx = {"terms": terms, "term": term, "pairs": pairs, "tab": "curriculum"}
    if sel and term:
        cls, subj = sel
        weeks = {w.week: w for w in SchemeWeek.objects.filter(school_class=cls, subject=subj, term=term)}
        ctx.update(cls=cls, subj=subj, can_edit=services.teaches(m, cls, subj),
                   rows=[{"n": i, "w": weeks.get(i)} for i in range(1, 15)])
    elif term:
        classes = list(visible_classes(m).filter(is_active=True).values_list("pk", flat=True))
        cov = services.coverage(request.school, term, classes)
        from apps.academics.models import ClassSubject
        ctx["overview"] = [{"cs": cs, "covered": cov.get((cs.school_class_id, cs.subject_id), (0, 0))[0],
                            "planned": cov.get((cs.school_class_id, cs.subject_id), (0, 0))[1]}
                           for cs in ClassSubject.objects.filter(school=request.school, school_class_id__in=classes)
                           .select_related("school_class", "subject", "teacher")
                           .order_by("school_class__level_order", "school_class__name", "subject__name")]
    return render(request, "learning/curriculum.html", ctx)


@require_perm("academics.view")
def materials(request):
    m = request.membership
    pairs = services.pairs(m)
    if request.method == "POST":
        cls, subj = _pair(request)
        try:
            services.share_material(membership=m, school_class=cls, subject=subj, title=request.POST.get("title", ""),
                                    kind=request.POST.get("kind", "note"),
                                    description=request.POST.get("description", ""),
                                    upload=request.FILES.get("file"), link=request.POST.get("link", ""),
                                    request=request)
            messages.success(request, "Shared with the class.")
        except (services.LearningError, FileRejected) as exc:
            messages.error(request, str(exc))
        return redirect("learning:materials")
    learner = services.learner_classes(request)
    if pairs:
        class_ids = {p.school_class_id for p in pairs}
        items = Material.objects.filter(school=request.school, school_class_id__in=class_ids)
    elif learner:
        items = Material.objects.filter(school=request.school, school_class_id__in=[c.pk for c, _ in learner])
    else:
        raise PermissionDenied
    if request.GET.get("subject"):
        items = items.filter(subject_id=request.GET["subject"])
    return render(request, "learning/materials.html", {
        "tab": "materials", "items": items.select_related("subject", "school_class", "file", "shared_by")[:200],
        "pairs": pairs, "kinds": Material.KINDS, "learner": learner})


@require_perm("academics.view")
def lessons(request):
    m = request.membership
    pairs = services.pairs(m)
    if request.method == "POST":
        if request.POST.get("action") in ("cancel", "recording"):
            les = get_object_or_404(OnlineLesson, pk=request.POST.get("lesson"), school=request.school)
            if not services.teaches(m, les.school_class, les.subject):
                raise PermissionDenied
            if request.POST["action"] == "cancel":
                les.cancelled_at = timezone.now()
            else:
                link = request.POST.get("recording_link", "")
                les.recording_link = link[:500] if link.startswith("https://") else les.recording_link
            les.save()
            return redirect("learning:lessons")
        cls, subj = _pair(request)
        try:
            starts = timezone.make_aware(datetime.datetime.strptime(request.POST.get("starts_at", ""), "%Y-%m-%dT%H:%M"))
            services.schedule_lesson(membership=m, school_class=cls, subject=subj, title=request.POST.get("title", ""),
                                     starts_at=starts, minutes=request.POST.get("minutes") or 40,
                                     join_link=request.POST.get("join_link", "").strip(),
                                     notes=request.POST.get("notes", ""), request=request)
            messages.success(request, "Lesson scheduled. Students and parents have been told.")
        except (services.LearningError, ValueError) as exc:
            messages.error(request, str(exc) if isinstance(exc, services.LearningError) else "Check the date and time.")
        return redirect("learning:lessons")
    learner = services.learner_classes(request)
    if pairs:
        qs = OnlineLesson.objects.filter(school=request.school, school_class_id__in={p.school_class_id for p in pairs})
    elif learner:
        qs = OnlineLesson.objects.filter(school=request.school, school_class_id__in=[c.pk for c, _ in learner])
    else:
        raise PermissionDenied
    now = timezone.now()
    qs = qs.select_related("subject", "school_class", "teacher")
    return render(request, "learning/lessons.html", {
        "tab": "lessons", "pairs": pairs, "now": now,
        "upcoming": qs.filter(starts_at__gte=now - datetime.timedelta(hours=3), cancelled_at__isnull=True),
        "past": qs.filter(starts_at__lt=now - datetime.timedelta(hours=3)).order_by("-starts_at")[:30],
        "default_start": (timezone.localtime() + datetime.timedelta(days=1)).replace(hour=10, minute=0)})


@require_perm("academics.view")
def progress(request, pk=None):
    """A student's progress across terms (staff who can see the student, the student, or a parent)."""
    own = fam.own_student_record(request.user, request.school)
    if pk is None:
        if own:
            s = own
        else:
            link, _ = fam.resolve_active_child(request)
            if link is None or not fam.can_view(link, "results"):
                raise PermissionDenied
            s = link.student
    else:
        s = visible_students(request.membership).filter(pk=pk).first()
        if s is None:
            link = fam.link_for(request.user, request.school, pk)
            if not fam.can_view(link, "results"):
                raise Http404
            s = link.student
    rows = services.progress(s)
    from apps.reports import charts
    chart = charts.line([str(r["term"].name) + " " + r["term"].academic_year.name[-4:] for r in rows],
                        [("Average %", [r["average"] for r in rows]), ("Attendance %", [r["attendance"] for r in rows])],
                        kind="pct", title="Progress over terms", domain=(0, 100)) if rows else ""
    subjects = sorted({k for r in rows for k in r["subjects"]})
    return render(request, "learning/progress.html", {"s": s, "rows": rows, "chart": chart, "subjects": subjects})


@require_perm("academics.view")
def analytics(request):
    m = request.membership
    if not (m.has_perm("academics.manage") or m.has_perm("results.view_all") or m.has_perm("results.approve")):
        raise PermissionDenied
    terms = Term.objects.filter(school=request.school).select_related("academic_year").order_by(
        "-academic_year__start_date", "-order")
    term = terms.filter(pk=request.GET.get("term") or 0).first() or current_term(request.school)
    data = services.analytics(request.school, term, visible_classes(m)) if term else None
    chart = ""
    if data and data["subject_avgs"]:
        from apps.reports import charts
        chart = charts.hbar([k for k, _ in data["subject_avgs"]], [v for _, v in data["subject_avgs"]], kind="pct",
                            title="Average score by subject")
    cov = services.coverage(request.school, term) if term else {}
    covered = sum(v[0] for v in cov.values())
    planned = sum(v[1] for v in cov.values())
    return render(request, "learning/analytics.html", {
        "tab": "analytics", "terms": terms, "term": term, "data": data, "chart": chart,
        "coverage": round(100 * covered / planned) if planned else None})
