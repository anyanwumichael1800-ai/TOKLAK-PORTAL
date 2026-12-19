"""Consent forms: draft → send → parents sign (typed name + drawn signature) → track, remind, print.

* Only verified guardians with an active, unrestricted link may sign for a child.
* One response per child; the signing guardian may change it until the due date.
* Every response keeps a receipt code: a hash of the form text, decision, answers, name and time,
  so a later change to the form text can't silently change what a parent agreed to.
"""
import base64
import binascii
import hashlib

from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from apps.academics.access import current_year
from apps.academics.models import Enrollment
from apps.core import audit
from apps.familylink import access as fam
from apps.notifications.services import guardian_users, notify

from .models import ConsentForm, ConsentResponse

MAX_SIGNATURE = 200_000  # characters of data URL (~150 KB image)


class ConsentError(Exception):
    pass


def students_for(form):
    qs = Enrollment.objects.filter(school=form.school, academic_year=current_year(form.school),
                                   status=Enrollment.ACTIVE).select_related("student", "school_class")
    if form.pk and form.classes.exists():
        qs = qs.filter(school_class__in=form.classes.all())
    return list(qs.order_by("school_class__level_order", "school_class__name", "student__last_name"))


def send(*, membership, form, request=None):
    if form.status != ConsentForm.DRAFT:
        raise ConsentError("This form has already been sent.")
    form.status, form.sent_at = ConsentForm.SENT, timezone.now()
    form.save(update_fields=["status", "sent_at", "updated_at"])
    students = [e.student for e in students_for(form)]
    n = notify(guardian_users(students), school=form.school, category="announcements",
               title=f"Please sign: {form.title}",
               body=(f"Due {form.due_on:%a %d %b}. " if form.due_on else "") + "Open TOKLAK to read and sign.",
               url=reverse("consent:parent_home"), dedupe_key=f"consent:{form.pk}:sent")
    audit.record("consent.sent", request=request, school=form.school, target=form,
                 summary=f"Form '{form.title}' sent for {len(students)} student(s)")
    return n


def remind(*, membership, form, request=None):
    if form.status != ConsentForm.SENT:
        raise ConsentError("Only forms that are open can be reminded.")
    answered = set(form.responses.values_list("student_id", flat=True))
    pending = [e.student for e in students_for(form) if e.student_id not in answered]
    notify(guardian_users(pending), school=form.school, category="announcements",
           title=f"Reminder, please sign: {form.title}",
           body=(f"Due {form.due_on:%a %d %b}. " if form.due_on else "") + "Open TOKLAK to read and sign.",
           url=reverse("consent:parent_home"), dedupe_key=f"consent:{form.pk}:remind:{timezone.localdate()}")
    audit.record("consent.reminded", request=request, school=form.school, target=form,
                 summary=f"Reminded the parents of {len(pending)} student(s)")
    return len(pending)


def close(*, membership, form, request=None):
    form.status = ConsentForm.CLOSED
    form.save(update_fields=["status", "updated_at"])
    audit.record("consent.closed", request=request, school=form.school, target=form, summary=f"Closed '{form.title}'")


def is_open(form):
    return form.status == ConsentForm.SENT and (form.due_on is None or timezone.localdate() <= form.due_on)


def forms_for_parent(user, school):
    """[(form, child, response or None)] for every sent/closed form that concerns this parent's children."""
    links = list(fam.visible_links(user, school))
    if not links:
        return []
    kids = {l.student_id: l.student for l in links}
    year = current_year(school)
    class_of = dict(Enrollment.objects.filter(student_id__in=kids, academic_year=year, status=Enrollment.ACTIVE)
                    .values_list("student_id", "school_class_id"))
    responses = {(r.form_id, r.student_id): r for r in ConsentResponse.objects.filter(student_id__in=kids)}
    out = []
    for f in ConsentForm.objects.filter(school=school, status__in=[ConsentForm.SENT, ConsentForm.CLOSED]) \
            .prefetch_related("classes"):
        class_ids = {c.pk for c in f.classes.all()}
        for sid, child in kids.items():
            if sid in class_of and (not class_ids or class_of[sid] in class_ids):
                out.append((f, child, responses.get((f.pk, sid))))
    return out


def receipt_for(form, decision, answers, name, when):
    raw = "|".join([str(form.pk), form.title, form.body, decision, repr(answers), name, when.isoformat()])
    return hashlib.sha256(raw.encode()).hexdigest()[:12].upper()


def _check_signature(data):
    prefix = "data:image/png;base64,"
    if not data.startswith(prefix) or len(data) > MAX_SIGNATURE:
        raise ConsentError("Please sign in the box with your finger.")
    try:
        raw = base64.b64decode(data[len(prefix):], validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ConsentError("Please sign in the box again.") from exc
    if not raw.startswith(b"\x89PNG") or len(raw) < 200:
        raise ConsentError("Please sign in the box with your finger.")


@transaction.atomic
def sign(*, user, school, form, student, decision, answers, signed_name, signature, request=None):
    link = fam.link_for(user, school, student.pk)
    if link is None or form.school_id != school.pk:
        raise ConsentError("You can only sign for your own children.")
    if not any(f.pk == form.pk and c.pk == student.pk for f, c, _ in forms_for_parent(user, school)):
        raise ConsentError("This form isn't for this child.")
    if not is_open(form):
        raise ConsentError("This form is closed.")
    allowed = ("yes", "no") if form.kind == ConsentForm.CONSENT else ("ack",)
    if decision not in allowed:
        raise ConsentError("Choose your answer.")
    cleaned = []
    for i, q in enumerate(form.questions or []):
        a = str(answers.get(str(i), "")).strip()[:500]
        if q.get("required") and not a and decision != "no":
            raise ConsentError(f"Please answer: {q.get('label')}")
        cleaned.append({"label": q.get("label", ""), "answer": a})
    name = " ".join(signed_name.split())[:120]
    if len(name) < 3:
        raise ConsentError("Type your full name.")
    _check_signature(signature)
    existing = ConsentResponse.objects.select_for_update().filter(form=form, student=student).first()
    if existing and existing.guardian_user_id != user.pk:
        raise ConsentError("Another parent or guardian has already answered this form for this child.")
    now = timezone.now()
    r = existing or ConsentResponse(school=school, form=form, student=student)
    r.guardian_user, r.decision, r.answers, r.signed_name, r.signature, r.signed_at = (
        user, decision, cleaned, name, signature, now)
    r.receipt = receipt_for(form, decision, cleaned, name, now)
    if request is not None:
        import ipaddress
        ip = (request.META.get("HTTP_X_FORWARDED_FOR", "").split(",")[0].strip() or request.META.get("REMOTE_ADDR")
              or "")
        try:
            r.ip_address = str(ipaddress.ip_address(ip))
        except ValueError:
            r.ip_address = None
        r.user_agent = request.META.get("HTTP_USER_AGENT", "")[:200]
    r.save()
    audit.record("consent.signed" if existing is None else "consent.changed", request=request, school=school,
                 target=form, summary=f"{student.full_name}: {decision} (receipt {r.receipt})")
    return r


def tally(form):
    rows = students_for(form)
    responses = {r.student_id: r for r in form.responses.select_related("guardian_user")}
    out = [{"e": e, "r": responses.get(e.student_id)} for e in rows]
    counts = {"yes": 0, "no": 0, "ack": 0, "pending": 0}
    for row in out:
        counts[row["r"].decision if row["r"] else "pending"] += 1
    return out, counts
