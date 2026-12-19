"""Curriculum, learning materials, online lessons, academic progress and analytics.

Teachers work on class subjects they teach (academics.manage: all). Students see their own class;
parents see their children's class (materials, lessons) and progress (if results are shared)."""
from collections import defaultdict
from decimal import Decimal

from django.urls import reverse
from django.utils import timezone

from apps.academics.access import active_enrollment
from apps.academics.models import ClassSubject
from apps.core import audit
from apps.notifications.services import guardian_users, notify

from .models import Material, OnlineLesson, SchemeWeek


class LearningError(Exception):
    pass


def teaches(m, school_class, subject):
    if m.has_perm("academics.manage"):
        return True
    return ClassSubject.objects.filter(school=m.school, school_class=school_class, subject=subject,
                                       teacher=m.user).exists()


def pairs(m):
    qs = ClassSubject.objects.filter(school=m.school, school_class__is_active=True).select_related(
        "school_class", "subject").order_by("school_class__level_order", "school_class__name", "subject__name")
    return list(qs if m.has_perm("academics.manage") else qs.filter(teacher=m.user))


def learner_classes(request):
    """Classes whose materials/lessons this user may see as a student or parent: [(class, child or None)]."""
    from apps.familylink import access as fam
    out = []
    own = fam.own_student_record(request.user, request.school)
    if own:
        e = active_enrollment(own)
        if e:
            out.append((e.school_class, own))
    for child in fam.visible_children(request.user, request.school):
        e = active_enrollment(child)
        if e and all(c.pk != e.school_class_id for c, _ in out):
            out.append((e.school_class, child))
    return out


def coverage(school, term, class_ids=None):
    """{(class_id, subject_id): (covered, planned)} for the term."""
    qs = SchemeWeek.objects.filter(school=school, term=term)
    if class_ids is not None:
        qs = qs.filter(school_class_id__in=class_ids)
    out = defaultdict(lambda: [0, 0])
    for w in qs.values("school_class_id", "subject_id", "covered_on"):
        r = out[(w["school_class_id"], w["subject_id"])]
        r[1] += 1
        r[0] += 1 if w["covered_on"] else 0
    return out


def share_material(*, membership, school_class, subject, title, kind, description="", upload=None, link="",
                   request=None):
    from apps.core.files import store_upload
    if not teaches(membership, school_class, subject):
        raise LearningError("You can only share materials for subjects you teach.")
    if not title.strip() or (upload is None and not link.strip()):
        raise LearningError("Give a title and attach a file or a link.")
    f = store_upload(upload, school=membership.school, owner=membership.user, purpose="material",
                     allowed_kinds=("image", "pdf", "video")) if upload else None
    mat = Material.objects.create(school=membership.school, school_class=school_class, subject=subject,
                                  title=title.strip()[:200], kind=kind if kind in dict(Material.KINDS) else "other",
                                  description=description.strip()[:300], file=f, link=link.strip()[:500],
                                  shared_by=membership.user)
    audit.record("learning.material", request=request, school=membership.school, target=mat,
                 summary=f"{subject.name} material for {school_class.name}: {mat.title}")
    return mat


def schedule_lesson(*, membership, school_class, subject, title, starts_at, minutes, join_link, notes="", request=None):
    if not teaches(membership, school_class, subject):
        raise LearningError("You can only schedule lessons for subjects you teach.")
    if not join_link.startswith("https://"):
        raise LearningError("Paste the meeting link (it starts with https://).")
    if starts_at < timezone.now() - timezone.timedelta(minutes=5):
        raise LearningError("Choose a time in the future.")
    les = OnlineLesson.objects.create(school=membership.school, school_class=school_class, subject=subject,
                                      title=title.strip()[:200] or f"{subject.name} lesson", starts_at=starts_at,
                                      minutes=max(10, min(int(minutes or 40), 240)), join_link=join_link[:500],
                                      notes=notes[:300], teacher=membership.user)
    from apps.homework.services import roster
    students = roster(school_class)
    when = timezone.localtime(starts_at).strftime("%a %d %b, %H:%M")
    notify([s.user for s in students if s.user_id], school=membership.school, category="activities",
           title=f"Online {subject.name} lesson: {les.title}", body=when, url=reverse("learning:lessons"),
           dedupe_key=f"lesson:{les.pk}")
    notify(guardian_users(students), school=membership.school, category="activities",
           title=f"Online {subject.name} lesson for {school_class.name}", body=when, url=reverse("learning:lessons"),
           dedupe_key=f"lesson:{les.pk}:p")
    audit.record("learning.lesson", request=request, school=membership.school, target=les,
                 summary=f"Online lesson {les.title} for {school_class.name}")
    return les


def progress(student):
    """Per term with published results: average %, position, attendance rate."""
    from apps.attendance.services import student_summary
    from apps.results.services import report_card
    from apps.results.views import _terms_with_published
    rows = []
    for term in reversed(list(_terms_with_published(student))):
        card = report_card(student, term, published_only=True)
        att = student_summary(student, term)
        rows.append({"term": term, "average": card["average"], "position": card["position"],
                     "class_size": card["class_size"], "attendance": att["rate"],
                     "subjects": {s["subject"].name: s["percent"] for s in card["subjects"]
                                  if s["sheet"].status == "published" and s.get("percent") is not None}})
    return rows


def analytics(school, term, classes):
    """Per class × subject averages (approved/published sheets), pass rates, and subject averages."""
    from apps.results.models import ResultSheet
    from apps.results.services import sheet_table
    table, subj = defaultdict(dict), defaultdict(list)
    passes = total = 0
    subjects = set()
    for sh in ResultSheet.objects.filter(school=school, term=term, school_class__in=classes,
                                         status__in=[ResultSheet.APPROVED, ResultSheet.PUBLISHED]) \
            .select_related("subject", "school_class"):
        t = sheet_table(sh)
        pcts = [r["percent"] for r in t["rows"] if r["percent"] is not None]
        if not pcts:
            continue
        avg = sum(pcts) / len(pcts)
        table[sh.school_class.name][sh.subject.name] = round(float(avg), 1)
        subj[sh.subject.name].extend(pcts)
        subjects.add(sh.subject.name)
        passes += sum(1 for p in pcts if p >= 50)
        total += len(pcts)
    subject_avgs = sorted(((k, round(float(sum(v) / len(v)), 1)) for k, v in subj.items()), key=lambda x: -x[1])
    return {"table": dict(table), "subjects": sorted(subjects), "subject_avgs": subject_avgs,
            "pass_rate": round(100 * passes / total) if total else None, "scores": total}


def may_view_material_file(request, stored):
    m = Material.objects.filter(file=stored).first()
    if m is None:
        return False
    mem = getattr(request, "membership", None)
    if mem is not None and (teaches(mem, m.school_class, m.subject) or mem.has_perm("academics.manage")):
        return True
    return any(c.pk == m.school_class_id for c, _ in learner_classes(request))
