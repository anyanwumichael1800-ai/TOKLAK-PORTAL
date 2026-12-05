"""Grading setup, score entry, the approval workflow, report cards and promotion.
Every state change is audited; workflow steps are also kept on the sheet."""
from decimal import Decimal, InvalidOperation

from django.db import IntegrityError, transaction

from apps.academics.models import ClassSubject, Enrollment, SchoolClass
from apps.core import audit
from apps.notifications.services import members_with_perm
from apps.students.models import Student

from .models import AssessmentComponent, GradeBand, GradingScheme, ResultSheet, ResultSheetEvent, Score


class ResultsError(Exception):
    """A rule was broken. Message is safe to show."""


def _notify(users, sheet, title, url_name, body=""):
    from django.urls import reverse

    from apps.notifications.services import notify
    url = reverse(url_name, args=[sheet.school_class_id, sheet.subject_id]) + f"?term={sheet.term_id}"
    notify([u for u in users if u is not None], school=sheet.school, category="results", title=title, body=body,
           url=url)


def _notify_published(school_class, term, sheets):
    from django.urls import reverse

    from apps.notifications.services import guardian_users, notify
    students = [e.student for e in Enrollment.objects.filter(school_class=school_class, academic_year=term.academic_year,
                                                              status=Enrollment.ACTIVE).select_related("student")]
    subjects = ", ".join(sorted(s.subject.name for s in sheets))
    for st in students:  # one notice per child, linking straight to that child's PDF report card
        pdf = reverse("results:report_card_pdf", args=[st.pk]) + f"?term={term.pk}"
        notify(guardian_users([st], "results"), school=school_class.school, category="results",
               title=f"{st.first_name}'s {term.name} results are out",
               body=f"New results for {school_class.name}: {subjects}. The report card PDF is ready to download.",
               url=pdf)
        if st.user_id:
            notify([st.user], school=school_class.school, category="results", title=f"{term.name} results published",
                   body=f"Your new results: {subjects}. Your report card PDF is ready.", url=pdf)


# ================================================================ grading schemes

WAEC_STYLE = [("A1", 75, "Excellent"), ("B2", 70, "Very good"), ("B3", 65, "Good"), ("C4", 60, "Credit"),
              ("C5", 55, "Credit"), ("C6", 50, "Credit"), ("D7", 45, "Pass"), ("E8", 40, "Pass"), ("F9", 0, "Fail")]
SIMPLE_AF = [("A", 70, "Excellent"), ("B", 60, "Very good"), ("C", 50, "Good"), ("D", 45, "Fair"),
             ("E", 40, "Pass"), ("F", 0, "Fail")]
TEMPLATES = {"waec": ("WAEC-style (A1–F9)", WAEC_STYLE), "af": ("Simple A–F", SIMPLE_AF)}


def default_scheme(school):
    return GradingScheme.objects.filter(school=school, is_default=True).first()


@transaction.atomic
def create_scheme(*, school, name, bands, make_default=True, request=None):
    if not bands:
        raise ResultsError("Add at least one grade.")
    mins = [Decimal(str(b[1])) for b in bands]
    if Decimal(0) not in mins:
        raise ResultsError("One grade must start at 0% so every score gets a grade.")
    if len(set(mins)) != len(mins) or len({b[0] for b in bands}) != len(bands):
        raise ResultsError("Each grade needs a unique name and a unique starting percentage.")
    try:
        with transaction.atomic():
            scheme = GradingScheme.objects.create(school=school, name=name.strip())
    except IntegrityError as exc:
        raise ResultsError("A grading scheme with that name already exists.") from exc
    for grade, low, remark in bands:
        GradeBand.objects.create(school=school, scheme=scheme, grade=grade.strip(), min_score=Decimal(str(low)),
                                 remark=remark.strip())
    if make_default or not default_scheme(school):
        set_default_scheme(scheme=scheme, request=request)
    audit.record("results.scheme_created", request=request, school=school, target=scheme,
                 summary=f"Grading scheme '{scheme.name}' with {len(bands)} grades")
    return scheme


@transaction.atomic
def set_default_scheme(*, scheme, request=None):
    GradingScheme.objects.filter(school=scheme.school, is_default=True).exclude(pk=scheme.pk).update(is_default=False)
    scheme.is_default = True
    scheme.save(update_fields=["is_default", "updated_at"])


@transaction.atomic
def add_band(*, scheme, grade, min_score, remark="", request=None):
    if scheme.bands.filter(grade__iexact=grade.strip()).exists() or scheme.bands.filter(min_score=min_score).exists():
        raise ResultsError("That grade or starting percentage is already used in this scheme.")
    if not (0 <= min_score <= 100):
        raise ResultsError("Starting percentage must be between 0 and 100.")
    b = GradeBand.objects.create(school=scheme.school, scheme=scheme, grade=grade.strip(), min_score=min_score,
                                 remark=remark.strip())
    audit.record("results.band_added", request=request, school=scheme.school, target=scheme,
                 summary=f"{scheme.name}: added {b}")
    return b


@transaction.atomic
def remove_band(*, band, request=None):
    if band.min_score == 0:
        raise ResultsError("The 0% grade can't be removed: every score needs a grade.")
    audit.record("results.band_removed", request=request, school=band.school, target=band.scheme,
                 summary=f"{band.scheme.name}: removed {band}")
    band.delete()


# ================================================================ components

@transaction.atomic
def add_component(*, term, name, max_score, order=None, request=None):
    if ResultSheet.objects.filter(term=term).exclude(status__in=ResultSheet.EDITABLE).exists():
        raise ResultsError("Results for this term are already submitted; components can't change now.")
    order = order or (term.components.count() + 1)
    try:
        with transaction.atomic():
            c = AssessmentComponent.objects.create(school=term.school, term=term, name=name.strip(),
                                                   max_score=max_score, order=order)
    except IntegrityError as exc:
        raise ResultsError("That component already exists for this term.") from exc
    audit.record("results.component_added", request=request, school=term.school, target=term,
                 summary=f"{term}: added {c}")
    return c


@transaction.atomic
def remove_component(*, component, request=None):
    if component.scores.exists():
        raise ResultsError("Scores have been entered for this component; it can't be removed.")
    audit.record("results.component_removed", request=request, school=component.school, target=component.term,
                 summary=f"{component.term}: removed {component}")
    component.delete()


@transaction.atomic
def copy_components(*, from_term, to_term, request=None):
    if to_term.components.exists():
        raise ResultsError(f"{to_term.name} already has components.")
    for c in from_term.components.all():
        AssessmentComponent.objects.create(school=to_term.school, term=to_term, name=c.name, max_score=c.max_score,
                                           order=c.order)
    audit.record("results.components_copied", request=request, school=to_term.school, target=to_term,
                 summary=f"Copied components from {from_term} to {to_term}")


# ================================================================ sheets & permissions

def teaches(user, school_class, subject):
    return ClassSubject.objects.filter(school_class=school_class, subject=subject, teacher=user).exists()


def can_enter(membership, sheet):
    if sheet.school_id != membership.school_id:
        return False
    if membership.has_perm("results.manage"):
        return True
    return membership.has_perm("results.enter") and teaches(membership.user, sheet.school_class, sheet.subject)


def can_view_sheet(membership, sheet):
    return (sheet.school_id == membership.school_id
            and (membership.has_perm("results.view_all") or membership.has_perm("results.approve")
                 or can_enter(membership, sheet)
                 or sheet.school_class.class_teacher_id == membership.user_id))


def get_sheet(*, school_class, subject, term):
    if not (school_class.school_id == subject.school_id == term.school_id):
        raise ResultsError("Class, subject and term must belong to the same school.")
    if not ClassSubject.objects.filter(school_class=school_class, subject=subject).exists():
        raise ResultsError(f"{subject} isn't assigned to {school_class}.")
    sheet, _ = ResultSheet.objects.get_or_create(school=school_class.school, school_class=school_class,
                                                 subject=subject, term=term)
    return sheet


def roster_for(sheet):
    return [e.student for e in Enrollment.objects.filter(
        school_class=sheet.school_class, academic_year=sheet.term.academic_year, status=Enrollment.ACTIVE,
    ).select_related("student").order_by("student__last_name", "student__first_name")]


def _event(sheet, action, user, note=""):
    ResultSheetEvent.objects.create(school=sheet.school, sheet=sheet, action=action, by=user, note=note[:255])


def _parse(value):
    if value is None or str(value).strip() == "":
        return None
    try:
        return Decimal(str(value).strip())
    except InvalidOperation as exc:
        raise ResultsError(f"“{value}” is not a number.") from exc


@transaction.atomic
def save_scores(*, membership, sheet, entries, request=None):
    """entries: {(student_id, component_id): raw value or ""}. Blank removes a score."""
    sheet = ResultSheet.objects.select_for_update().get(pk=sheet.pk)
    if not can_enter(membership, sheet):
        raise ResultsError("You can't enter scores for this subject.")
    if not sheet.is_editable:
        raise ResultsError(f"This sheet is {sheet.get_status_display().lower()}; it can't be edited now.")
    students = {s.pk for s in roster_for(sheet)}
    comps = {c.pk: c for c in sheet.term.components.all()}
    existing = {(sc.student_id, sc.component_id): sc for sc in sheet.scores.all()}
    errors, changed = [], 0
    for (sid, cid), raw in entries.items():
        if sid not in students or cid not in comps:
            raise ResultsError("Scores can only be entered for students on this class roster and this term's components.")
        try:
            value = _parse(raw)
        except ResultsError as exc:
            errors.append(str(exc))
            continue
        comp = comps[cid]
        if value is not None and not (0 <= value <= comp.max_score):
            errors.append(f"{comp.name} must be between 0 and {comp.max_score:g} (got {value:g}).")
            continue
        cur = existing.get((sid, cid))
        if value is None:
            if cur is not None:
                cur.delete()
                changed += 1
        elif cur is None:
            Score.objects.create(school=sheet.school, sheet=sheet, student_id=sid, component=comp, value=value)
            changed += 1
        elif cur.value != value:
            cur.value = value
            cur.save(update_fields=["value", "updated_at"])
            changed += 1
    if errors:
        raise ResultsError(" ".join(dict.fromkeys(errors)))  # unique, ordered; whole save rolled back
    if changed:
        audit.record("results.scores_saved", request=request, school=sheet.school, target=sheet,
                     summary=f"{sheet}: {changed} score(s) changed")
    return changed


def missing_scores(sheet):
    comps = list(sheet.term.components.values_list("pk", flat=True))
    have = set(sheet.scores.values_list("student_id", "component_id"))
    return [(s, c) for s in roster_for(sheet) for c in comps if (s.pk, c) not in have]


@transaction.atomic
def submit(*, membership, sheet, request=None):
    sheet = ResultSheet.objects.select_for_update().get(pk=sheet.pk)
    if not can_enter(membership, sheet):
        raise ResultsError("You can't submit this sheet.")
    if not sheet.is_editable:
        raise ResultsError("This sheet has already been submitted.")
    if not sheet.term.components.exists():
        raise ResultsError("This term has no assessment components yet.")
    if not roster_for(sheet):
        raise ResultsError("No students are enrolled in this class.")
    missing = missing_scores(sheet)
    if missing:
        names = sorted({s.full_name for s, _ in missing})
        raise ResultsError(f"{len(missing)} score(s) missing for: {', '.join(names[:5])}"
                           + (" …" if len(names) > 5 else "") + ". Enter 0 where a student scored nothing.")
    sheet.status = ResultSheet.SUBMITTED
    sheet.save(update_fields=["status", "updated_at"])
    _event(sheet, "submitted", membership.user)
    _notify(members_with_perm(sheet.school, "results.approve"), sheet,
            f"{sheet.subject} · {sheet.school_class} submitted for approval", "results:sheet")
    audit.record("results.submitted", request=request, school=sheet.school, target=sheet, summary=f"Submitted {sheet}")


def _require_approver(membership, sheet):
    if sheet.school_id != membership.school_id or not membership.has_perm("results.approve"):
        raise ResultsError("You don't have permission to approve results.")


@transaction.atomic
def approve(*, membership, sheet, note="", request=None):
    sheet = ResultSheet.objects.select_for_update().get(pk=sheet.pk)
    _require_approver(membership, sheet)
    if sheet.status != ResultSheet.SUBMITTED:
        raise ResultsError("Only submitted sheets can be approved.")
    sheet.status = ResultSheet.APPROVED
    sheet.save(update_fields=["status", "updated_at"])
    _event(sheet, "approved", membership.user, note)
    audit.record("results.approved", request=request, school=sheet.school, target=sheet, summary=f"Approved {sheet}")


@transaction.atomic
def return_for_changes(*, membership, sheet, note, request=None):
    """Send back to the teacher. Also used to reopen a published sheet, which
    immediately hides it from parents and students."""
    sheet = ResultSheet.objects.select_for_update().get(pk=sheet.pk)
    _require_approver(membership, sheet)
    if not note.strip():
        raise ResultsError("Say what needs changing.")
    if sheet.status not in (ResultSheet.SUBMITTED, ResultSheet.APPROVED, ResultSheet.PUBLISHED):
        raise ResultsError("This sheet isn't waiting for approval.")
    was = sheet.status
    sheet.status = ResultSheet.RETURNED
    sheet.save(update_fields=["status", "updated_at"])
    action = "reopened" if was == ResultSheet.PUBLISHED else "returned"
    _event(sheet, action, membership.user, note)
    teachers = [cs.teacher for cs in ClassSubject.objects.filter(school_class=sheet.school_class,
                                                                 subject=sheet.subject).select_related("teacher")
                if cs.teacher]
    _notify(teachers, sheet, f"{sheet.subject} · {sheet.school_class} was {action} for changes", "results:sheet",
            body=note)
    audit.record(f"results.{action}", request=request, school=sheet.school, target=sheet,
                 summary=f"{action.capitalize()} {sheet}: {note[:120]}")


@transaction.atomic
def publish_class(*, membership, school_class, term, request=None):
    if school_class.school_id != membership.school_id or not membership.has_perm("results.approve"):
        raise ResultsError("You don't have permission to publish results.")
    sheets = list(ResultSheet.objects.select_for_update().filter(school_class=school_class, term=term,
                                                                 status=ResultSheet.APPROVED))
    if not sheets:
        raise ResultsError("There are no approved sheets to publish for this class.")
    for sh in sheets:
        sh.status = ResultSheet.PUBLISHED
        sh.save(update_fields=["status", "updated_at"])
        _event(sh, "published", membership.user)
    _notify_published(school_class, term, sheets)
    audit.record("results.published", request=request, school=school_class.school, target=school_class,
                 summary=f"Published {len(sheets)} subject result(s) for {school_class}, {term}")
    return len(sheets)


# ================================================================ calculations

def _rank(values):
    """{key: value} → {key: position}, ties share a position (1, 1, 3)."""
    ordered = sorted(values.items(), key=lambda kv: kv[1], reverse=True)
    pos, out = 0, {}
    for i, (k, v) in enumerate(ordered):
        if i == 0 or v != ordered[i - 1][1]:
            pos = i + 1
        out[k] = pos
    return out


def sheet_table(sheet, scheme=None):
    """Rows for every student on the roster: scores, total, %, grade, position."""
    scheme = scheme or default_scheme(sheet.school)
    comps = list(sheet.term.components.all())
    max_total = sum(c.max_score for c in comps) or Decimal(1)
    scores = {(s.student_id, s.component_id): s.value for s in sheet.scores.all()}
    rows = []
    for st in roster_for(sheet):
        vals = [scores.get((st.pk, c.pk)) for c in comps]
        complete = all(v is not None for v in vals)
        total = sum((v for v in vals if v is not None), Decimal(0))
        pct = (total / max_total * 100).quantize(Decimal("0.1")) if complete else None
        band = scheme.grade_for(pct) if (scheme and pct is not None) else None
        rows.append({"student": st, "values": vals, "cells": list(zip(comps, vals)), "total": total,
                     "percent": pct, "complete": complete,
                     "grade": band.grade if band else "", "remark": band.remark if band else ""})
    ranks = _rank({r["student"].pk: r["percent"] for r in rows if r["percent"] is not None})
    pcts = [r["percent"] for r in rows if r["percent"] is not None]
    for r in rows:
        r["position"] = ranks.get(r["student"].pk)
    avg = (sum(pcts) / len(pcts)).quantize(Decimal("0.1")) if pcts else None
    return {"components": comps, "rows": rows, "max_total": max_total, "average": avg, "count": len(pcts)}


def class_for_term(student, term):
    e = (Enrollment.objects.filter(student=student, academic_year=term.academic_year)
         .order_by("status", "-started_on").select_related("school_class").first())  # "active" sorts before "ended"
    return e.school_class if e else None


def report_card(student, term, *, published_only):
    """Everything a report card shows. Parents/students: published_only=True."""
    from apps.attendance.services import student_summary

    from .models import ReportComment

    scheme = default_scheme(student.school)
    cls = class_for_term(student, term)
    sheets = ResultSheet.objects.filter(school_class=cls, term=term).select_related("subject") if cls else []
    if published_only:
        sheets = [s for s in sheets if s.status == ResultSheet.PUBLISHED]
    subjects, pct_list = [], []
    for sh in sheets:
        table = sheet_table(sh, scheme)
        row = next((r for r in table["rows"] if r["student"].pk == student.pk), None)
        if row is None:
            continue
        subjects.append({"sheet": sh, "subject": sh.subject, "components": table["components"], **row,
                         "class_average": table["average"], "of": table["count"]})
        if row["percent"] is not None:
            pct_list.append(row["percent"])
    average = (sum(pct_list) / len(pct_list)).quantize(Decimal("0.1")) if pct_list else None
    overall = scheme.grade_for(average) if (scheme and average is not None) else None
    position = class_size = None
    if scheme and scheme.show_positions and cls and average is not None:
        averages = class_averages(cls, term, published_only=published_only, scheme=scheme)
        position = _rank(averages).get(student.pk)
        class_size = len(averages)
    comment = ReportComment.objects.filter(student=student, term=term).first()
    return {"student": student, "term": term, "school_class": cls, "scheme": scheme, "subjects": subjects,
            "average": average, "overall": overall, "position": position, "class_size": class_size,
            "attendance": student_summary(student, term), "comment": comment,
            "unpublished": sum(1 for s in subjects if s["sheet"].status != ResultSheet.PUBLISHED),
            "ratings": ratings_for(student, term)}


def class_averages(school_class, term, *, published_only, scheme=None):
    sheets = ResultSheet.objects.filter(school_class=school_class, term=term)
    if published_only:
        sheets = sheets.filter(status=ResultSheet.PUBLISHED)
    per_student = {}
    for sh in sheets:
        for r in sheet_table(sh, scheme)["rows"]:
            if r["percent"] is not None:
                per_student.setdefault(r["student"].pk, []).append(r["percent"])
    return {sid: sum(v) / len(v) for sid, v in per_student.items()}


@transaction.atomic
def save_comment(*, student, term, field, text, request=None):
    from .models import ReportComment
    if field not in ("class_teacher_comment", "principal_comment"):
        raise ResultsError("Unknown comment.")
    c, _ = ReportComment.objects.get_or_create(school=student.school, student=student, term=term)
    setattr(c, field, text.strip()[:300])
    c.save(update_fields=[field, "updated_at"])
    audit.record("results.comment_saved", request=request, school=student.school, target=student,
                 summary=f"{field.replace('_', ' ').capitalize()} for {student.full_name}, {term}")


# ================================================================ promotion

@transaction.atomic
def promote(*, membership, from_year, to_year, mapping, repeaters=(), request=None):
    """mapping: {source_class_id: target SchoolClass | "graduate" | "skip"}.
    Repeaters stay in their current class name for the new year.
    Students already enrolled in `to_year` are left alone (safe to re-run)."""
    from apps.academics.services import enroll
    from apps.students.services import set_status

    if not membership.has_perm("academics.manage"):
        raise ResultsError("You don't have permission to promote students.")
    if not (from_year.school_id == to_year.school_id == membership.school_id):
        raise ResultsError("Unknown academic year.")
    if to_year.start_date <= from_year.start_date:
        raise ResultsError("Promote into a later academic year.")
    repeaters = set(repeaters)
    already = set(Enrollment.objects.filter(academic_year=to_year, status=Enrollment.ACTIVE)
                  .values_list("student_id", flat=True))
    counts = {"promoted": 0, "repeated": 0, "graduated": 0, "skipped": 0}
    for cls_id, target in mapping.items():
        source = SchoolClass.objects.get(pk=cls_id, school=membership.school)
        if isinstance(target, SchoolClass) and target.school_id != membership.school_id:
            raise ResultsError("Unknown target class.")
        for e in Enrollment.objects.filter(school_class=source, academic_year=from_year, status=Enrollment.ACTIVE) \
                .select_related("student"):
            st = e.student
            if st.pk in already or st.status != Student.ACTIVE:
                counts["skipped"] += 1
            elif st.pk in repeaters:
                enroll(student=st, school_class=source, year=to_year, request=request, reason="Repeating")
                counts["repeated"] += 1
            elif target == "graduate":
                set_status(student=st, status=Student.GRADUATED, request=request)
                counts["graduated"] += 1
            elif isinstance(target, SchoolClass):
                enroll(student=st, school_class=target, year=to_year, request=request, reason="Promotion")
                counts["promoted"] += 1
            else:
                counts["skipped"] += 1
    audit.record("academics.promotion", request=request, school=membership.school, target=to_year,
                 summary=f"Promotion {from_year} → {to_year}: " + ", ".join(f"{v} {k}" for k, v in counts.items()),
                 metadata=counts)
    return counts


# ================================================================ character ratings

STANDARD_RATING_ITEMS = [
    ("Punctuality", "affective"), ("Neatness", "affective"), ("Politeness", "affective"),
    ("Attentiveness", "affective"), ("Honesty", "affective"), ("Relationship with others", "affective"),
    ("Handwriting", "psychomotor"), ("Sports & games", "psychomotor"), ("Crafts", "psychomotor"),
    ("Musical skills", "psychomotor"),
]


@transaction.atomic
def add_standard_rating_items(*, school, request=None):
    from .models import RatingItem
    added = 0
    for i, (name, cat) in enumerate(STANDARD_RATING_ITEMS, start=1):
        _, created = RatingItem.objects.get_or_create(school=school, name=name, defaults={"category": cat, "order": i})
        added += created
    audit.record("results.rating_items_added", request=request, school=school,
                 summary=f"Added {added} standard rating item(s)")
    return added


def can_rate(membership, school_class):
    return school_class.school_id == membership.school_id and (
        membership.has_perm("results.manage") or school_class.class_teacher_id == membership.user_id)


@transaction.atomic
def save_ratings(*, membership, school_class, term, values, request=None):
    """values: {(student_id, item_id): "1".."5" or ""}."""
    from .models import Rating, RatingItem
    if not can_rate(membership, school_class):
        raise ResultsError("Only the class teacher can enter ratings for this class.")
    if term.school_id != membership.school_id:
        raise ResultsError("Unknown term.")
    students = {e.student_id for e in Enrollment.objects.filter(school_class=school_class,
                                                                  academic_year=term.academic_year,
                                                                  status=Enrollment.ACTIVE)}
    items = set(RatingItem.objects.filter(school=membership.school, is_active=True).values_list("pk", flat=True))
    changed = 0
    for (sid, iid), raw in values.items():
        if sid not in students or iid not in items:
            raise ResultsError("Ratings can only be given to students in this class for active items.")
        raw = (raw or "").strip()
        if raw == "":
            changed += Rating.objects.filter(student_id=sid, term=term, item_id=iid).delete()[0]
            continue
        if raw not in {"1", "2", "3", "4", "5"}:
            raise ResultsError("Ratings must be from 1 to 5.")
        obj, created = Rating.objects.get_or_create(school=membership.school, student_id=sid, term=term,
                                                    item_id=iid, defaults={"value": int(raw)})
        if not created and obj.value != int(raw):
            obj.value = int(raw)
            obj.save(update_fields=["value", "updated_at"])
            changed += 1
        changed += created
    if changed:
        audit.record("results.ratings_saved", request=request, school=membership.school, target=school_class,
                     summary=f"{school_class} {term}: {changed} rating(s) changed")
    return changed


def ratings_for(student, term):
    from .models import Rating
    labels = dict(Rating.SCALE)
    out = {"affective": [], "psychomotor": []}
    for r in Rating.objects.filter(student=student, term=term, item__is_active=True).select_related("item") \
            .order_by("item__category", "item__order"):
        out[r.item.category].append({"name": r.item.name, "value": r.value, "label": labels[r.value].split(" · ")[1]})
    return out
