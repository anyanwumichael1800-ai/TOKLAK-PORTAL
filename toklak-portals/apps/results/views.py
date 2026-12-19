from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.academics.access import current_term, current_year, visible_classes
from apps.academics.models import AcademicYear, ClassSubject, SchoolClass, Subject, Term
from apps.accounts.decorators import require_perm, school_required
from apps.familylink import access as family_access
from apps.students.models import Student

from . import services
from .models import GradeBand, GradingScheme, ResultSheet


def _term(request):
    t = request.GET.get("term") or request.POST.get("term")
    if t:
        return get_object_or_404(Term.objects.select_related("academic_year"), pk=t, school=request.school)
    return current_term(request.school)


def _is_results_staff(m):
    return any(m.has_perm(p) for p in ("results.enter", "results.manage", "results.approve", "results.view_all"))


# ================================================================ overview

@school_required
def home(request):
    m = request.membership
    if not _is_results_staff(m):
        if family_access.own_student_record(request.user, request.school):
            return redirect("results:mine")
        if family_access.guardian_record(request.user, request.school):
            return redirect("results:child")
        raise PermissionDenied
    term = _term(request)
    terms = Term.objects.filter(school=request.school).select_related("academic_year").order_by(
        "-academic_year__start_date", "order")
    ctx = {"term": term, "terms": terms, "scheme": services.default_scheme(request.school)}
    if term is None:
        return render(request, "results/home.html", ctx)
    sheets = {(s.school_class_id, s.subject_id): s for s in ResultSheet.objects.filter(term=term)}
    mine = ClassSubject.objects.filter(school=request.school, teacher=request.user, school_class__is_active=True) \
        .select_related("school_class", "subject")
    ctx["mine"] = [{"cs": cs, "sheet": sheets.get((cs.school_class_id, cs.subject_id))} for cs in mine]
    ctx["components"] = list(term.components.all())
    if m.has_perm("results.view_all") or m.has_perm("results.approve"):
        grid = []
        for cls in SchoolClass.objects.filter(school=request.school, is_active=True):
            cells = [{"cs": cs, "sheet": sheets.get((cls.pk, cs.subject_id))}
                     for cs in cls.class_subjects.select_related("subject", "teacher")]
            approved = sum(1 for c in cells if c["sheet"] and c["sheet"].status == ResultSheet.APPROVED)
            published = sum(1 for c in cells if c["sheet"] and c["sheet"].status == ResultSheet.PUBLISHED)
            grid.append({"cls": cls, "cells": cells, "approved": approved, "published": published})
        ctx["grid"] = grid
        ctx["queue"] = ResultSheet.objects.filter(term=term, status=ResultSheet.SUBMITTED).select_related(
            "school_class", "subject")
    ctx["led"] = SchoolClass.objects.filter(school=request.school, class_teacher=request.user, is_active=True)
    return render(request, "results/home.html", ctx)


# ================================================================ setup

@require_perm("results.manage")
def setup(request):
    school = request.school
    term = _term(request)
    if request.method == "POST":
        a = request.POST.get("action")
        try:
            if a == "template":
                key = request.POST.get("template")
                if key not in services.TEMPLATES:
                    raise services.ResultsError("Choose a template.")
                name, bands = services.TEMPLATES[key]
                services.create_scheme(school=school, name=name, bands=bands, request=request)
                messages.success(request, f"“{name}” created. Adjust any grade below.")
            elif a == "add_band":
                scheme = get_object_or_404(GradingScheme, pk=request.POST.get("scheme"), school=school)
                try:
                    low = Decimal(request.POST.get("min_score", ""))
                except InvalidOperation as exc:
                    raise services.ResultsError("Enter the starting percentage as a number.") from exc
                services.add_band(scheme=scheme, grade=request.POST.get("grade", ""), min_score=low,
                                  remark=request.POST.get("remark", ""), request=request)
            elif a == "remove_band":
                services.remove_band(band=get_object_or_404(GradeBand, pk=request.POST.get("band"), school=school),
                                     request=request)
            elif a == "default":
                services.set_default_scheme(scheme=get_object_or_404(GradingScheme, pk=request.POST.get("scheme"),
                                                                     school=school), request=request)
            elif a == "positions":
                scheme = get_object_or_404(GradingScheme, pk=request.POST.get("scheme"), school=school)
                scheme.show_positions = request.POST.get("value") == "1"
                scheme.save(update_fields=["show_positions", "updated_at"])
            elif a == "add_component" and term:
                try:
                    mx = Decimal(request.POST.get("max_score", ""))
                except InvalidOperation as exc:
                    raise services.ResultsError("Enter the maximum score as a number.") from exc
                if mx <= 0:
                    raise services.ResultsError("Maximum score must be more than 0.")
                services.add_component(term=term, name=request.POST.get("name", "").strip() or "Component",
                                       max_score=mx, request=request)
            elif a == "remove_component" and term:
                services.remove_component(component=get_object_or_404(term.components, pk=request.POST.get("component")),
                                          request=request)
            elif a == "copy_components" and term:
                src = get_object_or_404(Term, pk=request.POST.get("from_term"), school=school)
                services.copy_components(from_term=src, to_term=term, request=request)
                messages.success(request, f"Copied from {src}.")
        except services.ResultsError as exc:
            messages.error(request, str(exc))
        return redirect(f"{request.path}?term={term.pk}" if term else request.path)
    comps = list(term.components.all()) if term else []
    from .models import RatingItem
    return render(request, "results/setup.html", {
        "rating_items": RatingItem.objects.filter(school=school),
        "rating_categories": RatingItem.CATEGORY_CHOICES,
        "term": term, "terms": Term.objects.filter(school=school).select_related("academic_year"),
        "schemes": GradingScheme.objects.filter(school=school).prefetch_related("bands"),
        "templates": [(k, v[0]) for k, v in services.TEMPLATES.items()],
        "components": comps, "component_total": sum(c.max_score for c in comps),
    })


# ================================================================ score sheet

@school_required
def sheet(request, class_id, subject_id):
    m = request.membership
    term = _term(request)
    if term is None:
        messages.error(request, "Set a current term first.")
        return redirect("results:home")
    cls = get_object_or_404(SchoolClass, pk=class_id, school=request.school)
    subj = get_object_or_404(Subject, pk=subject_id, school=request.school)
    try:
        sh = services.get_sheet(school_class=cls, subject=subj, term=term)
    except services.ResultsError as exc:
        raise Http404 from exc
    if not services.can_view_sheet(m, sh):
        raise PermissionDenied
    can_edit = services.can_enter(m, sh) and sh.is_editable
    if request.method == "POST":
        a = request.POST.get("action")
        from apps.core.offline import is_offline_send, reply
        if is_offline_send(request) and a in ("save", "submit") and not can_edit:
            return reply(False, f"{subj.name} {cls.name}: this sheet can't be edited any more "
                                "(it was submitted or approved, or you no longer teach it).")
        try:
            if a in ("save", "submit") and can_edit:
                entries = {}
                for key, raw in request.POST.items():
                    if key.startswith("sc_"):
                        _, sid, cid = key.split("_")
                        entries[(int(sid), int(cid))] = raw
                changed = services.save_scores(membership=m, sheet=sh, entries=entries, request=request)
                if a == "submit":
                    services.submit(membership=m, sheet=sh, request=request)
                    messages.success(request, "Submitted for approval. You can't edit it unless it's returned.")
                else:
                    messages.success(request, f"Saved ({changed} change{'s' if changed != 1 else ''}).")
            elif a == "approve":
                services.approve(membership=m, sheet=sh, note=request.POST.get("note", ""), request=request)
                messages.success(request, "Approved. Publish the class's results when all subjects are approved.")
            elif a == "return":
                services.return_for_changes(membership=m, sheet=sh, note=request.POST.get("note", ""), request=request)
                messages.success(request, "Sent back to the teacher.")
            else:
                raise PermissionDenied
        except services.ResultsError as exc:
            messages.error(request, str(exc))
            if is_offline_send(request):
                return reply(False, f"{subj.name} {cls.name}: {exc}")
        except ValueError as exc:
            raise Http404 from exc
        if is_offline_send(request):
            return reply(True, "Saved", f"{request.path}?term={term.pk}")
        return redirect(f"{request.path}?term={term.pk}")
    sh.refresh_from_db()
    return render(request, "results/sheet.html", {
        "sheet": sh, "term": term, "table": services.sheet_table(sh),
        "can_edit": services.can_enter(m, sh) and sh.is_editable,
        "can_approve": m.has_perm("results.approve"),
        "events": sh.events.select_related("by")[:20],
    })


# ================================================================ class reports & publishing

@school_required
def class_reports(request, class_id):
    m = request.membership
    term = _term(request)
    cls = get_object_or_404(SchoolClass, pk=class_id, school=request.school)
    if not (m.has_perm("results.view_all") or m.has_perm("results.approve") or cls.class_teacher_id == m.user_id):
        raise PermissionDenied
    if term is None:
        raise Http404
    if request.method == "POST" and request.POST.get("action") == "publish":
        try:
            n = services.publish_class(membership=m, school_class=cls, term=term, request=request)
            messages.success(request, f"Published {n} subject result(s). Parents and students can now see them.")
        except services.ResultsError as exc:
            messages.error(request, str(exc))
        return redirect(f"{request.path}?term={term.pk}")
    scheme = services.default_scheme(request.school)
    averages = services.class_averages(cls, term, published_only=False, scheme=scheme)
    ranks = services._rank(averages)
    from apps.academics.models import Enrollment
    students = [e.student for e in Enrollment.objects.filter(school_class=cls, academic_year=term.academic_year,
                                                              status=Enrollment.ACTIVE).select_related("student")]
    rows = sorted([{"s": s, "avg": averages.get(s.pk), "pos": ranks.get(s.pk),
                    "grade": scheme.grade_for(averages[s.pk]) if scheme and s.pk in averages else None}
                   for s in students], key=lambda r: (r["pos"] or 10**6, r["s"].last_name))
    sheets = ResultSheet.objects.filter(school_class=cls, term=term).select_related("subject")
    return render(request, "results/class_reports.html", {
        "cls": cls, "term": term, "rows": rows, "sheets": sheets,
        "can_publish": m.has_perm("results.approve"),
        "approved": sum(1 for s in sheets if s.status == ResultSheet.APPROVED),
        "show_positions": scheme.show_positions if scheme else False,
    })


@school_required
def report_card(request, student_id):
    m = request.membership
    term = _term(request)
    if term is None:
        raise Http404
    student = get_object_or_404(Student, pk=student_id, school=request.school)
    cls = services.class_for_term(student, term)
    allowed = m.has_perm("results.view_all") or m.has_perm("results.approve") or (
        cls is not None and cls.class_teacher_id == m.user_id)
    if not allowed:
        raise PermissionDenied
    if request.method == "POST":
        field = request.POST.get("field")
        ok = (field == "class_teacher_comment" and (cls and cls.class_teacher_id == m.user_id
                                                     or m.has_perm("results.manage"))) or \
             (field == "principal_comment" and m.has_perm("results.approve"))
        if not ok:
            raise PermissionDenied
        services.save_comment(student=student, term=term, field=field, text=request.POST.get("text", ""),
                              request=request)
        messages.success(request, "Comment saved.")
        return redirect(f"{request.path}?term={term.pk}")
    card = services.report_card(student, term, published_only=False)
    return render(request, "results/report_card.html", {
        "card": card, "staff_view": True,
        "can_ct_comment": bool(cls and cls.class_teacher_id == m.user_id) or m.has_perm("results.manage"),
        "can_p_comment": m.has_perm("results.approve"),
    })


# ================================================================ parent & student views

def _terms_with_published(student):
    ids = ResultSheet.objects.filter(status=ResultSheet.PUBLISHED, scores__student=student).values_list(
        "term_id", flat=True).distinct()
    return Term.objects.filter(pk__in=ids).select_related("academic_year").order_by("-academic_year__start_date",
                                                                                     "-order")


def _published_card(request, student, template_extra):
    terms = _terms_with_published(student)
    term = terms.filter(pk=request.GET.get("term") or 0).first() or terms.first()
    card = services.report_card(student, term, published_only=True) if term else None
    return render(request, "results/report_card.html", {"card": card, "staff_view": False, "terms": terms,
                                                        "term": term, **template_extra})


@school_required
def mine(request):
    student = family_access.own_student_record(request.user, request.school)
    if student is None:
        raise PermissionDenied
    return _published_card(request, student, {"portal": "student"})


@school_required
def child(request):
    link, _links = family_access.resolve_active_child(request)
    if link is None:
        return redirect("familylink:portal")
    if not family_access.can_view(link, "results"):
        messages.info(request, "The school hasn't shared results for this child with you.")
        return redirect("familylink:portal")
    return _published_card(request, link.student, {"portal": "parent", "child": link.student})


# ================================================================ promotion

@require_perm("academics.manage")
def promotion(request):
    school = request.school
    years = AcademicYear.objects.filter(school=school).order_by("start_date")
    from_year = years.filter(pk=request.GET.get("from") or request.POST.get("from") or 0).first() \
        or current_year(school)
    later = [y for y in years if from_year and y.start_date > from_year.start_date]
    to_year = next((y for y in later if str(y.pk) == (request.GET.get("to") or request.POST.get("to") or "")),
                   later[0] if later else None)
    classes = list(visible_classes(request.membership).filter(is_active=True))
    if request.method == "POST" and from_year and to_year:
        mapping = {}
        for c in classes:
            v = request.POST.get(f"to_{c.pk}", "skip")
            if v == "graduate":
                mapping[c.pk] = "graduate"
            elif v.isdigit():
                mapping[c.pk] = get_object_or_404(SchoolClass, pk=int(v), school=school)
        repeaters = [int(x) for x in request.POST.getlist("repeat") if x.isdigit()]
        try:
            counts = services.promote(membership=request.membership, from_year=from_year, to_year=to_year,
                                      mapping=mapping, repeaters=repeaters, request=request)
            messages.success(request, "Done: " + ", ".join(f"{v} {k}" for k, v in counts.items()) +
                             f". Make {to_year.name} the current year when the new session starts.")
            return redirect("academics:home")
        except services.ResultsError as exc:
            messages.error(request, str(exc))
    from apps.academics.models import Enrollment
    rows = []
    if from_year:
        for c in classes:
            ens = Enrollment.objects.filter(school_class=c, academic_year=from_year, status=Enrollment.ACTIVE) \
                .select_related("student")
            nxt = next((x for x in classes if x.level_order > c.level_order), None)
            rows.append({"cls": c, "students": [e.student for e in ens], "suggest": nxt})
    return render(request, "results/promotion.html", {
        "years": years, "from_year": from_year, "to_year": to_year, "later": later, "rows": rows,
        "classes": classes,
    })


# ================================================================ character ratings

@school_required
def ratings(request, class_id):
    from .models import Rating, RatingItem
    m = request.membership
    term = _term(request)
    cls = get_object_or_404(SchoolClass, pk=class_id, school=request.school)
    if term is None:
        raise Http404
    if not services.can_rate(m, cls):
        raise PermissionDenied
    items = list(RatingItem.objects.filter(school=request.school, is_active=True))
    if request.method == "POST":
        values = {}
        for key, raw in request.POST.items():
            if key.startswith("r_"):
                _, sid, iid = key.split("_")
                values[(int(sid), int(iid))] = raw
        try:
            n = services.save_ratings(membership=m, school_class=cls, term=term, values=values, request=request)
            messages.success(request, f"Saved ({n} change{'s' if n != 1 else ''}).")
        except services.ResultsError as exc:
            messages.error(request, str(exc))
        return redirect(f"{request.path}?term={term.pk}")
    from apps.academics.models import Enrollment
    students = [e.student for e in Enrollment.objects.filter(school_class=cls, academic_year=term.academic_year,
                                                              status=Enrollment.ACTIVE).select_related("student")
                .order_by("student__last_name", "student__first_name")]
    existing = {(r.student_id, r.item_id): r.value for r in Rating.objects.filter(term=term, student__in=students)}
    rows = [{"s": s, "cells": [(it, existing.get((s.pk, it.pk))) for it in items]} for s in students]
    return render(request, "results/ratings.html", {"cls": cls, "term": term, "items": items, "rows": rows,
                                                     "scale": Rating.SCALE})


@require_perm("results.manage")
@require_POST
def rating_items(request):
    from .models import RatingItem
    a = request.POST.get("action")
    if a == "standard":
        n = services.add_standard_rating_items(school=request.school, request=request)
        messages.success(request, f"Added {n} standard item(s).")
    elif a == "add":
        name = request.POST.get("name", "").strip()[:60]
        cat = request.POST.get("category")
        if name and cat in dict(RatingItem.CATEGORY_CHOICES):
            RatingItem.objects.get_or_create(school=request.school, name=name,
                                             defaults={"category": cat, "order": 99})
    elif a == "toggle":
        it = get_object_or_404(RatingItem, pk=request.POST.get("item"), school=request.school)
        it.is_active = not it.is_active
        it.save(update_fields=["is_active", "updated_at"])
    return redirect("results:setup")


# ================================================================ bulk printing

@school_required
def class_print(request, class_id):
    m = request.membership
    term = _term(request)
    cls = get_object_or_404(SchoolClass, pk=class_id, school=request.school)
    if term is None:
        raise Http404
    if not (m.has_perm("results.view_all") or m.has_perm("results.approve") or cls.class_teacher_id == m.user_id):
        raise PermissionDenied
    published_only = request.GET.get("all") != "1"
    from apps.academics.models import Enrollment
    students = [e.student for e in Enrollment.objects.filter(school_class=cls, academic_year=term.academic_year,
                                                              status=Enrollment.ACTIVE).select_related("student")
                .order_by("student__last_name", "student__first_name")]
    cards = [services.report_card(s, term, published_only=published_only) for s in students]
    return render(request, "results/class_print.html", {"cls": cls, "term": term, "cards": cards,
                                                         "published_only": published_only,
                                                         # staff_view shows the "not published" notice on check copies
                                                         "staff_view": not published_only})



# ================================================================ PDF report cards

def _pdf_response(data, filename):
    from django.http import HttpResponse
    resp = HttpResponse(data, content_type="application/pdf")
    resp["Content-Disposition"] = f'inline; filename="{filename}"'
    resp["Cache-Control"] = "private, no-store"
    return resp


@school_required
def report_card_pdf(request, student_id):
    """Staff: draft or final card. Parents (results shared) and the student: published results only."""
    from .pdf import render_cards
    m = request.membership
    student = get_object_or_404(Student, pk=student_id, school=request.school)
    term = _term(request)
    staff = False
    if term is not None:
        cls = services.class_for_term(student, term)
        staff = m.has_perm("results.view_all") or m.has_perm("results.approve") or (
            cls is not None and cls.class_teacher_id == m.user_id)
    if not staff:
        own = family_access.own_student_record(request.user, request.school)
        link = family_access.link_for(request.user, request.school, student.pk)
        if not ((own and own.pk == student.pk) or family_access.can_view(link, "results")):
            raise Http404
        terms = _terms_with_published(student)
        term = terms.filter(pk=request.GET.get("term") or 0).first() or terms.first()
        if term is None:
            raise Http404
    card = services.report_card(student, term, published_only=not staff)
    name = f"report-card-{student.admission_number}-{term.name}".replace("/", "-").replace(" ", "-")
    return _pdf_response(render_cards([card], request.school), f"{name}.pdf")


@school_required
def class_reports_pdf(request, class_id):
    from apps.academics.models import Enrollment

    from .pdf import render_cards
    m = request.membership
    term = _term(request)
    cls = get_object_or_404(SchoolClass, pk=class_id, school=request.school)
    if term is None:
        raise Http404
    if not (m.has_perm("results.view_all") or m.has_perm("results.approve") or cls.class_teacher_id == m.user_id):
        raise PermissionDenied
    published_only = request.GET.get("all") != "1"
    students = [e.student for e in Enrollment.objects.filter(school_class=cls, academic_year=term.academic_year,
                                                              status=Enrollment.ACTIVE).select_related("student")
                .order_by("student__last_name", "student__first_name")]
    cards = [services.report_card(s, term, published_only=published_only) for s in students]
    return _pdf_response(render_cards(cards, request.school),
                         f"report-cards-{cls.name}-{term.name}.pdf".replace(" ", "-").replace("/", "-"))
